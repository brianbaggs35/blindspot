"""What the usage routes give. Every group carries the same figures, so the page can show any of
them as a table or a chart."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


class Figures(BaseModel):
    """What a set of calls used. Cache write counts both the short and the long cache."""

    calls: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal
    unpriced_calls: int
    avg_latency_ms: int
    cache_hit_rate: float | None


class Group(Figures):
    """One row of a breakdown. `key` tells rows apart (a day, an id or a name); `label` is what a
    person reads."""

    key: str
    label: str


class Day(Figures):
    day: date


BudgetState = Literal["ok", "warning", "over"]


class Budget(BaseModel):
    """A provider's monthly budget and where it stands. `warning` starts at 80%."""

    provider_id: str
    name: str
    budget_usd: Decimal
    spent_usd: Decimal
    percent: int
    state: BudgetState
    hard_stop: bool


class UsageSummary(BaseModel):
    since: datetime
    until: datetime
    days: int
    month_start: datetime
    totals: Figures
    by_day: list[Day]
    by_provider: list[Group]
    by_model: list[Group]
    by_agent: list[Group]
    by_pentest: list[Group]
    budgets: list[Budget]
