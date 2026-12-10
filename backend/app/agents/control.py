"""A pentest's own pause, resume and completion reach the missions running on it.

A person who pauses or completes a pentest expects its agents to stop doing things: nothing may be
left running that the pentest no longer allows. Resuming the pentest carries on only the missions
that its own pause stopped, never one that a person paused on purpose.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.supervisor import MissionSupervisor
from app.db.models import Mission, PentestStatus

PENTEST_PAUSED = "The pentest was paused."
LIVE = ("pending", "running", "paused", "cancelling", "stopped")


async def follow_pentest(
    session: AsyncSession,
    runner: MissionSupervisor | None,
    pentest_id: uuid.UUID,
    to: str,
) -> list[uuid.UUID]:
    """Bring the pentest's missions in line with the pentest's new status. Returns the missions
    that must be launched again once the request has committed. Without a connected tool runner
    there is nothing running, so nothing changes."""
    if runner is None:
        return []
    rows = (
        await session.scalars(
            select(Mission).where(Mission.pentest_id == pentest_id, Mission.status.in_(LIVE))
        )
    ).all()
    relaunch: list[uuid.UUID] = []
    for mission in rows:
        if to == PentestStatus.PAUSED.value:
            runner.engine.pause(session, mission, PENTEST_PAUSED)
        elif to == PentestStatus.COMPLETE.value:
            runner.engine.cancel(session, mission)
            await runner.interrupt(mission.id)
            await runner.engine.finish_cancel(session, mission)
        elif mission.status == "paused" and mission.stop_reason == PENTEST_PAUSED:
            runner.engine.resume(session, mission)
            relaunch.append(mission.id)
    return relaunch
