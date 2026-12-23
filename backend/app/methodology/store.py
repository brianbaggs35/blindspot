"""Keeping methodologies in the database: versioned snapshots and the playbooks an administrator
replaced."""

import uuid
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Methodology, MethodologyVersion, PlaybookOverride
from app.methodology.build import at_least, risk_of_steps
from app.methodology.spec import MethodologySpec, Playbook

Origin = Literal["bundled", "folder"]


@dataclass
class Stored:
    """A methodology as stored: its row, its newest snapshot and its snapshot's content."""

    row: Methodology
    version: MethodologyVersion
    spec: MethodologySpec = field(init=False)

    def __post_init__(self) -> None:
        self.spec = MethodologySpec.model_validate(self.version.spec)


async def latest_version(session: AsyncSession, methodology_id: str) -> MethodologyVersion | None:
    """The newest snapshot, which is the one in use."""
    return await session.scalar(
        select(MethodologyVersion)
        .where(MethodologyVersion.methodology_id == methodology_id)
        .order_by(MethodologyVersion.number.desc())
        .limit(1)
    )


async def stored(session: AsyncSession, methodology_id: str) -> Stored | None:
    row = await session.get(Methodology, methodology_id)
    if row is None:
        return None
    version = await latest_version(session, methodology_id)
    return Stored(row, version) if version else None


async def add_snapshot(
    session: AsyncSession,
    spec: MethodologySpec,
    *,
    origin: Origin,
    source: str,
    user_id: uuid.UUID | None,
) -> MethodologyVersion:
    """Store a snapshot as the newest. The methodology's name, source and licence follow it."""
    row = await session.get(Methodology, spec.id)
    if row is None:
        row = Methodology(id=spec.id, origin=origin, enabled=True)
        session.add(row)
    row.name, row.source_url, row.license = spec.name, spec.source_url, spec.license
    top = await session.scalar(
        select(func.max(MethodologyVersion.number)).where(
            MethodologyVersion.methodology_id == spec.id
        )
    )
    version = MethodologyVersion(
        methodology_id=spec.id,
        number=(top or 0) + 1,
        label=spec.version,
        content_hash=spec.content_hash(),
        spec=spec.model_dump(mode="json"),
        source=source,
        created_by=user_id,
    )
    session.add(version)
    await session.flush()
    return version


async def add_missing(
    session: AsyncSession, specs: list[MethodologySpec], origin: Origin
) -> list[str]:
    """Store the methodologies that are not stored yet. One that is stored is left alone, even if
    this copy differs: a change is only ever applied by an administrator, after the diff."""
    added: list[str] = []
    for spec in specs:
        if await session.get(Methodology, spec.id) is None:
            await add_snapshot(session, spec, origin=origin, source=origin, user_id=None)
            added.append(spec.id)
    return added


async def overrides(session: AsyncSession, methodology_id: str) -> dict[str, Playbook]:
    rows = await session.scalars(
        select(PlaybookOverride).where(PlaybookOverride.methodology_id == methodology_id)
    )
    return {row.test_id: Playbook.model_validate(row.playbook) for row in rows}


def with_overrides(spec: MethodologySpec, changed: dict[str, Playbook]) -> MethodologySpec:
    """A copy of the methodology with the replaced playbooks in place. A replaced playbook that
    lists more intrusive steps raises the test's risk; it never lowers it."""
    merged = spec.model_copy(deep=True)
    for test in merged.tests():
        playbook = changed.get(test.id)
        if playbook is not None:
            test.playbook, test.playbook_source = playbook, "custom"
            test.risk_class = at_least(test.risk_class, risk_of_steps(playbook))
    return merged
