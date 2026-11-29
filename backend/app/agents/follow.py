"""Following a mission live: the events written after a point, then each new one as it is
committed. A database trigger sends a notification for every event row (migration 0018); this
listens for them, reads the rows, and gives them one by one. A slow poll is kept as well, so a
notification that was lost (a dropped connection) delays an update by seconds and never loses one.
"""

import asyncio
import contextlib
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.schemas import EventOut
from app.db.events import listen
from app.db.models import Mission, MissionEvent

CHANNEL: Final = "mission_event"
BATCH: Final = 200
ENDED: Final = frozenset({"completed", "cancelled", "failed"})
HEARTBEAT_SECONDS: Final = 15.0
POLL_SECONDS: Final = 5.0


@dataclass(frozen=True)
class Beat:
    """Nothing happened for a while; the connection is still good."""


@dataclass(frozen=True)
class Ended:
    """The mission is over and every event has been given."""

    status: str


Item = EventOut | Beat | Ended


async def _after(
    sessions: async_sessionmaker[AsyncSession], mission_id: uuid.UUID, cursor: int
) -> tuple[list[EventOut], str | None]:
    """The next events after the cursor and the mission's status (None if it is gone)."""
    async with sessions() as session:
        rows = (
            await session.scalars(
                select(MissionEvent)
                .where(MissionEvent.mission_id == mission_id, MissionEvent.id > cursor)
                .order_by(MissionEvent.id)
                .limit(BATCH)
            )
        ).all()
        status = await session.scalar(select(Mission.status).where(Mission.id == mission_id))
    return [EventOut.of(one) for one in rows], status


async def _wake_on_events(
    url: str, mission_id: uuid.UUID, wake: asyncio.Event, ready: asyncio.Event
) -> None:
    """Set `wake` whenever an event of this mission is committed."""
    wanted = str(mission_id)
    async for message in listen(url, CHANNEL, ready):
        if message.get("mission_id") == wanted:
            wake.set()


async def follow(  # the collaborators the tests swap
    url: str,
    sessions: async_sessionmaker[AsyncSession],
    mission_id: uuid.UUID,
    after: int = 0,
    *,
    heartbeat: float = HEARTBEAT_SECONDS,
    poll: float = POLL_SECONDS,
) -> AsyncIterator[Item]:
    """Every event after `after`, in order, then each new one. Gives a `Beat` after `heartbeat`
    seconds of quiet, and an `Ended` once the mission is over and the log is read to its end."""
    wake = asyncio.Event()
    ready = asyncio.Event()
    listener = asyncio.create_task(_wake_on_events(url, mission_id, wake, ready))
    cursor = after
    quiet = 0.0
    try:
        # Listen first, so an event committed while the backlog is read still wakes the loop.
        listening = asyncio.create_task(ready.wait())
        await asyncio.wait({listening, listener}, return_when=asyncio.FIRST_COMPLETED)
        listening.cancel()
        if listener.done():  # it could not start listening: say why
            listener.result()
        while True:
            wake.clear()
            events, status = await _after(sessions, mission_id, cursor)
            for event in events:
                cursor = event.id
                quiet = 0.0
                yield event
            if len(events) == BATCH:
                continue
            if status is None or status in ENDED:
                yield Ended(status or "gone")
                return
            step = min(poll, heartbeat - quiet)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(wake.wait(), timeout=step)
                continue
            quiet += step
            if quiet >= heartbeat:
                quiet = 0.0
                yield Beat()
    finally:
        listener.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await listener


def frame(item: Item) -> bytes:
    """One server-sent-events frame. An event carries its id, so a reconnecting browser can say
    where it was (`Last-Event-ID`)."""
    if isinstance(item, EventOut):
        body = json.dumps(item.model_dump(mode="json"), separators=(",", ":"))
        return f"id: {item.id}\nevent: mission\ndata: {body}\n\n".encode()
    if isinstance(item, Beat):
        return b": keep-alive\n\n"
    body = json.dumps({"status": item.status}, separators=(",", ":"))
    return f"event: end\ndata: {body}\n\n".encode()
