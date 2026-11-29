"""What an agent really gets: the built-in values, narrowed by each level in turn.

The order is: the methodology (its playbook names the tools), the caps new missions start with,
then what was set for all agents, for the agent's category, for the test and for the pentest. A
level can only narrow: a tool list is cut down to what the level above allows, a cap is the lower
of the two, asking a person stays on once it is on, and instructions are added one after another.
The same function runs when a setting is saved (to refuse one that would widen) and when a test
starts (so a stored value that is now wider than its parent, because the parent was narrowed later,
is cut down and not trusted).
"""

import uuid
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.budget import Budget
from app.db.models import AgentConfig
from app.studio.config import ALL_KEY, LEVELS, StudioConfig, parse

BUILT_IN: Final = "built-in"
METHODOLOGY: Final = "methodology"
DEFAULTS: Final = "defaults"
CAPS: Final = ("steps_per_test", "tokens_per_test", "seconds_per_test")

Layers = dict[str, StudioConfig]


@dataclass(frozen=True)
class Resolved:
    """The settings of a test agent after every level has been applied, and where each came from
    (`sources` names the level, or `built-in`, `methodology` or `defaults`)."""

    tools: list[str]
    steps_per_test: int
    tokens_per_test: int
    seconds_per_test: int
    require_approval: bool
    model_ref: uuid.UUID | None
    temperature: float | None
    prompt_parts: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    sources: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def prompt_addition(self) -> str:
        return "\n\n".join(text for _, text in self.prompt_parts)

    def budget(self, base: Budget) -> Budget:
        """The caps of a mission with this test's own caps in place."""
        return base.model_copy(
            update={
                "steps_per_test": self.steps_per_test,
                "tokens_per_test": self.tokens_per_test,
                "seconds_per_test": self.seconds_per_test,
            }
        )


def resolve(tools: list[str], budget: Budget, layers: Layers) -> Resolved:
    """The base values with each level in `LEVELS` order applied on top."""
    state = Resolved(
        tools=list(tools),
        steps_per_test=budget.steps_per_test,
        tokens_per_test=budget.tokens_per_test,
        seconds_per_test=budget.seconds_per_test,
        require_approval=False,
        model_ref=None,
        temperature=None,
        sources={
            "tools": METHODOLOGY,
            "steps_per_test": DEFAULTS,
            "tokens_per_test": DEFAULTS,
            "seconds_per_test": DEFAULTS,
            "require_approval": BUILT_IN,
            "model_ref": BUILT_IN,
            "temperature": BUILT_IN,
            "prompt_addition": BUILT_IN,
        },
    )
    for level in LEVELS:
        if (found := layers.get(level)) is not None:
            state = _apply(state, level, found)
    return state


def _apply(state: Resolved, level: str, found: StudioConfig) -> Resolved:
    values = {
        "tools": state.tools,
        "steps_per_test": state.steps_per_test,
        "tokens_per_test": state.tokens_per_test,
        "seconds_per_test": state.seconds_per_test,
        "require_approval": state.require_approval,
        "model_ref": state.model_ref,
        "temperature": state.temperature,
    }
    sources = dict(state.sources)
    if found.tools is not None:
        values["tools"] = [name for name in state.tools if name in found.tools]
        sources["tools"] = level
    for cap in CAPS:
        asked = getattr(found, cap)
        if asked is not None and asked < values[cap]:
            values[cap] = asked
            sources[cap] = level
    if found.require_approval and not state.require_approval:
        values["require_approval"] = True
        sources["require_approval"] = level
    for name in ("model_ref", "temperature"):
        if getattr(found, name) is not None:
            values[name] = getattr(found, name)
            sources[name] = level
    parts = list(state.prompt_parts)
    if found.prompt_addition:
        parts.append((level, found.prompt_addition))
        sources["prompt_addition"] = level
    return Resolved(prompt_parts=parts, sources=sources, **values)  # pyright: ignore[reportArgumentType]


def keys_for(category_id: str, test_id: str | None, pentest_id: uuid.UUID | None) -> dict[str, str]:
    """The key each level looks up for one agent."""
    keys = {"all": ALL_KEY, "category": category_id}
    if test_id is not None:
        keys["test"] = test_id
    if pentest_id is not None:
        keys["pentest"] = str(pentest_id)
    return keys


async def active_rows(session: AsyncSession, keys: dict[str, str]) -> dict[str, AgentConfig]:
    """The newest version stored for each level and key asked for."""
    rows = await session.scalars(
        select(AgentConfig)
        .where(AgentConfig.level.in_(set(keys)), AgentConfig.key.in_(set(keys.values())))
        .order_by(AgentConfig.version.desc())
    )
    found: dict[str, AgentConfig] = {}
    for row in rows:
        if keys.get(row.level) == row.key and row.level not in found:
            found[row.level] = row
    return found


async def layers_of(session: AsyncSession, keys: dict[str, str]) -> Layers:
    """The settings in force at each level. A stored document that no longer fits the schema is
    skipped (it cannot widen anything), not allowed to stop a mission."""
    layers: Layers = {}
    for level, row in (await active_rows(session, keys)).items():
        parsed, problems = parse(row.config)
        if parsed is not None and not problems:
            layers[level] = parsed
    return layers
