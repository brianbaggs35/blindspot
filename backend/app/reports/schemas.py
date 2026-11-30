"""What the reports routes take and give, and the shape of a generated version's content: the
one structure every export format (JSON, Markdown, HTML, PDF) is built from."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.methodology.spec import Strict
from app.pentests.checklist import CategoryOut
from app.tools.parsers.schema import Severity

MAX_SUMMARY = 20_000

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Summary = Annotated[str, StringConstraints(max_length=MAX_SUMMARY)]
Template = Literal["standard", "executive"]
ExportFormat = Literal["json", "markdown", "html", "pdf"]


class ReportIn(Strict):
    title: Title
    template: Template = "standard"
    summary: Summary = ""


class ReportPatch(Strict):
    title: Title | None = None
    template: Template | None = None
    summary: Summary | None = None


class ReportSummary(BaseModel):
    id: uuid.UUID
    pentest_id: uuid.UUID
    title: str
    template: Template
    updated_at: datetime
    latest_version: int | None


class VersionSummary(BaseModel):
    number: int
    generated_at: datetime
    generated_by: str | None


class ReportOut(ReportSummary):
    summary: str
    created_at: datetime
    versions: list[VersionSummary]


# --- A generated version's content --------------------------------------------------------


class ScopeSection(BaseModel):
    in_scope: list[str]
    out_of_scope: list[str]
    excluded_paths: list[str]
    methods: list[str]


class RulesSection(BaseModel):
    max_risk: str
    allow_destructive: bool
    requests_per_second: float
    stop_on_first_critical: bool
    notes: str


class MethodSection(BaseModel):
    methodology_name: str
    methodology_version: int
    total: int
    counts: dict[str, int]
    categories: list[CategoryOut]


class EvidenceSection(BaseModel):
    kind: str
    title: str
    body: str | None
    sealed: bool


class FindingSection(BaseModel):
    number: int
    title: str
    severity: Severity
    confidence: str
    status: str
    target: str
    category: str
    cvss31_score: Decimal | None
    cvss4_score: Decimal | None
    cwe: list[str]
    owasp: str | None
    description: str
    remediation: str
    references: list[str]
    cve_ids: list[str]
    evidence: list[EvidenceSection]


class ResultSection(BaseModel):
    title: str
    tool_id: str | None
    status: str
    top_severity: Severity | None
    issue_count: int
    ran_at: datetime
    summary: list[str]


class ReportMeta(BaseModel):
    title: str
    template: Template
    summary: str
    pentest_name: str
    client: str | None
    box: str
    status: str
    number: int
    generated_at: datetime
    generated_by: str | None


class ReportContent(BaseModel):
    meta: ReportMeta
    scope: ScopeSection
    rules: RulesSection
    method: MethodSection
    findings: list[FindingSection]
    results: list[ResultSection]
