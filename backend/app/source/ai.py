"""The one place where lines of the imported code may be handed to an AI provider.

Nothing about the code reaches a model unless an administrator allowed it for this pentest (the
switch is off until then, and an import clears it). What is handed over is a few lines around
each place a static tool pointed at, with anything that looks like a secret hidden, and never a
place a secret scanner found. The same function is the only way an excerpt gets into an agent's
notes, so a test of it covers every path.
"""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PentestSource
from app.source.excerpt import ExcerptError, read_excerpt
from app.tools.parsers.schema import ToolResult

MAX_PLACES = 8
CONTEXT_LINES = 1
WITHHELD_TAG = "secret"  # the tag of a finding whose code is never shown to the AI
_MAX_CODE_CHARS = 240


async def consent_given(session: AsyncSession, pentest_id: uuid.UUID) -> bool:
    """Whether pieces of this pentest's code may be sent to an AI provider."""
    found = await session.get(PentestSource, pentest_id)
    return found is not None and found.ai_consent_at is not None


def _line_for(pentest_id: uuid.UUID, title: str, path: str, line: int) -> str | None:
    try:
        shown = read_excerpt(pentest_id, path, line, CONTEXT_LINES)
    except ExcerptError, OSError:
        return None
    code = " | ".join(row.strip() for row in shown.lines if row.strip())[:_MAX_CODE_CHARS]
    return f"{path}:{line} {title}: {code}" if code else None


async def code_notes(session: AsyncSession, pentest_id: uuid.UUID, result: ToolResult) -> list[str]:
    """Lines for an agent's notes that quote the code at the places a tool found something. Empty
    unless the pentest allows it."""
    if not await consent_given(session, pentest_id):
        return []
    places = [
        (issue.title, issue.location)
        for issue in result.issues
        if issue.location is not None and WITHHELD_TAG not in issue.tags
    ][:MAX_PLACES]
    lines = await asyncio.gather(
        *(
            asyncio.to_thread(_line_for, pentest_id, title, where.path, where.line)
            for title, where in places
        )
    )
    return [line for line in lines if line]
