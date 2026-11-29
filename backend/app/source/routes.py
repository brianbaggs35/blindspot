"""Source code for white-box pentests: import it, see what was imported, read the lines around a
finding, remove it, and allow (or stop) pieces of it going to an AI provider.

Anyone signed in can read. Importing, removing and the AI switch need an administrator, and each
is in the audit trail (with sizes and the archive's fingerprint, never the code).
"""

import asyncio
import hashlib
import uuid
from typing import Annotated, Final

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import audit
from app.auth.deps import Admin, SignedIn
from app.db.base import utc_now
from app.db.models import Box, Pentest, PentestSource, PentestStatus
from app.db.session import SessionDep
from app.errors import AppError
from app.pentests.letters import safe_filename
from app.pentests.service import ensure_editable, find
from app.source import store
from app.source.archive import ArchiveError
from app.source.excerpt import ExcerptError, read_excerpt
from app.source.schemas import ConsentIn, ConsentOut, ExcerptOut, Filename, SourceOut

router = APIRouter(prefix="/api", tags=["source"])

MAX_ARCHIVE_BYTES: Final = 200 * 1024 * 1024


def view(found: PentestSource) -> SourceOut:
    consent = (
        ConsentOut(by=found.ai_consent_by_name or "", at=found.ai_consent_at)
        if found.ai_consent_at is not None
        else None
    )
    return SourceOut(
        filename=found.filename,
        sha256=found.sha256,
        archive_bytes=found.archive_bytes,
        file_count=found.file_count,
        unpacked_bytes=found.unpacked_bytes,
        skipped=found.skipped,
        languages=list(found.languages),
        imported_at=found.imported_at,
        imported_by=found.imported_by,
        ai_consent=consent,
    )


def _too_large() -> AppError:
    return AppError(
        413,
        "source_too_large",
        f"The archive is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB",
        "Leave out build output and dependencies, then try again.",
    )


async def _read_archive(request: Request) -> bytes:
    """The whole request body, refusing one that is longer than an archive may be as soon as that
    is clear, without holding more than the limit in memory."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_ARCHIVE_BYTES:
        raise _too_large()
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_ARCHIVE_BYTES:
            raise _too_large()
        chunks.append(chunk)
    return b"".join(chunks)


async def _white_box(session: AsyncSession, pentest_id: uuid.UUID) -> Pentest:
    row = await find(session, pentest_id)
    ensure_editable(row)
    if row.box != Box.WHITE.value:
        raise AppError(
            409,
            "not_white_box",
            "Source code can only be imported for a white-box pentest",
            "Change the pentest's box to white first.",
        )
    return row


async def _imported(session: AsyncSession, pentest_id: uuid.UUID) -> PentestSource:
    found = await session.get(PentestSource, pentest_id)
    if found is None:
        raise AppError(404, "no_source", "This pentest has no source code imported")
    return found


@router.put("/pentests/{pentest_id}/source")
async def import_source(
    pentest_id: uuid.UUID,
    request: Request,
    *,
    who: Admin,
    session: SessionDep,
    filename: Annotated[Filename, Query()],
) -> SourceOut:
    """Import the source code as a zip or tar archive (the request body, at most 200 MB). A
    second import replaces the first and switches the AI permission off again."""
    row = await _white_box(session, pentest_id)
    if row.status == PentestStatus.RUNNING.value:
        raise AppError(
            409,
            "pentest_running",
            "The code cannot be replaced while the pentest is running",
            "Pause the pentest first.",
        )
    data = await _read_archive(request)
    try:
        unpacked = await asyncio.to_thread(store.import_archive, row.id, data)
    except ArchiveError as error:
        raise AppError(422, "bad_archive", str(error)) from None
    old = await session.get(PentestSource, row.id)
    if old is not None:
        await session.delete(old)
        await session.flush()
    kept = PentestSource(
        pentest_id=row.id,
        filename=safe_filename(filename),
        sha256=hashlib.sha256(data).hexdigest(),
        archive_bytes=len(data),
        file_count=unpacked.files,
        unpacked_bytes=unpacked.bytes,
        skipped=unpacked.skipped,
        languages=unpacked.top_languages(),
        imported_by=who.user.id,
        imported_at=utc_now(),
    )
    session.add(kept)
    audit.record(
        session,
        request,
        "pentest.source.import",
        actor=who.user,
        target=("pentest", row.id),
        detail={"files": kept.file_count, "bytes": kept.unpacked_bytes, "sha256": kept.sha256},
    )
    await session.flush()
    return view(kept)


@router.get("/pentests/{pentest_id}/source")
async def get_source(
    pentest_id: uuid.UUID, _who: SignedIn, session: SessionDep
) -> SourceOut | None:
    """What was imported, or nothing when no code is imported."""
    await find(session, pentest_id)
    found = await session.get(PentestSource, pentest_id)
    return view(found) if found is not None else None


@router.delete("/pentests/{pentest_id}/source", status_code=204)
async def remove_source(
    pentest_id: uuid.UUID, request: Request, who: Admin, session: SessionDep
) -> Response:
    """Remove the imported code from this machine."""
    row = await find(session, pentest_id)
    ensure_editable(row)
    found = await _imported(session, pentest_id)
    await asyncio.to_thread(store.remove_all, row.id)
    await session.delete(found)
    audit.record(
        session, request, "pentest.source.remove", actor=who.user, target=("pentest", row.id)
    )
    return Response(status_code=204)


@router.put("/pentests/{pentest_id}/source/ai-consent")
async def set_ai_consent(
    pentest_id: uuid.UUID, body: ConsentIn, request: Request, who: Admin, session: SessionDep
) -> SourceOut:
    """Allow, or stop allowing, a few lines of the code at the places tools point to being sent to
    the AI provider, with secrets hidden. Off until an administrator turns it on."""
    row = await find(session, pentest_id)
    ensure_editable(row)
    found = await _imported(session, pentest_id)
    found.ai_consent_by = who.user.id if body.allow else None
    found.ai_consent_by_name = who.user.username if body.allow else None
    found.ai_consent_at = utc_now() if body.allow else None
    audit.record(
        session,
        request,
        "pentest.source.ai_consent",
        actor=who.user,
        target=("pentest", row.id),
        detail={"allow": body.allow},
    )
    await session.flush()
    return view(found)


@router.get("/pentests/{pentest_id}/source/excerpt")
async def get_excerpt(
    pentest_id: uuid.UUID,
    _who: SignedIn,
    session: SessionDep,
    path: Annotated[str, Query(min_length=1, max_length=500)],
    line: Annotated[int, Query(ge=1, le=10_000_000)],
    context: Annotated[int, Query(ge=0, le=10)] = 3,
) -> ExcerptOut:
    """The lines around one place in the imported code, with anything that looks like a secret
    hidden."""
    await find(session, pentest_id)
    await _imported(session, pentest_id)
    try:
        shown = await asyncio.to_thread(read_excerpt, pentest_id, path, line, context)
    except ExcerptError as error:
        raise AppError(404, "no_such_place", str(error)) from None
    return ExcerptOut(path=shown.path, start=shown.start, lines=shown.lines, hidden=shown.hidden)
