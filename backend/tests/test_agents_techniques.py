"""The techniques of the test agents: switching them, reading an earlier result back, and what the
model is told when each is on."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.agents_helpers import (
    HEADERS_TEST,
    Runner,
    ScriptedBrain,
    done,
    look,
    make_engine,
    running_pentest,
    start_mission,
    steps_of,
)
from tests.conftest import add_account, another_browser
from tests.test_agents_llm import context

from app.agents.engine import MissionEngine
from app.agents.llm import render
from app.agents.ports import Execution, FindingIn, ReadRequest, ToolRequest
from app.agents.settings import current_techniques, save_techniques
from app.agents.techniques import Techniques
from app.db.events import connection_string
from app.tools.parsers.schema import Severity

ROOT = "/api/agents"
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions(admin: TestClient, database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def start(
    admin: TestClient,
    sessions: Sessions,
    turns: list[Any],
    *,
    readback: bool,
    answers: list[Execution | Exception] | None = None,
) -> tuple[MissionEngine, ScriptedBrain, uuid.UUID]:
    async with sessions.begin() as session:
        await save_techniques(session, Techniques(readback=readback))
    brain = ScriptedBrain({HEADERS_TEST: turns})
    engine = make_engine(sessions, brain, Runner(answers or []))
    mission_id = await start_mission(engine, sessions, running_pentest(admin))
    return engine, brain, mission_id


def read(step: int = 1, offset: int = 0, length: int = 2000) -> ReadRequest:
    return ReadRequest(step=step, offset=offset, length=length)


def test_the_techniques_start_off_and_an_administrator_switches_them(
    admin: TestClient, database_url: str
) -> None:
    assert admin.get(f"{ROOT}/settings").json()["techniques"] == {
        "readback": False,
        "history_tokens": 3000,
    }
    saved = admin.put(f"{ROOT}/settings/techniques", json={"readback": True, "history_tokens": 900})
    assert saved.status_code == 200
    assert admin.get(f"{ROOT}/settings").json()["techniques"]["readback"] is True
    for bad in ({"history_tokens": 10}, {"readback": True, "extra": 1}, {"readback": "maybe"}):
        assert admin.put(f"{ROOT}/settings/techniques", json=bad).status_code == 422
    with psycopg.connect(connection_string(database_url)) as connection:
        detail = connection.execute(
            "SELECT detail FROM audit_event WHERE action = 'agents.techniques'"
        ).fetchone()
    assert detail is not None
    assert detail[0]["changed"] == {"readback": True, "history_tokens": 900}


def test_only_an_administrator_changes_the_techniques(admin: TestClient) -> None:
    add_account(admin, "vic")
    viewer = another_browser(admin, "vic")
    assert viewer.get(f"{ROOT}/settings").status_code == 200
    body = {"readback": True, "history_tokens": 3000}
    assert viewer.put(f"{ROOT}/settings/techniques", json=body).status_code == 403


def test_techniques_that_no_longer_fit_fall_back_to_the_defaults(
    admin: TestClient, database_url: str
) -> None:
    with psycopg.connect(connection_string(database_url), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO app_setting (key, value) VALUES ('agents.techniques', '{\"x\": 1}')"
        )
    assert admin.get(f"{ROOT}/settings").json()["techniques"]["readback"] is False


async def test_with_read_back_on_the_agent_reads_a_slice_of_an_earlier_result(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, brain, mission_id = await start(
        admin,
        sessions,
        [look(), read(1, length=60), read(1, offset=60, length=4000), done()],
        readback=True,
    )
    await engine.run(mission_id)
    assert all(one.readback for one in brain.asked)
    steps = await steps_of(sessions, mission_id)
    first, second = steps[1], steps[2]
    assert (first.tool, first.status, first.seq) == ("read", "done", 2)
    assert first.note.startswith("Characters 0 to 60 of step 1 (")
    assert "more characters)" in first.note
    assert "(the end):" in second.note
    # What was read is shown to the next turn, whole, because that is why it was asked for.
    assert brain.asked[2].history[1].account == first.note
    assert brain.asked[3].history[2].account == second.note
    assert len(second.note) > 300  # more than the short account shows


async def test_a_read_costs_a_step_so_it_cannot_go_on_for_ever(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, _brain, mission_id = await start(
        admin, sessions, [look(), *[read()] * 20], readback=True
    )
    await engine.run(mission_id)
    steps = await steps_of(sessions, mission_id)
    assert len(steps) == 12  # the cap of one test
    assert {one.tool for one in steps[1:]} == {"read"}


async def test_without_the_technique_a_read_is_refused_and_the_agent_is_not_offered_it(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, brain, mission_id = await start(
        admin, sessions, [look(), read(), done()], readback=False
    )
    await engine.run(mission_id)
    assert not any(one.readback for one in brain.asked)
    refused = (await steps_of(sessions, mission_id))[1]
    assert (refused.status, refused.note) == ("denied", "Reading back is not turned on.")


@pytest.mark.parametrize(
    "turns",
    [
        [read(), done()],  # there is no step 1 yet
        [look(), read(2), done()],  # step 2 is this read itself, which never counts
        [look(), read(1), read(2), done()],  # a read of a read
        [ToolRequest(tool="x.none"), read(1), done()],  # a refused step has no result
    ],
)
async def test_only_a_finished_step_with_a_result_can_be_read(
    admin: TestClient, sessions: Sessions, turns: list[Any]
) -> None:
    engine, _brain, mission_id = await start(admin, sessions, turns, readback=True)
    await engine.run(mission_id)
    reads = [one for one in await steps_of(sessions, mission_id) if one.tool == "read"]
    assert reads[-1].status == "denied"
    assert reads[-1].note.endswith("has no result to read.")


async def test_a_step_that_failed_has_nothing_to_read(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, _brain, mission_id = await start(
        admin,
        sessions,
        [look(), read(), done()],
        readback=True,
        answers=[Execution(None, None, None, 0, error="no route")],
    )
    await engine.run(mission_id)
    assert (await steps_of(sessions, mission_id))[1].status == "denied"


async def test_a_finding_cites_a_read_step_but_the_replay_goes_to_the_tool_step(
    admin: TestClient, sessions: Sessions
) -> None:
    claim = FindingIn(title="No HSTS", severity=Severity.MEDIUM, evidence=[2, 1])
    engine, brain, mission_id = await start(
        admin,
        sessions,
        [look(), read(), done("finding", findings=[claim])],
        readback=True,
    )
    await engine.run(mission_id)
    [(_finding, original, _replay)] = brain.verified
    assert [one.seq for one in original] == [1]


async def test_a_finding_that_cites_only_a_read_is_not_replayed(
    admin: TestClient, sessions: Sessions
) -> None:
    claim = FindingIn(title="No HSTS", severity=Severity.MEDIUM, evidence=[2])
    engine, brain, mission_id = await start(
        admin, sessions, [look(), read(), done("finding", findings=[claim])], readback=True
    )
    await engine.run(mission_id)
    assert brain.verified == []


async def test_the_techniques_are_stored_and_read_back(
    sessions: Sessions, admin: TestClient
) -> None:
    assert admin
    async with sessions.begin() as session:
        assert await current_techniques(session) == Techniques()
        await save_techniques(session, Techniques(readback=True, history_tokens=700))
    async with sessions() as session:
        assert await current_techniques(session) == Techniques(readback=True, history_tokens=700)


def test_the_prompt_tells_the_agent_about_reading_back_only_when_it_may() -> None:
    assert "kind `read`" not in render(context())
    assert "kind `read`" in render(context(readback=True))
