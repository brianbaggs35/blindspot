"""When a certificate the app installed is renewed by itself, and the loop that does it.

An administrator can switch this off, or change how many days before the end it happens, on the
certificate page. The choice is kept in `app_setting`; a value that cannot be read counts as the
default (on, 30 days), so a damaged one cannot let a certificate run out.
"""

import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import structlog
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.base import utc_now
from app.db.models import AppSetting
from app.db.session import Database
from app.errors import AppError
from app.setup.acme import Installed, Job, JobBoard, installed, start_job
from app.setup.providers import BY_ID

log = structlog.get_logger()

RENEWAL_KEY = "certificate.renewal"
DEFAULT_DAYS_BEFORE = 30
MIN_DAYS_BEFORE = 1
MAX_DAYS_BEFORE = 60
# Twice a day, and once shortly after the start, so a server that is often restarted still looks.
CHECK_EVERY_S = 12 * 3600
FIRST_CHECK_S = 60


@dataclass(frozen=True)
class Renewal:
    """The administrator's choice about renewing."""

    automatic: bool = True
    days_before: int = DEFAULT_DAYS_BEFORE


async def read_renewal(session: AsyncSession) -> Renewal:
    """The stored choice, or the default."""
    row = await session.get(AppSetting, RENEWAL_KEY)
    match row.value if row is not None else None:
        case {"automatic": bool(automatic), "days_before": int(days)} if (
            MIN_DAYS_BEFORE <= days <= MAX_DAYS_BEFORE
        ):
            return Renewal(automatic, days)
        case _:
            return Renewal()


async def save_renewal(session: AsyncSession, renewal: Renewal) -> None:
    """Keep the choice."""
    value = asdict(renewal)
    await session.execute(
        insert(AppSetting)
        .values(key=RENEWAL_KEY, value=value)
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": utc_now()}
        )
    )


def due_at(current: Installed, renewal: Renewal) -> datetime:
    """From when the certificate is renewed: `days_before` its end, but not before a third of its
    life has passed. Without that, a number of days longer than a certificate lasts would ask Let's
    Encrypt for a new one at every check, and run into its limits."""
    lifetime = current.expires_at - current.issued_at
    return max(
        current.expires_at - timedelta(days=renewal.days_before),
        current.issued_at + lifetime / 3,
    )


def start_renewal(board: JobBoard, settings: Settings, current: Installed) -> Job:
    """Renew the installed certificate now, with the host, provider and email it was made with."""
    return start_job(
        board,
        settings,
        kind="renew",
        host=current.host,
        provider_id=current.provider,
        email=current.email,
        scope="admin",
    )


def renew_if_due(board: JobBoard, settings: Settings, renewal: Renewal) -> Job | None:
    """Renew the installed certificate when its time has come. Returns the job, or None when
    nothing was due (or it could not be started)."""
    current = installed(settings)
    if (
        not renewal.automatic
        or current is None
        or current.provider not in BY_ID
        or utc_now() < due_at(current, renewal)
    ):
        return None
    try:
        return start_renewal(board, settings, current)
    except AppError:
        return None  # another job is running; the next check tries again


async def renewal_loop(
    board: JobBoard,
    settings: Settings,
    database: Database,
    every_seconds: float = CHECK_EVERY_S,
    first_delay: float = FIRST_CHECK_S,
) -> None:
    """Check whether the certificate is due, soon after the start and then twice a day. Ends only
    when cancelled."""
    await asyncio.sleep(first_delay)
    while True:
        try:
            async with database.sessions() as session:
                renewal = await read_renewal(session)
            renew_if_due(board, settings, renewal)
        except Exception:  # the loop must outlive one bad check
            log.exception("renewal_check_failed")
        await asyncio.sleep(every_seconds)
