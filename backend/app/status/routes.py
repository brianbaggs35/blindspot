"""The status route: one request that says how every part of the installation is doing."""

import time
from typing import cast

from fastapi import APIRouter, Request

from app.auth.deps import SignedIn
from app.config import get_settings
from app.db.base import utc_now
from app.db.session import SessionDep
from app.status.schemas import SystemStatus
from app.status.service import Running, build_status
from app.tools.settings_routes import ProbeDep

router = APIRouter(prefix="/api", tags=["status"])


@router.get("/status")
async def read_status(
    request: Request, _who: SignedIn, session: SessionDep, probe: ProbeDep
) -> SystemStatus:
    """The parts of this installation, whether each works, and their versions. Anyone signed in
    can read it; it holds no secrets."""
    running = Running(
        agents_ready=request.app.state.missions is not None,
        uptime_seconds=int(time.monotonic() - cast("float", request.app.state.started)),
    )
    return await build_status(session, get_settings(), probe, running, utc_now())
