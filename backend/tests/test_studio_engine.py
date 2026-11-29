"""Agent Studio settings in the mission engine: a setting changes what an agent is told and may do,
and only ever narrows it."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.agents_helpers import HEADERS_TEST, SCAN_TEST, done, look, mission_of, steps_of, task_of
from tests.test_agents_engine import NMAP, Sessions, approve, setup

from app.agents.budget import Budget
from app.agents.engine import ASKS_EVERY_STEP, WAITING
from app.db.models import AgentConfig

CATEGORY = "WSTG-CONF"


@pytest.fixture
async def sessions(admin: TestClient, database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def store(
    sessions: async_sessionmaker[AsyncSession], level: str, key: str, config: dict[str, Any]
) -> None:
    async with sessions.begin() as session:
        session.add(AgentConfig(level=level, key=key, version=1, config=config))


async def test_added_instructions_the_model_and_the_temperature_reach_the_agent(
    admin: TestClient, sessions: Sessions
) -> None:
    chosen = uuid.uuid4()
    await store(sessions, "all", "*", {"prompt_addition": "Be calm.", "temperature": 0.4})
    await store(sessions, "category", CATEGORY, {"prompt_addition": "Mind the client."})
    await store(sessions, "test", HEADERS_TEST, {"model_ref": str(chosen)})
    engine, brain, _runner, mission_id, _made = await setup(admin, sessions, {})
    await engine.run(mission_id)
    [context] = brain.asked
    assert context.brief.additional == "Be calm.\n\nMind the client."
    assert (context.model_ref, context.temperature) == (chosen, 0.4)


async def test_without_a_setting_the_agent_is_told_nothing_extra(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, brain, _runner, mission_id, _made = await setup(admin, sessions, {})
    await engine.run(mission_id)
    [context] = brain.asked
    assert (context.brief.additional, context.model_ref, context.temperature) == ("", None, None)


async def test_a_tool_taken_away_is_not_offered_and_is_refused_when_asked_for(
    admin: TestClient, sessions: Sessions
) -> None:
    await store(sessions, "test", SCAN_TEST, {"tools": ["b.headers"]})
    engine, brain, runner, mission_id, _made = await setup(
        admin, sessions, {SCAN_TEST: [NMAP, done("blocked", summary="Refused.")]}, only=(SCAN_TEST,)
    )
    await engine.run(mission_id)
    assert all("c.nmap" not in context.tools for context in brain.asked)
    assert runner.ran == []
    [step] = await steps_of(sessions, mission_id)
    assert step.status == "denied"
    assert "may use" in (step.note or "")


async def test_a_pentest_can_narrow_the_tools_of_its_own_agents(
    admin: TestClient, sessions: Sessions
) -> None:
    engine, brain, runner, mission_id, made = await setup(
        admin, sessions, {SCAN_TEST: [NMAP, done("blocked", summary="Refused.")]}, only=(SCAN_TEST,)
    )
    await store(sessions, "pentest", made["id"], {"tools": ["b.headers"]})
    await engine.run(mission_id)
    assert runner.ran == []
    assert all("c.nmap" not in context.tools for context in brain.asked)


async def test_an_agent_set_to_ask_waits_for_a_person_even_for_a_tool_that_runs_on_its_own(
    admin: TestClient, sessions: Sessions
) -> None:
    await store(sessions, "test", HEADERS_TEST, {"require_approval": True})
    engine, _brain, runner, mission_id, _made = await setup(
        admin, sessions, {HEADERS_TEST: [look(), done("passed", summary="Fine.")]}
    )
    await engine.run(mission_id)
    mission = await mission_of(sessions, mission_id)
    assert (mission.status, mission.stop_reason) == ("paused", WAITING)
    assert runner.ran == []
    [step] = await steps_of(sessions, mission_id)
    assert (step.status, step.note) == ("awaiting_approval", ASKS_EVERY_STEP)
    await approve(engine, sessions, mission_id)
    await engine.run(mission_id)
    assert [tool for tool, _ in runner.ran] == ["b.headers"]
    assert (await mission_of(sessions, mission_id)).status == "completed"


async def test_a_test_gets_its_own_smaller_caps(admin: TestClient, sessions: Sessions) -> None:
    await store(sessions, "category", CATEGORY, {"steps_per_test": 2})
    engine, brain, runner, mission_id, _made = await setup(
        admin, sessions, {HEADERS_TEST: [look()] * 10}, budget=Budget(steps_per_test=12)
    )
    await engine.run(mission_id)
    assert [context.steps_left for context in brain.asked][:2] == [2, 1]
    assert len(runner.ran) == 2
    task = await task_of(sessions, mission_id, HEADERS_TEST)
    assert task.summary == "Stopped: The test used its 2 steps."


async def test_a_stored_setting_that_no_longer_fits_is_skipped_not_trusted(
    admin: TestClient, sessions: Sessions
) -> None:
    await store(sessions, "all", "*", {"scope": ["*"], "kill_switch": False})
    await store(sessions, "category", CATEGORY, {"steps_per_test": 0})
    engine, brain, _runner, mission_id, _made = await setup(admin, sessions, {})
    await engine.run(mission_id)
    [context] = brain.asked
    assert context.steps_left == 12
    assert (await mission_of(sessions, mission_id)).status == "completed"
