"""The CVE routes. Anyone signed in can read and look things up. Changing the settings, starting
a download and choosing a finding's CVEs need an administrator, and each is in the audit trail.

A lookup can call a public service, so it is limited by that service's own rules (see http.py) and
answers from the cache when the service cannot be reached.
"""

import uuid
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import audit
from app.auth.deps import Admin, SignedIn
from app.cve.http import SourceError
from app.cve.schemas import (
    CveId,
    CveList,
    CveOut,
    FeedOut,
    FindingCvesIn,
    MatchIn,
    SettingsIn,
    StatusOut,
)
from app.cve.service import Enrichment
from app.db.models import CveSetting, Finding, FindingCve
from app.db.session import SessionDep
from app.errors import AppError
from app.findings import service as findings
from app.pentests.service import ensure_editable, find

router = APIRouter(prefix="/api", tags=["cve"])


def get_enrichment(request: Request) -> Enrichment:
    """The sources and the cache's rules (the tests put fakes in `app.state.cve`)."""
    return cast("Enrichment", request.app.state.cve)


Cve = Annotated[Enrichment, Depends(get_enrichment)]


def _unreachable(error: SourceError) -> AppError:
    return AppError(
        503,
        "cve_sources_unreachable",
        "The CVE services could not be reached",
        f"{error}. Nothing is cached for this yet.",
    )


@router.get("/cve/status")
async def cve_status(_who: SignedIn, session: SessionDep, cve: Cve) -> StatusOut:
    """How fresh the downloaded lists are, which services are paused, and whether a key is set."""
    return await cve.status(session)


@router.post("/cve/refresh")
async def cve_refresh(request: Request, who: Admin, session: SessionDep, cve: Cve) -> list[FeedOut]:
    """Download the KEV list and the EPSS scores now (the app also does it daily)."""
    feeds = await cve.refresh(session)
    audit.record(
        session,
        request,
        "cve.refresh",
        actor=who.user,
        target=("setting", "cve"),
        detail={one.name: one.error or "ok" for one in feeds},
    )
    return feeds


@router.put("/cve/settings")
async def put_cve_settings(
    body: SettingsIn, request: Request, who: Admin, session: SessionDep, cve: Cve
) -> StatusOut:
    """Set or remove the NVD API key. The key is sealed; only its last four characters are shown."""
    row = await session.get(CveSetting, 1)
    if row is None:
        row = CveSetting(id=1)
        session.add(row)
    row.nvd_api_key = body.nvd_api_key
    row.key_last4 = body.nvd_api_key[-4:] if body.nvd_api_key else None
    audit.record(
        session,
        request,
        "cve.settings",
        actor=who.user,
        target=("setting", "cve"),
        detail={"nvd_key": "set" if body.nvd_api_key else "removed"},
    )
    await session.flush()
    return await cve.status(session)


@router.post("/cve/match")
async def match_cves(body: MatchIn, _who: SignedIn, session: SessionDep, cve: Cve) -> CveList:
    """The CVEs of a product and version, the most worrying first."""
    try:
        return CveList(cves=await cve.match(session, body))
    except SourceError as error:
        raise _unreachable(error) from error


@router.get("/cve/{cve_id}")
async def get_cve(
    cve_id: Annotated[CveId, Path()], _who: SignedIn, session: SessionDep, cve: Cve
) -> CveOut:
    """One CVE with its CVSS, KEV status and EPSS. A CVE no source describes (yet) is `known: false`
    with the reason in `notes`."""
    (found,) = await cve.lookup(session, [cve_id])
    return found


async def _finding(session: AsyncSession, pentest_id: uuid.UUID, finding_id: uuid.UUID) -> Finding:
    row = await session.get(Finding, finding_id)
    if row is None or row.pentest_id != pentest_id:
        raise AppError(404, "finding_not_found", "There is no such finding")
    return row


async def _ids_of(session: AsyncSession, finding_id: uuid.UUID) -> list[str]:
    return list(
        await session.scalars(
            select(FindingCve.cve_id)
            .where(FindingCve.finding_id == finding_id)
            .order_by(FindingCve.created_at, FindingCve.cve_id)
        )
    )


@router.get("/pentests/{pentest_id}/findings/{finding_id}/cves")
async def finding_cves(
    pentest_id: uuid.UUID, finding_id: uuid.UUID, _who: SignedIn, session: SessionDep, cve: Cve
) -> CveList:
    """The CVEs of a finding, each with its CVSS, KEV status and EPSS (from the cache when the
    services cannot be reached, marked stale)."""
    await find(session, pentest_id)
    row = await _finding(session, pentest_id, finding_id)
    return CveList(cves=await cve.lookup(session, await _ids_of(session, row.id)))


@router.put("/pentests/{pentest_id}/findings/{finding_id}/cves")
async def set_finding_cves(  # the ids, the body and the dependencies
    pentest_id: uuid.UUID,
    finding_id: uuid.UUID,
    *,
    body: FindingCvesIn,
    request: Request,
    who: Admin,
    session: SessionDep,
    cve: Cve,
) -> CveList:
    """Replace the CVEs of a finding."""
    ensure_editable(await find(session, pentest_id))
    row = await _finding(session, pentest_id, finding_id)
    if row.deleted_at is not None:
        raise AppError(409, "in_trash", "This finding is in the trash", "Restore it first.")
    wanted = list(dict.fromkeys(body.ids))
    before = await _ids_of(session, row.id)
    if set(before) != set(wanted):
        await session.execute(delete(FindingCve).where(FindingCve.finding_id == row.id))
        session.add_all(FindingCve(finding_id=row.id, cve_id=one) for one in wanted)
        findings.add_event(
            session,
            row.id,
            "cves",
            who.user.id,
            added=sorted(set(wanted) - set(before)),
            removed=sorted(set(before) - set(wanted)),
        )
        audit.record(
            session,
            request,
            "finding.cves",
            actor=who.user,
            target=("finding", row.id),
            detail={"count": len(wanted)},
        )
        await session.flush()
    return CveList(cves=await cve.lookup(session, wanted))
