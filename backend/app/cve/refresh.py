"""The daily download of the CISA KEV list and the EPSS scores."""

import asyncio

import structlog

from app.cve.service import Enrichment
from app.db.session import Database

log = structlog.get_logger()

FIRST_DELAY_S = 120.0


async def refresh_loop(
    cve: Enrichment, database: Database, hours: int, first_delay: float = FIRST_DELAY_S
) -> None:
    """Wait a little after the server starts (so it is not busy with both), then download every
    `hours` hours. With 0 hours it does nothing. A failed download is logged and tried again at
    the next time; the data already kept is not touched. Ends only when cancelled."""
    if hours <= 0:
        return
    await asyncio.sleep(first_delay)
    while True:
        try:
            async with database.sessions.begin() as session:
                await cve.refresh(session)
        except Exception:  # the loop must outlive one bad download
            log.exception("cve_refresh_failed")
        await asyncio.sleep(hours * 3600)
