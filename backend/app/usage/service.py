"""Working out the usage page. Each breakdown is one grouped query over the ledger; the ledger is
indexed by time, so a range reads only the rows in it."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement, SQLColumnExpression

from app.ai.ledger import month_start, spend_this_month
from app.db.base import utc_now
from app.db.models import AiProvider, Mission, Pentest, UsageLedger
from app.usage.schemas import Budget, BudgetState, Day, Figures, Group, UsageSummary

MAX_GROUPS = 50
WARNING = Decimal("0.8")
NO_PENTEST = "none"

_CACHE_WRITE = UsageLedger.cache_write_tokens + UsageLedger.cache_write_long_tokens
_FIGURES = (
    func.count().label("calls"),
    func.coalesce(func.sum(UsageLedger.input_tokens), 0).label("input"),
    func.coalesce(func.sum(UsageLedger.output_tokens), 0).label("output"),
    func.coalesce(func.sum(UsageLedger.thinking_tokens), 0).label("thinking"),
    func.coalesce(func.sum(UsageLedger.cache_read_tokens), 0).label("cache_read"),
    func.coalesce(func.sum(_CACHE_WRITE), 0).label("cache_write"),
    func.coalesce(func.sum(UsageLedger.cost_usd), 0).label("cost"),
    func.count().filter(UsageLedger.cost_usd.is_(None)).label("unpriced"),
    func.coalesce(func.avg(UsageLedger.latency_ms), 0).label("latency"),
)


def hit_rate(read: int, fresh: int, written: int) -> float | None:
    """The share of the input that came from the cache: read / (new input + read + written). None
    when nothing was sent in."""
    total = fresh + read + written
    return None if total == 0 else read / total


def figures_of(row: Any) -> Figures:
    """The figures of one aggregate row (the columns of `_FIGURES`, in order)."""
    return Figures(
        calls=int(row.calls),
        input_tokens=int(row.input),
        output_tokens=int(row.output),
        thinking_tokens=int(row.thinking),
        cache_read_tokens=int(row.cache_read),
        cache_write_tokens=int(row.cache_write),
        cost_usd=Decimal(str(row.cost)),
        unpriced_calls=int(row.unpriced),
        avg_latency_ms=round(float(row.latency)),
        cache_hit_rate=hit_rate(int(row.cache_read), int(row.input), int(row.cache_write)),
    )


def _in_range(since: datetime, until: datetime) -> tuple[ColumnElement[bool], ...]:
    return (UsageLedger.created_at >= since, UsageLedger.created_at < until)


async def totals(session: AsyncSession, since: datetime, until: datetime) -> Figures:
    row = (await session.execute(select(*_FIGURES).where(*_in_range(since, until)))).one()
    return figures_of(row)


async def grouped(
    session: AsyncSession,
    since: datetime,
    until: datetime,
    key: SQLColumnExpression[Any],
    label: SQLColumnExpression[Any],
    *,
    joins: Sequence[tuple[Any, ColumnElement[bool]]] = (),
) -> list[Group]:
    """The most expensive groups first. `joins` are outer joins for a breakdown that is not on the
    ledger itself."""
    columns: list[Any] = [key.label("key"), label.label("label"), *_FIGURES]
    query = select(*columns).select_from(UsageLedger)
    for target, on in joins:
        query = query.outerjoin(target, on)
    rows = await session.execute(
        query.where(*_in_range(since, until))
        .group_by(key, label)
        .order_by(func.coalesce(func.sum(UsageLedger.cost_usd), 0).desc(), key)
        .limit(MAX_GROUPS)
    )
    return [Group(key=str(r.key), label=str(r.label), **figures_of(r).model_dump()) for r in rows]


async def per_day(session: AsyncSession, since: datetime, until: datetime) -> list[Day]:
    """Every day in the range, quiet ones too, so a chart has no gaps. Days are UTC days."""
    day = cast(func.timezone("UTC", UsageLedger.created_at), Date)
    rows = await session.execute(
        select(day.label("day"), *_FIGURES).where(*_in_range(since, until)).group_by(day)
    )
    found = {r.day: figures_of(r) for r in rows}
    first = since.astimezone(UTC).date()
    last = (until - timedelta(microseconds=1)).astimezone(UTC).date()
    days: list[Day] = []
    for offset in range((last - first).days + 1):
        one = first + timedelta(days=offset)
        days.append(Day(day=one, **(found.get(one) or EMPTY).model_dump()))
    return days


EMPTY = Figures(
    calls=0,
    input_tokens=0,
    output_tokens=0,
    thinking_tokens=0,
    cache_read_tokens=0,
    cache_write_tokens=0,
    cost_usd=Decimal(0),
    unpriced_calls=0,
    avg_latency_ms=0,
    cache_hit_rate=None,
)


def budget_state(spent: Decimal, budget: Decimal) -> BudgetState:
    if spent >= budget:
        return "over"
    return "warning" if spent >= budget * WARNING else "ok"


async def budgets(session: AsyncSession, now: datetime) -> list[Budget]:
    """Every provider that has a budget, with what it has spent since the month began."""
    providers = await session.scalars(
        select(AiProvider)
        .where(AiProvider.monthly_budget_usd.is_not(None))
        .order_by(AiProvider.name)
    )
    spent = await spend_this_month(session, now)
    found: list[Budget] = []
    for provider in providers:
        limit = provider.monthly_budget_usd or Decimal(0)  # the query keeps only those with one
        used = spent.get(provider.id, Decimal(0))
        found.append(
            Budget(
                provider_id=str(provider.id),
                name=provider.name,
                budget_usd=limit,
                spent_usd=used,
                percent=100 if limit <= 0 else min(999, int(used * 100 / limit)),
                state=budget_state(used, limit),
                hard_stop=provider.hard_stop,
            )
        )
    return found


def window(days: int, now: datetime) -> tuple[datetime, datetime]:
    """The last `days` days up to the end of today (UTC), so today is always in it."""
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=days - 1), today + timedelta(days=1)


async def summarize(session: AsyncSession, days: int, now: datetime | None = None) -> UsageSummary:
    now = now or utc_now()
    since, until = window(days, now)
    pentest_key = func.coalesce(cast(Pentest.id, String), NO_PENTEST)
    pentest_label = func.coalesce(Pentest.name, "Not tied to a pentest")
    return UsageSummary(
        since=since,
        until=until,
        days=days,
        month_start=month_start(now),
        totals=await totals(session, since, until),
        by_day=await per_day(session, since, until),
        by_provider=await grouped(
            session, since, until, UsageLedger.provider_name, UsageLedger.provider_name
        ),
        by_model=await grouped(session, since, until, UsageLedger.model_id, UsageLedger.model_id),
        by_agent=await grouped(
            session,
            since,
            until,
            func.coalesce(UsageLedger.agent, "none"),
            func.coalesce(UsageLedger.agent, "No agent"),
        ),
        by_pentest=await grouped(
            session,
            since,
            until,
            pentest_key,
            pentest_label,
            joins=[
                (Mission, Mission.id == UsageLedger.run_id),
                (Pentest, Pentest.id == Mission.pentest_id),
            ],
        ),
        budgets=await budgets(session, now),
    )
