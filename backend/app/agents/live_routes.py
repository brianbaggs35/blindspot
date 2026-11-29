"""Following a mission live over server-sent events (nginx streams /api/events unbuffered and lets
it stay open). Anyone signed in can watch; nothing here changes anything."""

import uuid
from collections.abc import AsyncIterator
from typing import Annotated, cast

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.agents.follow import follow, frame
from app.auth.deps import SignedIn
from app.db.models import Mission
from app.db.session import Database, SessionDep
from app.errors import AppError
from app.pentests.service import find

router = APIRouter(prefix="/api/events", tags=["missions"])

MAX_CURSOR = 2**62


@router.get("/missions/{mission_id}")
async def watch_mission(  # the request, the id, who is asking and where to start
    mission_id: uuid.UUID,
    request: Request,
    _who: SignedIn,
    session: SessionDep,
    *,
    after: Annotated[int, Query(ge=0, le=MAX_CURSOR)] = 0,
    last_event_id: Annotated[str | None, Header(max_length=20)] = None,
) -> StreamingResponse:
    """The mission's log after a point, then each new event as it happens, as `text/event-stream`.
    Each event is a `mission` event whose id is the log's cursor; a browser that reconnects says
    where it was in `Last-Event-ID`. A comment line is sent every few seconds so a dead connection
    is noticed, and one `end` event closes the stream when the mission is over."""
    mission = await session.scalar(select(Mission).where(Mission.id == mission_id))
    if mission is None:
        raise AppError(404, "mission_not_found", "There is no such mission")
    await find(session, mission.pentest_id)
    cursor = after
    if last_event_id is not None and last_event_id.isdecimal():
        cursor = max(cursor, min(int(last_event_id), MAX_CURSOR))
    database = cast("Database", request.app.state.database)
    url = database.engine.url.render_as_string(hide_password=False)

    async def body() -> AsyncIterator[bytes]:
        async for item in follow(url, database.sessions, mission_id, cursor):
            yield frame(item)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
