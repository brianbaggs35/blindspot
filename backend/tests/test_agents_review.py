"""What holds a mission to one category at a time: a person looks at each before the next starts.
And what keeps it from wasting itself: tools that cannot run are not offered, and a provider that
refuses every call stops it instead of blocking test after test."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.agents_helpers import (
    HEADERS_TEST,
    Runner,
    ScriptedBrain,
    make_engine,
    mission_of,
    running_pentest,
    start_mission,
    steps_of,
    task_of,
)
from tests.test_agents_api import Agents, base, detail, install, running, start, wait_for
from tests.test_agents_llm import Seen, brain, configure, context
from tests.test_pentest_gate import move

from app.agents.engine import MissionEngine, review_waiting
from app.agents.ports import FindingIn, Finish, ToolRequest
from app.errors import AppError
from app.tools.parsers.schema import Severity
from app.tools.registry import Tool

Sessions = async_sessionmaker[AsyncSession]
# One test in each of two categories, in the order the checklist has them.
FIRST, SECOND = "WSTG-INFO-02", HEADERS_TEST


@pytest.fixture
async def sessions(admin: TestClient, database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def done(summary: str = "Looked.") -> Finish:
    return Finish(status="passed", summary=summary)


async def two_categories(
    admin: TestClient, sessions: Sessions, *, review: bool
) -> tuple[MissionEngine, ScriptedBrain, uuid.UUID]:
    made = running_pentest(admin)
    scripted = ScriptedBrain({FIRST: [done()], SECOND: [done()]})
    engine = make_engine(sessions, scripted, Runner())
    mission_id = await start_mission(engine, sessions, made, (FIRST, SECOND), review=review)
    return engine, scripted, mission_id


async def approve_review(engine: MissionEngine, sessions: Sessions, mission_id: uuid.UUID) -> None:
    """What the approval route does, so the engine can be tested without a server."""
    async with sessions.begin() as session:
        category = await review_waiting(session, mission_id)
        assert category is not None
        assert category.outcome is not None
        category.outcome = {**category.outcome, "review": "approved"}
        mission = await mission_of(sessions, mission_id)
        engine.resume(session, await session.merge(mission))


async def test_the_next_category_waits_until_a_person_approves(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, _, mission_id = await two_categories(admin, sessions, review=True)

    await engine.run(mission_id)

    held = await mission_of(sessions, mission_id)
    assert held.status == "paused"
    assert held.stop_reason == "Review the results of WSTG-INFO before WSTG-CONF starts."
    assert (await task_of(sessions, mission_id, SECOND)).status == "pending"

    async with sessions.begin() as session:  # a plain resume does not pass the review
        engine.resume(session, await session.merge(held))
    await engine.run(mission_id)
    assert (await mission_of(sessions, mission_id)).status == "paused"
    assert (await task_of(sessions, mission_id, SECOND)).status == "pending"

    await approve_review(engine, sessions, mission_id)
    await engine.run(mission_id)

    # The last category is not held: there is nothing after it to start.
    assert (await mission_of(sessions, mission_id)).status == "completed"
    assert (await task_of(sessions, mission_id, SECOND)).status == "done"


async def test_without_reviews_the_categories_run_straight_through(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, _, mission_id = await two_categories(admin, sessions, review=False)
    await engine.run(mission_id)
    assert (await mission_of(sessions, mission_id)).status == "completed"


def wait_until_paused(
    admin: TestClient, made: dict[str, object], mission: dict[str, object]
) -> None:
    wait_for(admin, made, mission, lambda found: found["status"] == "paused")


def test_the_review_is_approved_from_the_api(admin: TestClient) -> None:
    agents: Agents = install(admin, ScriptedBrain({FIRST: [done()], SECOND: [done()]}))
    made = running(admin)
    mission = start(admin, made, only=[FIRST, SECOND], review=True)
    try:
        wait_until_paused(admin, made, mission)
        url = base(made, f"/{mission['id']}")
        plain = admin.post(f"{url}/resume", json={})
        assert (plain.status_code, plain.json()["code"]) == (409, "review_waiting")
        tasks = detail(admin, made, mission)["tasks"]
        waiting = [
            t["ref"] for t in tasks if t["outcome"] and t["outcome"].get("review") == "waiting"
        ]
        assert waiting == ["WSTG-INFO"]
        assert detail(admin, made, mission)["mission"]["review"] == "WSTG-INFO"
        listed = admin.get(base(made)).json()["missions"]
        assert [one["review"] for one in listed] == ["WSTG-INFO"]

        approved = admin.post(f"{url}/review/approve")
        assert (approved.status_code, approved.json()["status"]) == (200, "running")
        wait_for(admin, made, mission, lambda found: found["status"] == "completed")

        again = admin.post(f"{url}/review/approve")
        assert (again.status_code, again.json()["code"]) == (409, "no_review")
        log = admin.get("/api/audit", params={"action": "mission.review_approve"}).json()
        assert log["items"][0]["detail"] == {"category": "WSTG-INFO"}
    finally:
        admin.portal.call(agents.supervisor.stop)  # type: ignore[union-attr]


def test_a_review_is_not_approved_on_a_paused_pentest(admin: TestClient) -> None:
    agents = install(admin, ScriptedBrain({FIRST: [done()], SECOND: [done()]}))
    made = running(admin)
    mission = start(admin, made, only=[FIRST, SECOND], review=True)
    try:
        wait_until_paused(admin, made, mission)
        assert move(admin, made, "paused").status_code == 200
        answer = admin.post(base(made, f"/{mission['id']}/review/approve"))
        assert (answer.status_code, answer.json()["code"]) == (409, "pentest_not_running")
    finally:
        admin.portal.call(agents.supervisor.stop)  # type: ignore[union-attr]


@dataclass
class Missing(Runner):
    """A runner on a machine where some tools cannot run."""

    broken: set[str] = field(default_factory=set[str])

    async def unavailable(self, tools: list[Tool]) -> dict[str, str]:
        return {
            tool.manifest.id: "It is not installed."
            for tool in tools
            if tool.manifest.id in self.broken
        }


async def test_a_tool_that_cannot_run_is_not_offered_and_is_refused(
    admin: TestClient, sessions: Sessions
) -> None:
    made = running_pentest(admin)
    ask = ToolRequest(tool="b.tls", values={"url": "https://shop.example.com"}, why="look")
    scripted = ScriptedBrain({SECOND: [ask, done()]})
    runner = Missing(broken={"b.tls"})
    engine = make_engine(sessions, scripted, runner)
    mission_id = await start_mission(engine, sessions, made, (SECOND,))

    await engine.run(mission_id)

    assert "b.tls" not in scripted.asked[0].tools
    assert "b.headers" in scripted.asked[0].tools
    step = (await steps_of(sessions, mission_id))[0]
    assert (step.status, step.note) == ("denied", "b.tls cannot run here. It is not installed.")
    assert runner.ran == []


async def test_a_test_with_no_tool_that_runs_is_blocked_without_asking_a_model(
    admin: TestClient, sessions: Sessions
) -> None:
    made = running_pentest(admin)
    scripted = ScriptedBrain({})
    engine = make_engine(sessions, scripted, Missing(broken={"b.headers", "b.tls"}))
    mission_id = await start_mission(engine, sessions, made, (SECOND,))

    await engine.run(mission_id)

    task = await task_of(sessions, mission_id, SECOND)
    assert scripted.asked == []
    assert task.outcome == {"status": "blocked", "findings": []}
    assert "b.tls: It is not installed." in task.summary
    assert (await mission_of(sessions, mission_id)).status == "completed"


async def test_a_test_whose_tools_are_not_built_yet_says_what_they_are_and_why(
    admin: TestClient, sessions: Sessions
) -> None:
    made = running_pentest(admin)
    scripted = ScriptedBrain({})
    engine = make_engine(sessions, scripted, Missing(broken=set()))
    mission_id = await start_mission(engine, sessions, made, ("WSTG-INFO-01",))

    await engine.run(mission_id)

    task = await task_of(sessions, mission_id, "WSTG-INFO-01")
    assert task.outcome == {"status": "blocked", "findings": []}
    assert "theHarvester (p.osint): The program is in Blindspot's image" in task.summary
    assert "Public records search (b.osint): This part of Blindspot" in task.summary


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (ModelHTTPError(status_code=401, model_name="m"), "answered with status 401"),
        (ModelHTTPError(status_code=429, model_name="m"), "answered with status 429"),
        (ModelAPIError(model_name="m", message="no route"), "could not be reached"),
    ],
)
async def test_a_provider_that_refuses_every_call_is_an_error_that_stops(
    admin: TestClient, sessions: Sessions, error: Exception, says: str
) -> None:
    configure(admin)

    def fail(_info: object) -> None:
        raise error

    asked, decision = brain(sessions, Seen(), fail), context()  # type: ignore[arg-type]
    with pytest.raises(AppError) as caught:
        await asked.decide(decision)
    assert says in caught.value.title


async def test_a_request_the_provider_cannot_take_costs_only_its_own_test(
    admin: TestClient, sessions: Sessions
) -> None:
    configure(admin)

    def fail(_info: object) -> None:
        raise ModelHTTPError(status_code=400, model_name="m")

    asked = brain(sessions, Seen(), fail)  # type: ignore[arg-type]
    decision = context()
    with pytest.raises(ModelHTTPError):
        await asked.decide(decision)


async def test_a_finding_the_verifier_cannot_check_is_kept_as_unverified(
    admin: TestClient, sessions: Sessions
) -> None:
    made = running_pentest(admin)
    found = FindingIn(title="No HSTS", severity=Severity.HIGH, detail="Missing.", evidence=[1])
    ask = ToolRequest(tool="b.headers", values={"url": "https://shop.example.com"}, why="look")
    scripted = ScriptedBrain(
        {SECOND: [ask, Finish(status="finding", summary="No HSTS.", findings=[found])]},
        verdicts=[RuntimeError("the model is gone")],
    )
    engine = make_engine(sessions, scripted, Runner())
    mission_id = await start_mission(engine, sessions, made, (SECOND,))

    await engine.run(mission_id)

    task = await task_of(sessions, mission_id, SECOND)
    assert task.outcome is not None
    assert task.outcome["findings"][0]["verification"] == "unverified"
    assert (await mission_of(sessions, mission_id)).status == "completed"
