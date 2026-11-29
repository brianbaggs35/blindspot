"""Saving, comparing and rolling back what is set for an agent, and refusing what would widen it."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.settings import default_budget
from app.db.models import AgentConfig, AiModel, AiProvider, Pentest, User
from app.errors import AppError
from app.methodology.routes import seed
from app.methodology.spec import MethodologySpec, Test
from app.methodology.store import overrides, stored, with_overrides
from app.pentests.service import find
from app.studio.config import ALL_KEY, LEVELS, Problem, StudioConfig
from app.studio.effective import CAPS, Resolved, keys_for, layers_of, resolve
from app.tools.registry import load_registry


@dataclass(frozen=True)
class Target:
    """What a setting is for: the agent (or all of them), what it would have without the setting
    and the level above."""

    level: str
    key: str
    test: Test | None
    category_id: str | None
    tools: list[str]  # what the level above allows, before any setting at this level
    pentest: Pentest | None = None


async def spec_of(session: AsyncSession, methodology_id: str) -> MethodologySpec:
    """The methodology as agents see it: the stored version with the playbook edits made on top."""
    await seed(session)
    found = await stored(session, methodology_id)
    if found is None:
        raise AppError(404, "not_found", "There is no such methodology")
    return with_overrides(found.spec, await overrides(session, methodology_id))


async def target_for(
    session: AsyncSession, level: str, key: str, methodology_id: str | None
) -> Target:
    """The target of a level and key, or a 404 or 422 saying what is wrong with it."""
    if level not in LEVELS:
        raise AppError(404, "no_such_level", "There is no such level")
    registry = [tool.manifest.id for tool in (await load_registry(session)).all()]
    if level == "all":
        if key != ALL_KEY:
            raise AppError(422, "bad_key", "The key for all agents is *")
        return Target(level, key, None, None, registry)
    if level == "pentest":
        try:
            found = await find(session, uuid.UUID(key))
        except ValueError:
            raise AppError(422, "bad_key", "The key of a pentest is its id") from None
        return Target(level, key, None, None, registry, found)
    if methodology_id is None:
        raise AppError(422, "methodology_needed", "Say which methodology the agent is in")
    spec = await spec_of(session, methodology_id)
    if level == "category":
        category = next((one for one in spec.categories if one.id == key), None)
        if category is None:
            raise AppError(404, "no_such_agent", "There is no such category agent")
        return Target(level, key, None, category.id, registry)
    located = spec.find(key)
    if located is None:
        raise AppError(404, "no_such_agent", "There is no such test agent")
    return Target(level, key, located[1], located[0].id, list(located[1].playbook.tools))


def _parent_keys(target: Target) -> dict[str, str]:
    """The levels above the target's, with their keys."""
    if target.level == "test":
        return keys_for(target.category_id or "", None, None)
    return {"all": ALL_KEY} if target.level in ("category", "pentest") else {}


async def parent_of(session: AsyncSession, target: Target) -> Resolved:
    """What an agent of this target would have from the levels above it: the most a setting at
    this level may leave it with."""
    layers = await layers_of(session, _parent_keys(target))
    return resolve(target.tools, await default_budget(session), layers)


async def _model_problem(session: AsyncSession, model_ref: uuid.UUID) -> Problem | None:
    found = await session.scalar(
        select(AiModel.id)
        .join(AiProvider, AiProvider.id == AiModel.provider_id)
        .where(AiModel.id == model_ref, AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
    )
    if found is None:
        return Problem("unknown_model", "model_ref", "That model is not switched on")
    return None


async def narrowing_problems(
    session: AsyncSession, target: Target, config: StudioConfig
) -> list[Problem]:
    """Why a setting cannot be saved at this target: it names something that does not exist, or it
    would give the agent more than the level above allows."""
    parent = await parent_of(session, target)
    problems: list[Problem] = []
    if config.tools is not None:
        known = {tool.manifest.id for tool in (await load_registry(session)).all()}
        problems += [
            Problem("unknown_tool", "tools", f"There is no tool called {name}")
            for name in config.tools
            if name not in known
        ]
        problems += [
            Problem(
                "would_widen",
                "tools",
                f"{name} is not a tool this agent may use, so it cannot be added",
            )
            for name in config.tools
            if name in known and name not in parent.tools
        ]
    for cap in CAPS:
        asked = getattr(config, cap)
        allowed = getattr(parent, cap)
        if asked is not None and asked > allowed:
            problems.append(
                Problem(
                    "would_widen", cap, f"The most this agent may have is {allowed}, not {asked}"
                )
            )
    if config.model_ref is not None and (bad := await _model_problem(session, config.model_ref)):
        problems.append(bad)
    return problems


async def versions_of(session: AsyncSession, level: str, key: str) -> list[AgentConfig]:
    """Every version stored for a target, newest first."""
    rows = await session.scalars(
        select(AgentConfig)
        .where(AgentConfig.level == level, AgentConfig.key == key)
        .order_by(AgentConfig.version.desc())
    )
    return list(rows)


async def add_version(
    session: AsyncSession,
    target: Target,
    config: StudioConfig,
    *,
    note: str,
    who: User,
    rolled_back_from: int | None = None,
) -> AgentConfig:
    """Store a setting as the next version of its target."""
    # Two administrators saving at once must not both take the same number.
    await session.execute(
        select(
            func.pg_advisory_xact_lock(func.hashtext(f"agent_config:{target.level}:{target.key}"))
        )
    )
    newest = await session.scalar(
        select(func.max(AgentConfig.version)).where(
            AgentConfig.level == target.level, AgentConfig.key == target.key
        )
    )
    row = AgentConfig(
        level=target.level,
        key=target.key,
        version=(newest or 0) + 1,
        config=config.stored(),
        note=note,
        created_by=who.id,
        created_by_name=who.username,
        rolled_back_from=rolled_back_from,
    )
    session.add(row)
    await session.flush()
    return row


def settings_of(row: AgentConfig | None) -> dict[str, Any]:
    return dict(row.config) if row is not None else {}
