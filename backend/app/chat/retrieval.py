"""Finding the rows a question is about. Every row that goes to the model has an id the model can
cite (F-7 for finding 7, R-2 for the second result, M-1 for the latest mission), and the page links
that id to the row. Only what a signed-in person may already read is gathered, and never what is
sealed (raw tool output, evidence text, discovered credentials)."""

import re
import uuid
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.agents.store import spent_of
from app.db.models import (
    Finding,
    Mission,
    MissionStep,
    Pentest,
    PentestResult,
)

MAX_FINDINGS = 15
MAX_RESULTS = 8
MAX_MISSIONS = 4
MAX_PENTESTS = 10
DETAIL = 300
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
_WORDS = re.compile(r"[a-z0-9]{4,}")


@dataclass(frozen=True)
class Source:
    """One row the answer may rest on."""

    id: str
    kind: str  # pentest | finding | result | mission
    label: str
    text: str
    href: str
    pentest_id: uuid.UUID
    row_id: uuid.UUID
    state: str = ""
    has_test: bool = False


def words(text: str) -> set[str]:
    return set(_WORDS.findall(text.lower()))


def _cut(text: str, limit: int = DETAIL) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _rank(question: set[str], *parts: str) -> int:
    """How many of the question's words a row uses; rows that use more come first."""
    return len(question & words(" ".join(parts)))


def _severity_rank() -> object:
    return case(SEVERITY_ORDER, value=Finding.severity, else_=len(SEVERITY_ORDER))


def pentest_source(pentest: Pentest, number: int = 1) -> Source:
    scope = cast("dict[str, Any]", pentest.scope or {})
    listed = cast("list[Any]", scope.get("in_scope", []))
    in_scope = ", ".join(str(one) for one in listed[:10]) or "nothing yet"
    text = (
        f"Pentest {pentest.name} ({pentest.box}-box), status {pentest.status}. "
        f"In scope: {in_scope}. {_cut(pentest.description, 200)}"
    )
    return Source(
        id=f"P-{number}",
        kind="pentest",
        label=pentest.name,
        text=text,
        href=f"/pentests/{pentest.id}",
        pentest_id=pentest.id,
        row_id=pentest.id,
        state=pentest.status,
    )


async def findings_of(session: AsyncSession, pentest: Pentest, question: set[str]) -> list[Source]:
    rows = (
        await session.scalars(
            select(Finding)
            .where(Finding.pentest_id == pentest.id, Finding.deleted_at.is_(None))
            .order_by(_severity_rank(), Finding.number)  # type: ignore[arg-type]
            .limit(200)
        )
    ).all()
    ranked = sorted(
        rows,
        key=lambda one: (
            -_rank(question, one.title, one.description, one.target),
            SEVERITY_ORDER.get(one.severity, 9),
            one.number,
        ),
    )[:MAX_FINDINGS]
    return [
        Source(
            id=f"F-{one.number}",
            kind="finding",
            label=f"F-{one.number} {one.title}",
            text=(
                f"Finding {one.number}: {one.title}. Severity {one.severity}, status {one.status}, "
                f"verification {one.verification}. Target: {one.target or 'not given'}. "
                f"{_cut(one.description)}"
            ),
            href=f"/pentests/{pentest.id}/findings/{one.id}",
            pentest_id=pentest.id,
            row_id=one.id,
            state=one.status,
            has_test=bool(one.test_ids),
        )
        for one in ranked
    ]


async def results_of(session: AsyncSession, pentest: Pentest, question: set[str]) -> list[Source]:
    rows = (
        await session.scalars(
            select(PentestResult)
            .where(PentestResult.pentest_id == pentest.id, PentestResult.deleted_at.is_(None))
            .options(defer(PentestResult.raw_output), defer(PentestResult.credentials))
            .order_by(PentestResult.ran_at.desc())
            .limit(60)
        )
    ).all()
    ranked = sorted(
        enumerate(rows),
        key=lambda pair: (-_rank(question, pair[1].title, pair[1].notes), pair[0]),
    )[:MAX_RESULTS]
    return [
        Source(
            id=f"R-{position + 1}",
            kind="result",
            label=one.title,
            text=(
                f"Result: {one.title}. Tool {one.tool_id or one.source}, status {one.status}, "
                f"{one.issue_count} issues, worst severity {one.top_severity or 'none'}. "
                f"{_cut(one.notes, 200)}"
            ),
            href=f"/pentests/{pentest.id}/results/{one.id}",
            pentest_id=pentest.id,
            row_id=one.id,
            state=one.status,
        )
        for position, one in ranked
    ]


async def missions_of(session: AsyncSession, pentest: Pentest) -> list[Source]:
    rows = (
        await session.scalars(
            select(Mission)
            .where(Mission.pentest_id == pentest.id)
            .order_by(Mission.created_at.desc())
            .limit(MAX_MISSIONS)
        )
    ).all()
    counted = await session.execute(
        select(MissionStep.mission_id, func.count())
        .where(
            MissionStep.mission_id.in_([one.id for one in rows]),
            MissionStep.status == "awaiting_approval",
        )
        .group_by(MissionStep.mission_id)
    )
    waiting = {mission_id: int(total) for mission_id, total in counted.all()}
    found: list[Source] = []
    for position, one in enumerate(rows, start=1):
        spent = spent_of(one.spent)
        found.append(
            Source(
                id=f"M-{position}",
                kind="mission",
                label=f"Mission {position}",
                text=(
                    f"Mission {position}: status {one.status}. Used {spent.steps} steps, "
                    f"{spent.tokens} tokens, ${spent.cost_usd:.2f}. "
                    f"{waiting.get(one.id, 0)} steps wait for approval. "
                    f"{_cut(one.stop_reason, 200)}"
                ),
                href=f"/pentests/{pentest.id}/agents",
                pentest_id=pentest.id,
                row_id=one.id,
                state=one.status,
            )
        )
    return found


async def gather(session: AsyncSession, pentest: Pentest | None, question: str) -> list[Source]:
    """The rows to answer from: those of the open pentest, or a short list of pentests when none
    is open."""
    asked = words(question)
    if pentest is None:
        rows = (
            await session.scalars(
                select(Pentest)
                .where(Pentest.deleted_at.is_(None), Pentest.archived_at.is_(None))
                .order_by(Pentest.updated_at.desc())
                .limit(MAX_PENTESTS)
            )
        ).all()
        return [pentest_source(one, number) for number, one in enumerate(rows, 1)]
    return [
        pentest_source(pentest),
        *await findings_of(session, pentest, asked),
        *await results_of(session, pentest, asked),
        *await missions_of(session, pentest),
    ]
