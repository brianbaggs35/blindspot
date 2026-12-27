"""The read view of an agent: everything it is programmed with, where each value comes from, and
the first request it would send, built without calling a provider."""

import uuid
from typing import Any

from pydantic import BaseModel, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.context import make_context
from app.agents.llm import render
from app.agents.ports import Decision
from app.agents.prompts import LABELS, TEST_AGENT, VERIFIER
from app.agents.settings import active_versions, body_of, current_techniques, default_budget
from app.ai.roles import AgentRole
from app.db.models import AiModel, AiProvider, AiRoleDefault, Pentest
from app.methodology.spec import Category, Test
from app.studio.effective import Resolved, active_rows, keys_for, layers_of, resolve
from app.tools.planned import PLANNED
from app.tools.policy import DEFAULT_MODES, ApprovalMode
from app.tools.registry import Registry

COMMANDER_ABOUT = (
    "Plans the mission, hands out the work and ends it. It is ordinary code, not a model: it "
    "follows the plan, keeps every cap and the kill switch, and decides nothing a model could "
    "talk it out of."
)
CATEGORY_ABOUT = (
    "Runs the tests of one category side by side, up to the mission's limit, then writes the "
    "category's summary from what they found. It is ordinary code, not a model."
)
TEST_ABOUT = (
    "A model asked, one turn at a time, for one tool run or for the end of its test. It has no "
    "tools of its own: every request is checked by the scope guard, the permission policy, the "
    "caps and the kill switch before anything runs."
)
FIELD_LABELS = {
    "tools": "Tools it may ask for",
    "steps_per_test": "Steps for the test",
    "tokens_per_test": "Tokens for the test",
    "seconds_per_test": "Seconds for the test",
    "require_approval": "A person says yes to every step",
    "model_ref": "Model",
    "temperature": "Temperature",
    "prompt_addition": "Added instructions",
}
APPROVAL_WORDS = {
    ApprovalMode.AUTO: "Runs on its own",
    ApprovalMode.ASK: "Asks a person first",
    ApprovalMode.DENY: "Never runs",
}
MEMORY = {
    "reads": [
        "The brief for its test (from the methodology)",
        "What other agents of the mission learned (facts, by kind)",
        "A short account of each of its own steps so far",
        "A slice of an earlier result, when the read-back technique is on",
    ],
    "writes": [
        "Facts about the target, with a kind and a confidence",
        "Findings, each citing the steps that show it",
        "The result of every tool it ran, in the pentest's results",
    ],
}


class FieldOut(BaseModel):
    name: str
    label: str
    value: Any
    source: str


class PartOut(BaseModel):
    source: str
    text: str


class ToolOut(BaseModel):
    id: str
    name: str
    risk: str
    approval: str
    explain: str
    takes_targets: bool
    reads_source: bool
    allowed: bool
    installed: bool


class PromptOut(BaseModel):
    agent: str
    label: str
    version: int
    text: str


class ModelOut(BaseModel):
    provider: str | None
    model: str | None
    source: str


class PlaybookOut(BaseModel):
    summary: str
    instructions: str
    source: str
    manual_review: bool
    objectives: list[str]
    safe_steps: list[str]
    active_steps: list[str]
    intrusive_steps: list[str]
    evidence: list[str]
    success: str
    failure: str
    not_applicable: list[str]


class LayerOut(BaseModel):
    level: str
    key: str
    label: str
    version: int | None
    config: dict[str, Any]


class AgentOut(BaseModel):
    kind: str
    id: str
    name: str
    about: str
    model_driven: bool
    category: str | None
    risk_class: str | None
    playbook: PlaybookOut | None
    prompts: list[PromptOut]
    tools: list[ToolOut]
    model: ModelOut | None
    effective: list[FieldOut]
    prompt_parts: list[PartOut]
    layers: list[LayerOut]
    memory: dict[str, list[str]]
    output_schema: dict[str, Any] | None


class DryRunOut(BaseModel):
    system_prompt: str
    system_prompt_version: int
    first_request: str
    model: ModelOut
    temperature: float | None
    tools: list[str]
    steps_left: int
    note: str


async def model_for(session: AsyncSession, resolved: Resolved) -> ModelOut:
    """The model a test agent would use: the one Agent Studio chose, else the role's."""
    wanted = resolved.model_ref
    statement = (
        select(AiProvider.name, AiModel.model_id)
        .join(AiModel, AiModel.provider_id == AiProvider.id)
        .where(AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
    )
    if wanted is not None:
        row = (await session.execute(statement.where(AiModel.id == wanted))).first()
        if row is not None:
            return ModelOut(provider=row[0], model=row[1], source=resolved.sources["model_ref"])
    row = (
        await session.execute(
            statement.join(AiRoleDefault, AiRoleDefault.model_ref == AiModel.id).where(
                AiRoleDefault.role == AgentRole.TEST_AGENT.value
            )
        )
    ).first()
    if row is None:
        return ModelOut(provider=None, model=None, source="none")
    return ModelOut(provider=row[0], model=row[1], source="role")


async def prompts_of(session: AsyncSession) -> list[PromptOut]:
    live = await active_versions(session)
    return [
        PromptOut(
            agent=agent,
            label=LABELS[agent],
            version=live[agent],
            text=await body_of(session, agent, live[agent]),
        )
        for agent in (TEST_AGENT, VERIFIER)
    ]


def tools_of(registry: Registry, test: Test, resolved: Resolved) -> list[ToolOut]:
    """Every tool the playbook names, with whether the settings still allow it."""
    out: list[ToolOut] = []
    for name in test.playbook.tools:
        tool = registry.get(name)
        if tool is None:
            planned = PLANNED.get(name)
            out.append(
                ToolOut(
                    id=name,
                    name=planned.name if planned else name,
                    risk="unknown",
                    approval="Not installed",
                    explain=f"{planned.explain} {planned.reason}"
                    if planned
                    else "This tool is not in the registry, so the agent cannot use it.",
                    takes_targets=False,
                    reads_source=False,
                    allowed=False,
                    installed=False,
                )
            )
            continue
        manifest = tool.manifest
        mode = ApprovalMode.ASK if resolved.require_approval else DEFAULT_MODES[manifest.risk]
        out.append(
            ToolOut(
                id=manifest.id,
                name=manifest.name,
                risk=manifest.risk.value,
                approval=APPROVAL_WORDS[mode],
                explain=manifest.explain,
                takes_targets=bool(manifest.target_params()),
                reads_source=manifest.reads_source(),
                allowed=name in resolved.tools,
                installed=True,
            )
        )
    return out


def explained(registry: Registry, names: list[str]) -> dict[str, str]:
    """What each tool that is installed says it does, by its id."""
    found: dict[str, str] = {}
    for name in names:
        tool = registry.get(name)
        if tool is not None:
            found[tool.manifest.id] = tool.manifest.explain
    return found


def fields_of(resolved: Resolved) -> list[FieldOut]:
    values: dict[str, Any] = {
        "tools": resolved.tools,
        "steps_per_test": resolved.steps_per_test,
        "tokens_per_test": resolved.tokens_per_test,
        "seconds_per_test": resolved.seconds_per_test,
        "require_approval": resolved.require_approval,
        "model_ref": str(resolved.model_ref) if resolved.model_ref else None,
        "temperature": resolved.temperature,
        "prompt_addition": resolved.prompt_addition,
    }
    return [
        FieldOut(name=name, label=FIELD_LABELS[name], value=value, source=resolved.sources[name])
        for name, value in values.items()
    ]


def playbook_of(test: Test) -> PlaybookOut:
    book = test.playbook
    return PlaybookOut(
        summary=book.summary,
        instructions=book.instructions,
        source=test.playbook_source,
        manual_review=book.manual_review,
        objectives=list(test.objectives),
        safe_steps=list(book.safe_steps),
        active_steps=list(book.active_steps),
        intrusive_steps=list(book.intrusive_steps),
        evidence=list(book.evidence),
        success=book.success,
        failure=book.failure,
        not_applicable=list(book.not_applicable),
    )


async def resolved_for(
    session: AsyncSession, category: Category, test: Test, pentest_id: uuid.UUID | None
) -> tuple[Resolved, dict[str, Any]]:
    """What a test agent has, with every level applied, and the settings stored at each level."""
    keys = keys_for(category.id, test.id, pentest_id)
    rows = await active_rows(session, keys)
    layers = await layers_of(session, keys)
    resolved = resolve(list(test.playbook.tools), await default_budget(session), layers)
    return resolved, {level: rows.get(level) for level in keys}


def output_schema() -> dict[str, Any]:
    """The only shapes a test agent's answer may take."""
    return TypeAdapter(Decision).json_schema()


async def first_request(
    session: AsyncSession, pentest: Pentest, test: Test, category: Category, registry: Registry
) -> DryRunOut:
    """What the test agent would be sent first on a fresh mission of this pentest. Nothing is sent,
    and no provider is asked."""
    resolved, _ = await resolved_for(session, category, test, pentest.id)
    budget = resolved.budget(await default_budget(session))
    techniques = await current_techniques(session)
    context = make_context(
        mission_id="dry-run",
        pentest=pentest,
        test=test,
        max_risk=pentest.rules["max_risk"],
        tools=explained(registry, resolved.tools),
        history=[],
        facts=[],
        steps_left=budget.steps_per_test,
        readback=techniques.readback,
        resolved=resolved,
    )
    prompt = (await prompts_of(session))[0]
    return DryRunOut(
        system_prompt=prompt.text,
        system_prompt_version=prompt.version,
        first_request=render(context),
        model=await model_for(session, resolved),
        temperature=resolved.temperature,
        tools=list(context.tools),
        steps_left=budget.steps_per_test,
        note=(
            "This is the first request of a fresh mission. On one that is under way, the facts "
            "other agents learned and the steps already taken would be listed too."
        ),
    )
