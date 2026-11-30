"""Building a report version's content: the one frozen snapshot every export format reads.

Nothing sealed leaves here (evidence bodies are shown through `shown_body`, the same mask and
redaction a live finding export uses; a result's raw output and discovered credentials are never
read at all, only its already-secret-free `normalized` copy). As a last line of defence, the
whole snapshot is run through `redact_value` before it is stored, exactly as logging does.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utc_now
from app.db.models import (
    Finding,
    FindingCve,
    FindingEvidence,
    Pentest,
    PentestCheck,
    PentestResult,
    PentestStatus,
    Report,
)
from app.findings.service import category_of, shown_body
from app.pentests.checklist import build, counts_of
from app.pentests.checklist import snapshot as checklist_snapshot
from app.pentests.schemas import Rules, ScopeIn
from app.redact import redact_value
from app.reports.schemas import (
    EvidenceSection,
    FindingSection,
    MethodSection,
    ReportContent,
    ReportMeta,
    ResultSection,
    RulesSection,
    ScopeSection,
)
from app.results.service import credentials_of, tool_result_of
from app.tools.parsers.schema import Severity, ToolResult
from app.tools.parsers.summary import NOTHING_TO_REPORT, summarize


def _scope_of(pentest: Pentest) -> ScopeSection:
    scope = ScopeIn.model_validate(pentest.scope)
    return ScopeSection(
        in_scope=list(scope.in_scope),
        out_of_scope=list(scope.out_of_scope),
        excluded_paths=list(scope.excluded_paths),
        methods=list(scope.methods),
    )


def _rules_of(pentest: Pentest) -> RulesSection:
    rules = Rules.model_validate(pentest.rules)
    return RulesSection(
        max_risk=rules.max_risk.value,
        allow_destructive=rules.allow_destructive,
        requests_per_second=rules.requests_per_second,
        stop_on_first_critical=rules.stop_on_first_critical,
        notes=rules.notes,
    )


async def _method_of(session: AsyncSession, pentest: Pentest) -> MethodSection:
    spec = await checklist_snapshot(session, pentest)
    rows = await session.scalars(select(PentestCheck).where(PentestCheck.pentest_id == pentest.id))
    by_test = {row.test_id: row for row in rows}
    categories = build(spec, list(pentest.features), by_test)
    counts = counts_of(categories)
    return MethodSection(
        methodology_name=spec.name,
        methodology_version=pentest.methodology_version,
        total=sum(counts.values()),
        counts=counts,
        categories=categories,
    )


def _evidence_of(rows: Iterable[FindingEvidence]) -> list[EvidenceSection]:
    return [
        EvidenceSection(kind=row.kind, title=row.title, body=shown_body(row), sealed=row.sealed)
        for row in rows
    ]


async def _findings_of(session: AsyncSession, pentest_id: uuid.UUID) -> list[FindingSection]:
    findings = list(
        await session.scalars(
            select(Finding)
            .where(Finding.pentest_id == pentest_id, Finding.not_deleted())
            .order_by(Finding.number)
        )
    )
    ids = [row.id for row in findings]
    evidence: dict[uuid.UUID, list[FindingEvidence]] = {one: [] for one in ids}
    if ids:
        for row in await session.scalars(
            select(FindingEvidence)
            .where(FindingEvidence.finding_id.in_(ids))
            .order_by(FindingEvidence.created_at, FindingEvidence.id)
        ):
            evidence[row.finding_id].append(row)
    cves: dict[uuid.UUID, list[str]] = {one: [] for one in ids}
    if ids:
        for finding_id, cve_id in await session.execute(
            select(FindingCve.finding_id, FindingCve.cve_id)
            .where(FindingCve.finding_id.in_(ids))
            .order_by(FindingCve.created_at, FindingCve.cve_id)
        ):
            cves[finding_id].append(cve_id)
    return [
        FindingSection(
            number=row.number,
            title=row.title,
            severity=Severity(row.severity),
            confidence=row.confidence,
            status=row.status,
            target=row.target,
            category=category_of(list(row.test_ids)),
            cvss31_score=row.cvss31_score,
            cvss4_score=row.cvss4_score,
            cwe=list(row.cwe),
            owasp=row.owasp,
            description=row.description,
            remediation=row.remediation,
            references=list(row.references),
            cve_ids=cves[row.id],
            evidence=_evidence_of(evidence[row.id]),
        )
        for row in findings
    ]


def _result_summary(row: PentestResult, result: ToolResult | None) -> list[str]:
    """`summarize()` reads only the secret-free `normalized` copy, so a found credential's
    existence (never its secret) is counted separately from the already-masked `credentials`
    column, the same column the live results page reads to list credentials without their
    secret (see `detail_of` in `app.results.service`)."""
    lines = summarize(result) if result else []
    count = len(credentials_of(row))
    if count:
        lines = [line for line in lines if line != NOTHING_TO_REPORT]
        plural = "credential" if count == 1 else "credentials"
        lines.append(f"{count} {plural} found (kept sealed).")
    return lines or [NOTHING_TO_REPORT]


async def _results_of(session: AsyncSession, pentest_id: uuid.UUID) -> list[ResultSection]:
    rows = await session.scalars(
        select(PentestResult)
        .where(PentestResult.pentest_id == pentest_id, PentestResult.not_deleted())
        .order_by(PentestResult.ran_at, PentestResult.id)
    )
    sections: list[ResultSection] = []
    for row in rows:
        result = tool_result_of(row)
        sections.append(
            ResultSection(
                title=row.title,
                tool_id=row.tool_id,
                status=row.status,
                top_severity=Severity(row.top_severity) if row.top_severity else None,
                issue_count=row.issue_count,
                ran_at=row.ran_at,
                summary=_result_summary(row, result),
            )
        )
    return sections


async def build_content(
    session: AsyncSession,
    pentest: Pentest,
    report: Report,
    *,
    number: int,
    generated_by_name: str | None,
) -> dict[str, object]:
    """The full, frozen content of one report version, with every secret already taken out."""
    content = ReportContent(
        meta=ReportMeta(
            title=report.title,
            template=report.template,  # pyright: ignore[reportArgumentType]
            summary=report.summary,
            pentest_name=pentest.name,
            client=pentest.client,
            box=pentest.box,
            status=PentestStatus(pentest.status).value,
            number=number,
            generated_at=utc_now(),
            generated_by=generated_by_name,
        ),
        scope=_scope_of(pentest),
        rules=_rules_of(pentest),
        method=await _method_of(session, pentest),
        findings=await _findings_of(session, pentest.id),
        results=await _results_of(session, pentest.id),
    )
    return redact_value(content.model_dump(mode="json"))
