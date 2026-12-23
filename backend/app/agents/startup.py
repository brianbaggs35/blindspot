"""Putting the agents together when the server starts.

There are agents only where something can run a tool: the launcher inside the container, or Docker.
The missions that were running when the server last stopped are picked up first, and only then is
the supervisor handed out, so a request can never start a mission that recovery would then treat as
left over from before.
"""

import asyncio
from collections.abc import Callable

import structlog

from app.agents.engine import MissionEngine
from app.agents.executor import ToolExecutor
from app.agents.llm import PydanticBrain
from app.agents.supervisor import MissionSupervisor
from app.db.session import Database
from app.tools.runner.model import Runner
from app.tools.settings import SystemProbe

# The server starts while the database may still be coming up (/api/ready).
RETRY_S = 5.0

log = structlog.get_logger()


def build_supervisor(
    database: Database, *, local: Runner | None, docker: Runner | None, docker_host: str
) -> MissionSupervisor | None:
    """The supervisor for this installation, or None when nothing here can run a tool."""
    if local is None and docker is None:
        return None
    executor = ToolExecutor(
        database.sessions, local=local, docker=docker, probe=SystemProbe(docker_host)
    )
    brain = PydanticBrain(database.sessions)
    return MissionSupervisor(MissionEngine(database.sessions, brain, executor))


async def open_agents(
    supervisor: MissionSupervisor,
    ready: Callable[[MissionSupervisor], None],
    *,
    retry_s: float = RETRY_S,
) -> None:
    """Carry on the missions that were running, waiting for the database as long as it takes, and
    then call `ready` with the supervisor."""
    while True:
        try:
            await supervisor.start()
            break
        except Exception:  # whatever stops the database answering is tried again
            log.warning("agents_waiting_for_database", retry_s=retry_s, exc_info=True)
            await asyncio.sleep(retry_s)
    ready(supervisor)
