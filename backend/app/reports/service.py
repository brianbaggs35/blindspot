"""Making, changing and generating reports. Routes call this and nothing else writes a report or
version row."""

import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Pentest, Report, ReportVersion, User
from app.errors import AppError
from app.findings.service import pairs
from app.reports.content import build_content
from app.reports.schemas import (
    ReportIn,
    ReportOut,
    ReportPatch,
    ReportSummary,
    VersionSummary,
)

MAX_REPORTS_PER_PENTEST = 200
MAX_VERSIONS_PER_REPORT = 500


async def ensure_room(session: AsyncSession, pentest_id: uuid.UUID) -> None:
    count = await session.scalar(
        select(func.count()).select_from(Report).where(Report.pentest_id == pentest_id)
    )
    if (count or 0) >= MAX_REPORTS_PER_PENTEST:
        raise AppError(
            409,
            "too_many_reports",
            f"A pentest keeps at most {MAX_REPORTS_PER_PENTEST} reports",
            "Delete reports you no longer need.",
        )


async def next_number(session: AsyncSession, report_id: uuid.UUID) -> int:
    """The next version number of the report. Two requests at once would take the same one, so a
    report's versions are numbered under a lock that lasts until the request commits."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"report:{report_id}"},
    )
    highest = await session.scalar(
        select(func.max(ReportVersion.number)).where(ReportVersion.report_id == report_id)
    )
    return (highest or 0) + 1


async def create_report(
    session: AsyncSession, pentest_id: uuid.UUID, data: ReportIn, created_by: uuid.UUID | None
) -> Report:
    await ensure_room(session, pentest_id)
    row = Report(
        pentest_id=pentest_id,
        title=data.title,
        template=data.template,
        summary=data.summary,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    return row


def apply_patch(row: Report, body: ReportPatch) -> None:
    if body.title is not None:
        row.title = body.title
    if body.template is not None:
        row.template = body.template
    if body.summary is not None:
        row.summary = body.summary


async def find(session: AsyncSession, report_id: uuid.UUID) -> Report:
    row = await session.get(Report, report_id)
    if row is None or row.deleted_at is not None:
        raise AppError(404, "report_not_found", "There is no such report")
    return row


async def versions_of(session: AsyncSession, report_id: uuid.UUID) -> list[ReportVersion]:
    return list(
        await session.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report_id)
            .order_by(ReportVersion.number.desc())
        )
    )


async def version_of(session: AsyncSession, report: Report, number: int) -> ReportVersion:
    row = await session.scalar(
        select(ReportVersion).where(
            ReportVersion.report_id == report.id, ReportVersion.number == number
        )
    )
    if row is None:
        raise AppError(404, "version_not_found", "This report has no such version")
    return row


async def _names_of(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return await pairs(session, select(User.id, User.display_name).where(User.id.in_(ids)))


def summary_of(row: Report, latest_version: int | None) -> ReportSummary:
    return ReportSummary(
        id=row.id,
        pentest_id=row.pentest_id,
        title=row.title,
        template=row.template,  # pyright: ignore[reportArgumentType]
        updated_at=row.updated_at,
        latest_version=latest_version,
    )


async def summaries(session: AsyncSession, rows: list[Report]) -> list[ReportSummary]:
    ids = [row.id for row in rows]
    latest = (
        await pairs(
            session,
            select(ReportVersion.report_id, func.max(ReportVersion.number))
            .where(ReportVersion.report_id.in_(ids))
            .group_by(ReportVersion.report_id),
        )
        if ids
        else {}
    )
    return [summary_of(row, latest.get(row.id)) for row in rows]


async def detail_of(session: AsyncSession, row: Report) -> ReportOut:
    versions = await versions_of(session, row.id)
    names = await _names_of(session, {v.generated_by for v in versions if v.generated_by})
    return ReportOut(
        **summary_of(row, versions[0].number if versions else None).model_dump(),
        summary=row.summary,
        created_at=row.created_at,
        versions=[
            VersionSummary(
                number=v.number,
                generated_at=v.generated_at,
                generated_by=names.get(v.generated_by) if v.generated_by else None,
            )
            for v in versions
        ],
    )


async def generate_version(
    session: AsyncSession, pentest: Pentest, report: Report, actor: User | None
) -> ReportVersion:
    count = await session.scalar(
        select(func.count()).select_from(ReportVersion).where(ReportVersion.report_id == report.id)
    )
    if (count or 0) >= MAX_VERSIONS_PER_REPORT:
        raise AppError(
            409,
            "too_many_versions",
            f"A report keeps at most {MAX_VERSIONS_PER_REPORT} versions",
        )
    number = await next_number(session, report.id)
    content = await build_content(
        session,
        pentest,
        report,
        number=number,
        generated_by_name=actor.display_name if actor else None,
    )
    row = ReportVersion(
        report_id=report.id,
        number=number,
        content=content,
        generated_by=actor.id if actor else None,
    )
    session.add(row)
    await session.flush()
    return row
