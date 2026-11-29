"""The usage routes: the summary the page draws, and the ledger as a CSV for accounting."""

import csv
import io
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import select

from app.auth import audit
from app.auth.deps import Admin, SignedIn
from app.db.base import utc_now
from app.db.models import Mission, UsageLedger
from app.db.session import SessionDep
from app.findings.exchange import safe_cell
from app.usage.schemas import UsageSummary
from app.usage.service import summarize, window

router = APIRouter(prefix="/api/usage", tags=["usage"])

Days = Annotated[int, Query(ge=1, le=366)]
EXPORT_LIMIT = 50_000
EXPORT_COLUMNS = (
    "time",
    "provider",
    "model",
    "agent",
    "mission",
    "pentest",
    "input_tokens",
    "output_tokens",
    "thinking_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "cache_write_long_tokens",
    "latency_ms",
    "cost_usd",
)


@router.get("")
async def read_usage(_who: SignedIn, session: SessionDep, days: Days = 30) -> UsageSummary:
    """Tokens, latency and estimated cost for the last `days` days, by day, provider, model, agent
    and pentest, with every provider budget. Anyone signed in can read it, as the overview shows
    the spend too."""
    return await summarize(session, days)


def _csv(rows: Sequence[tuple[UsageLedger, uuid.UUID | None]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(EXPORT_COLUMNS)
    for call, pentest_id in rows:
        cost: Decimal | None = call.cost_usd
        cells = (
            call.created_at.isoformat(),
            call.provider_name,
            call.model_id,
            call.agent,
            call.run_id,
            pentest_id,
            call.input_tokens,
            call.output_tokens,
            call.thinking_tokens,
            call.cache_read_tokens,
            call.cache_write_tokens,
            call.cache_write_long_tokens,
            call.latency_ms,
            None if cost is None else f"{cost:f}",
        )
        writer.writerow([safe_cell(cell) for cell in cells])
    return out.getvalue()


@router.get("/export")
async def export_usage(
    request: Request, who: Admin, session: SessionDep, days: Days = 30
) -> Response:
    """The calls of the last `days` days, newest first, as a CSV (an administrator only: it names
    every agent and pentest). A call without a known price has an empty cost."""
    since, until = window(days, utc_now())
    found = await session.execute(
        select(UsageLedger, Mission.pentest_id)
        .outerjoin(Mission, Mission.id == UsageLedger.run_id)
        .where(UsageLedger.created_at >= since, UsageLedger.created_at < until)
        .order_by(UsageLedger.created_at.desc())
        .limit(EXPORT_LIMIT)
    )
    rows = [(call, pentest_id) for call, pentest_id in found]
    audit.record(
        session,
        request,
        "usage.export",
        actor=who.user,
        detail={"days": days, "count": len(rows)},
    )
    stamp = utc_now().strftime("%Y%m%d")
    return Response(
        _csv(rows),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="blindspot-usage-{stamp}.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
