"""The dashboard route: everything the first page shows, from one request."""

from fastapi import APIRouter

from app.auth.deps import SignedIn
from app.dashboard.schemas import Dashboard
from app.dashboard.service import build_dashboard
from app.db.base import utc_now
from app.db.session import SessionDep
from app.tools.settings_routes import ProbeDep

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
async def read_dashboard(_who: SignedIn, session: SessionDep, probe: ProbeDep) -> Dashboard:
    """Open findings by severity, coverage, missions, approvals waiting, this month's AI spend and
    what is wrong with a tool or a provider. Anyone signed in can read it."""
    return await build_dashboard(session, probe, utc_now())
