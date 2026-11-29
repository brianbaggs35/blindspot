"""What the dashboard route gives. Everything is a count or a short list, so the page can be drawn
from one request and refreshed cheaply."""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class Posture(BaseModel):
    """Open findings (new, confirmed or waiting for a retest) by severity."""

    open_total: int
    by_severity: dict[str, int]
    fixed: int


class RecentFinding(BaseModel):
    id: uuid.UUID
    pentest_id: uuid.UUID
    pentest_name: str
    number: int
    title: str
    severity: str
    status: str
    created_at: datetime


class CoverageCategory(BaseModel):
    id: str
    name: str
    covered: int
    total: int


class Coverage(BaseModel):
    """How much of the methodology the active pentests have been through (a test counts once it is
    passed or has a finding; tests that do not apply to a target are left out)."""

    pentests: int
    covered: int
    total: int
    categories: list[CoverageCategory]


class MissionCard(BaseModel):
    id: uuid.UUID
    pentest_id: uuid.UUID
    pentest_name: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    updated_at: datetime
    spent_usd: Decimal | None
    stop_reason: str


class Missions(BaseModel):
    running: list[MissionCard]
    recent: list[MissionCard]


class Approval(BaseModel):
    mission_id: uuid.UUID
    step_id: uuid.UUID
    pentest_id: uuid.UUID
    pentest_name: str
    tool: str
    task: str
    waiting_since: datetime


class Approvals(BaseModel):
    total: int
    items: list[Approval]


class SpendProvider(BaseModel):
    id: uuid.UUID | None
    name: str
    cost_usd: Decimal
    budget_usd: Decimal | None
    hard_stop: bool
    calls: int


class Spend(BaseModel):
    month_start: datetime
    month_cost_usd: Decimal
    today_cost_usd: Decimal
    month_tokens: int
    month_calls: int
    unpriced_calls: int
    providers: list[SpendProvider]


class Problem(BaseModel):
    """Something that needs a person: where to look, and what is wrong in words."""

    kind: str
    title: str
    detail: str
    href: str


class Problems(BaseModel):
    total: int
    items: list[Problem]
    tools_ready: int
    tools_total: int
    providers_enabled: int


class PentestCounts(BaseModel):
    total: int
    draft: int
    active: int


class Dashboard(BaseModel):
    generated_at: datetime
    pentests: PentestCounts
    posture: Posture
    recent_findings: list[RecentFinding]
    coverage: Coverage
    missions: Missions
    approvals: Approvals
    spend: Spend
    problems: Problems
