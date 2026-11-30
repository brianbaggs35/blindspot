"""Reports: a title and an executive summary a person writes, generated into numbered versions
that freeze the pentest's scope, method, findings and raw results, previewed, and exported as
JSON, Markdown, HTML or PDF.

Anyone signed in can read, preview and export. Creating, changing, deleting and generating a new
version needs an administrator, and a pentest that is archived or in the trash cannot gain a new
report or version (existing reports stay readable).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import select

from app.auth import audit
from app.auth.deps import Admin, SignedIn
from app.db.models import Report
from app.db.session import SessionDep
from app.pentests.service import ensure_editable
from app.pentests.service import find as find_pentest
from app.reports import service
from app.reports.exporters import export as export_content
from app.reports.schemas import (
    ExportFormat,
    ReportContent,
    ReportIn,
    ReportOut,
    ReportPatch,
    ReportSummary,
)

router = APIRouter(prefix="/api", tags=["reports"])


async def _report(session: SessionDep, report_id: uuid.UUID) -> Report:
    return await service.find(session, report_id)


@router.post("/pentests/{pentest_id}/reports", status_code=201)
async def create_report(
    pentest_id: uuid.UUID, body: ReportIn, request: Request, who: Admin, session: SessionDep
) -> ReportOut:
    pentest = await find_pentest(session, pentest_id)
    ensure_editable(pentest)
    row = await service.create_report(session, pentest.id, body, who.user.id)
    audit.record(session, request, "report.create", actor=who.user, target=("report", row.id))
    await session.flush()
    return await service.detail_of(session, row)


@router.get("/pentests/{pentest_id}/reports")
async def list_reports(
    pentest_id: uuid.UUID, _who: SignedIn, session: SessionDep
) -> list[ReportSummary]:
    await find_pentest(session, pentest_id)
    rows = list(
        await session.scalars(
            select(Report)
            .where(Report.pentest_id == pentest_id, Report.not_deleted())
            .order_by(Report.created_at.desc())
        )
    )
    return await service.summaries(session, rows)


@router.get("/reports/{report_id}")
async def get_report(report_id: uuid.UUID, _who: SignedIn, session: SessionDep) -> ReportOut:
    return await service.detail_of(session, await _report(session, report_id))


@router.patch("/reports/{report_id}")
async def patch_report(
    report_id: uuid.UUID, body: ReportPatch, request: Request, who: Admin, session: SessionDep
) -> ReportOut:
    row = await _report(session, report_id)
    service.apply_patch(row, body)
    audit.record(session, request, "report.update", actor=who.user, target=("report", row.id))
    await session.flush()
    return await service.detail_of(session, row)


@router.delete("/reports/{report_id}", status_code=204)
async def delete_report(
    report_id: uuid.UUID, request: Request, who: Admin, session: SessionDep
) -> Response:
    row = await _report(session, report_id)
    row.mark_deleted()
    audit.record(session, request, "report.delete", actor=who.user, target=("report", row.id))
    await session.flush()
    return Response(status_code=204)


@router.post("/reports/{report_id}/versions", status_code=201)
async def generate_version(
    report_id: uuid.UUID, request: Request, who: Admin, session: SessionDep
) -> ReportOut:
    row = await _report(session, report_id)
    pentest = await find_pentest(session, row.pentest_id)
    ensure_editable(pentest)
    version = await service.generate_version(session, pentest, row, who.user)
    audit.record(
        session,
        request,
        "report.generate",
        actor=who.user,
        target=("report", row.id),
        detail={"number": version.number},
    )
    await session.flush()
    return await service.detail_of(session, row)


@router.get("/reports/{report_id}/versions/{number}")
async def preview_version(
    report_id: uuid.UUID, number: int, _who: SignedIn, session: SessionDep
) -> ReportContent:
    row = await _report(session, report_id)
    version = await service.version_of(session, row, number)
    return ReportContent.model_validate(version.content)


@router.get("/reports/{report_id}/versions/{number}/export")
async def export_version(
    report_id: uuid.UUID,
    number: int,
    request: Request,
    who: SignedIn,
    session: SessionDep,
    *,
    format: Annotated[ExportFormat, Query()] = "json",  # noqa: A002  # the name the query has
) -> Response:
    row = await _report(session, report_id)
    version = await service.version_of(session, row, number)
    content = ReportContent.model_validate(version.content)
    data, media_type = export_content(content, format)
    extension = "md" if format == "markdown" else format
    audit.record(
        session,
        request,
        "report.export",
        actor=who.user,
        target=("report", row.id),
        detail={"format": format, "number": number},
    )
    await session.flush()
    return Response(
        data,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="report-{row.id}-v{number}.{extension}"'
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )
