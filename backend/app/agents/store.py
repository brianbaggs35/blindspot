"""What the engine reads and writes in the database, a small piece at a time."""

import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.budget import Spent
from app.agents.ports import MAX_READ, READ_TOOL, FactIn, HistoryItem
from app.db.models import (
    Mission,
    MissionEvent,
    MissionFact,
    MissionStep,
    MissionTask,
    PentestResult,
)
from app.results.service import summary_of

ACCOUNT_LIMIT = 700
READ_LIMIT = MAX_READ  # a read-back step keeps the whole slice it was given
HISTORY_LIMIT = 16  # steps shown in full at most; older ones are folded into one line
HISTORY_TOKENS = 3000  # about how much of the history is shown before the older steps are folded
DIGEST_LIMIT = 600
_ENGLISH = text("'english'")


def emit(
    session: AsyncSession,
    mission_id: uuid.UUID,
    kind: str,
    task_id: uuid.UUID | None = None,
    **data: Any,
) -> None:
    """Add an event to the mission's log. It is saved with the rest of the unit of work."""
    session.add(MissionEvent(mission_id=mission_id, task_id=task_id, type=kind, data=data))


def spent_of(stored: Any) -> Spent:
    return Spent.model_validate(stored or {})


def charge(
    row: Mission | MissionTask,
    *,
    steps: int = 0,
    tokens: int = 0,
    cost: float = 0.0,
    seconds: float = 0.0,
) -> None:
    """Add to what a mission or a task has used (a new value is assigned, so the change is seen)."""
    updated = spent_of(row.spent).add(steps=steps, tokens=tokens, cost_usd=cost, seconds=seconds)
    row.spent = updated.model_dump()


def add_facts(
    session: AsyncSession,
    mission_id: uuid.UUID,
    task_id: uuid.UUID | None,
    facts: list[FactIn],
    *,
    source: uuid.UUID | None = None,
) -> None:
    for one in facts:
        session.add(
            MissionFact(
                mission_id=mission_id,
                task_id=task_id,
                subject=one.subject,
                fact=one.fact,
                confidence=one.confidence,
                kind=one.kind,
                source_result_id=source,
            )
        )


async def facts_for(session: AsyncSession, mission_id: uuid.UUID, query: str) -> list[str]:
    """What the agents learned that is about `query` (PostgreSQL full-text search), best first; the
    latest facts when nothing matches. Each says what kind of thing it is, how sure it is and which
    test learned it."""
    document = func.to_tsvector(_ENGLISH, MissionFact.subject + " " + MissionFact.fact)
    wanted = func.websearch_to_tsquery(_ENGLISH, query)
    base = (
        select(MissionFact, MissionTask.ref)
        .outerjoin(MissionTask, MissionTask.id == MissionFact.task_id)
        .where(MissionFact.mission_id == mission_id)
        .limit(10)
    )
    found = (
        await session.execute(
            base.where(document.op("@@")(wanted)).order_by(
                func.ts_rank(document, wanted).desc(), MissionFact.created_at.desc()
            )
        )
    ).all()
    if not found:
        found = (await session.execute(base.order_by(MissionFact.created_at.desc()))).all()
    return [_told(one, test) for one, test in found]


def _told(fact: MissionFact, test: str | None) -> str:
    source = f", learned in test {test}" if test else ""
    return f"[{fact.kind}] {fact.subject}: {fact.fact} ({fact.confidence} confidence{source})"


async def account_of(session: AsyncSession, step: MissionStep) -> str:
    """What the agent is told about how a step ended: short, and never what the target said in its
    own words beyond the counts and titles in the result."""
    if step.status == "done" and step.result_id is not None:
        row = await session.get(PentestResult, step.result_id)
        if row is None:  # the result was deleted since
            return "Done; the result was deleted."
        lines = summary_of(row).summary
        return " ".join(lines)[:ACCOUNT_LIMIT] or "Done; the tool reported nothing."
    limit = READ_LIMIT if step.tool == READ_TOOL else ACCOUNT_LIMIT
    return (step.note or step.status)[:limit]


def _weight(item: HistoryItem) -> int:
    """About how many tokens a step takes in the prompt (four characters to a token)."""
    return len(item.account) // 4 + 20


async def history_of(
    session: AsyncSession, task_id: uuid.UUID, tokens: int = HISTORY_TOKENS
) -> list[HistoryItem]:
    """The steps of a test as the agent sees them. The newest are shown in full while they fit in
    `tokens` (and at most `HISTORY_LIMIT` of them); the older ones become one line that names each
    step, so the agent can ask to read one back."""
    steps = (
        await session.scalars(
            select(MissionStep).where(MissionStep.task_id == task_id).order_by(MissionStep.seq)
        )
    ).all()
    items = [
        HistoryItem(one.seq, one.tool, one.status, await account_of(session, one)) for one in steps
    ]
    shown = 0
    used = 0
    for item in reversed(items):
        if shown >= HISTORY_LIMIT or (shown > 0 and used + _weight(item) > tokens):
            break
        shown += 1
        used += _weight(item)
    if shown == len(items):
        return items
    older, recent = items[: len(items) - shown], items[len(items) - shown :]
    names = ", ".join(f"{one.seq} {one.tool} {one.status}" for one in older)
    account = f"{len(older)} earlier steps (number, tool, how it ended): {names}"
    digest = HistoryItem(0, "-", "folded", account[:DIGEST_LIMIT])
    return [digest, *recent]


async def required[T](session: AsyncSession, model: type[T], key: uuid.UUID) -> T:
    """The row, or an error when it is gone (the engine only asks for rows it has just seen)."""
    row = await session.get(model, key)
    if row is None:
        raise LookupError(f"{model.__name__} {key} is gone")
    return row
