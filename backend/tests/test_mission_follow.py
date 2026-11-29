"""Following a mission live: the backlog, new events as they are committed, the heartbeat, the end,
and the route that streams it."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.conftest import add_account, another_browser
from tests.pentest_helpers import make

from app.agents import follow as follow_module
from app.agents.follow import Beat, Ended, follow, frame
from app.agents.schemas import EventOut
from app.db.events import connection_string

Sessions = async_sessionmaker[AsyncSession]
BUDGET = {"steps": 1, "tokens": 1, "cost_usd": 1, "seconds": 1}


@pytest.fixture
async def sessions(database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def sql(database_url: str, statement: str, *values: Any) -> None:
    with psycopg.connect(connection_string(database_url), autocommit=True) as connection:
        connection.execute(statement, values)  # type: ignore[arg-type]


def mission(admin: TestClient, database_url: str, status: str = "running") -> tuple[str, str]:
    pentest = make(admin, name=f"Shop {uuid.uuid4().hex[:6]}")
    made = str(uuid.uuid4())
    sql(
        database_url,
        "INSERT INTO mission (id, pentest_id, status, budget, spent, stop_reason) "
        "VALUES (%s, %s, %s, %s, %s, '')",
        made,
        pentest["id"],
        status,
        Jsonb(BUDGET),
        Jsonb({}),
    )
    return pentest["id"], made


def event(database_url: str, mission_id: str, kind: str = "step_started", **data: Any) -> None:
    sql(
        database_url,
        "INSERT INTO mission_event (mission_id, type, data) VALUES (%s, %s, %s)",
        mission_id,
        kind,
        Jsonb(data),
    )


def finish(database_url: str, mission_id: str, status: str = "completed") -> None:
    sql(database_url, "UPDATE mission SET status = %s WHERE id = %s", status, mission_id)


async def collect(items: AsyncIterator[Any], count: int) -> list[Any]:
    found: list[Any] = []
    async with asyncio.timeout(10):
        async for item in items:
            found.append(item)
            if len(found) == count or isinstance(item, Ended):
                break
    await items.aclose()  # type: ignore[attr-defined]
    return found


async def test_the_backlog_comes_in_order_and_then_the_end(
    admin: TestClient, database_url: str, sessions: Sessions
) -> None:
    _, made = mission(admin, database_url, "completed")
    for number in range(3):
        event(database_url, made, seq=number)
    items = await collect(follow(database_url, sessions, uuid.UUID(made)), 10)
    assert [one.data["seq"] for one in items[:3]] == [0, 1, 2]
    assert [one.id for one in items[:3]] == sorted(one.id for one in items[:3])
    assert items[3] == Ended("completed")
    assert len(items) == 4


async def test_only_what_comes_after_the_cursor_is_given(
    admin: TestClient, database_url: str, sessions: Sessions
) -> None:
    _, made = mission(admin, database_url, "failed")
    for number in range(3):
        event(database_url, made, seq=number)
    everything = await collect(follow(database_url, sessions, uuid.UUID(made)), 10)
    second = everything[1]
    later = await collect(follow(database_url, sessions, uuid.UUID(made), second.id), 10)
    assert [one.data["seq"] for one in later[:-1]] == [2]
    assert later[-1] == Ended("failed")


async def test_a_new_event_arrives_when_it_is_committed_not_when_the_poll_comes_round(
    admin: TestClient, database_url: str, sessions: Sessions
) -> None:
    _, made = mission(admin, database_url)
    other = mission(admin, database_url)[1]
    items = follow(
        database_url, sessions, uuid.UUID(made), heartbeat=60, poll=60
    )  # a poll that would take a minute
    first = asyncio.create_task(collect(items, 1))
    await asyncio.sleep(0.5)  # it is listening and the backlog is empty
    event(database_url, other, seq="not ours")  # another mission: no wake
    await asyncio.sleep(0.2)
    event(database_url, made, seq="ours")
    found = await first
    assert [one.data["seq"] for one in found] == ["ours"]


async def test_a_quiet_mission_gives_a_heartbeat_and_then_ends_with_it(
    admin: TestClient, database_url: str, sessions: Sessions
) -> None:
    _, made = mission(admin, database_url)
    items = follow(database_url, sessions, uuid.UUID(made), heartbeat=0.3, poll=0.1)
    first = asyncio.create_task(collect(items, 50))
    async with asyncio.timeout(10):
        await asyncio.sleep(0.8)
        finish(database_url, made, "cancelled")
        found = await first
    assert found[0] == Beat()
    assert found[-1] == Ended("cancelled")


async def test_a_long_log_is_read_in_batches(
    admin: TestClient,
    database_url: str,
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(follow_module, "BATCH", 2)
    _, made = mission(admin, database_url, "completed")
    for number in range(5):
        event(database_url, made, seq=number)
    items = await collect(follow(database_url, sessions, uuid.UUID(made)), 10)
    assert [one.data["seq"] for one in items[:-1]] == [0, 1, 2, 3, 4]


async def test_a_mission_that_is_gone_ends_the_stream(
    admin: TestClient, database_url: str, sessions: Sessions
) -> None:
    items = await collect(follow(database_url, sessions, uuid.uuid4()), 10)
    assert items == [Ended("gone")]


async def test_a_listener_that_cannot_start_says_why(
    admin: TestClient, database_url: str, sessions: Sessions
) -> None:
    broken = follow(
        "postgresql+psycopg://nobody@127.0.0.1:1/none", sessions, uuid.uuid4(), poll=0.1
    )

    async def first() -> object:
        async with asyncio.timeout(10):
            return await anext(broken)

    with pytest.raises(psycopg.OperationalError):
        await first()


def test_each_kind_of_item_is_one_event_stream_frame() -> None:
    row = EventOut.model_validate(
        {
            "id": 7,
            "task_id": None,
            "type": "step_started",
            "data": {"seq": 1},
            "created_at": "2026-11-29T10:00:00Z",
        }
    )
    text = frame(row).decode()
    assert text.startswith("id: 7\nevent: mission\ndata: ")
    assert text.endswith("\n\n")
    assert json.loads(text.split("data: ", 1)[1])["data"] == {"seq": 1}
    assert frame(Beat()) == b": keep-alive\n\n"
    assert frame(Ended("completed")) == b'event: end\ndata: {"status":"completed"}\n\n'


def parse(text: str) -> list[tuple[str, str, str]]:
    """The (id, event, data) of each frame that is not a comment."""
    frames: list[tuple[str, str, str]] = []
    for block in text.strip().split("\n\n"):
        if block.startswith(":"):
            continue
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        frames.append((fields.get("id", ""), fields["event"], fields["data"]))
    return frames


def test_the_route_streams_the_log_and_ends_when_the_mission_is_over(
    admin: TestClient, database_url: str
) -> None:
    _, made = mission(admin, database_url, "completed")
    for number in range(2):
        event(database_url, made, seq=number)
    answer = admin.get(f"/api/events/missions/{made}")
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/event-stream")
    assert answer.headers["x-accel-buffering"] == "no"
    assert answer.headers["cache-control"] == "no-store"
    frames = parse(answer.text)
    assert [kind for _, kind, _ in frames] == ["mission", "mission", "end"]
    first, second = int(frames[0][0]), int(frames[1][0])
    assert first < second
    assert json.loads(frames[2][2]) == {"status": "completed"}


def test_the_route_starts_after_a_cursor_from_the_query_or_the_last_event_id_header(
    admin: TestClient, database_url: str
) -> None:
    _, made = mission(admin, database_url, "completed")
    for number in range(3):
        event(database_url, made, seq=number)
    ids = [int(one[0]) for one in parse(admin.get(f"/api/events/missions/{made}").text)[:3]]
    url = f"/api/events/missions/{made}"
    by_query = parse(admin.get(url, params={"after": ids[0]}).text)
    assert [int(one[0]) for one in by_query[:-1]] == ids[1:]
    by_header = parse(admin.get(url, headers={"Last-Event-ID": str(ids[1])}).text)
    assert [int(one[0]) for one in by_header[:-1]] == ids[2:]
    both = parse(admin.get(url, params={"after": ids[2]}, headers={"Last-Event-ID": "1"}).text)
    assert [one[1] for one in both] == ["end"]
    junk = parse(admin.get(url, headers={"Last-Event-ID": "abc"}).text)
    assert len(junk) == 4


def test_the_route_refuses_what_it_should(admin: TestClient, database_url: str) -> None:
    _, made = mission(admin, database_url, "completed")
    assert admin.get(f"/api/events/missions/{uuid.uuid4()}").status_code == 404
    assert admin.get(f"/api/events/missions/{made}", params={"after": -1}).status_code == 422
    assert admin.get(f"/api/events/missions/{made}", params={"after": 2**63}).status_code == 422
    add_account(admin, "viewer1", "viewer")
    viewer = another_browser(admin, "viewer1")
    assert viewer.get(f"/api/events/missions/{made}").status_code == 200
    assert TestClient(admin.app).get(f"/api/events/missions/{made}").status_code == 401
