"""Agent Studio: read what each agent is programmed with, see where every value comes from, narrow
it, compare and roll back versions, and see the first request an agent would send.

Anyone signed in can read. Saving, rolling back and previewing a change need an administrator.
A setting that would widen what an agent may do is refused with a 403 and written to the audit
log, as is anything else that does not fit; a change that is saved is in the log with its diff.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import audit
from app.auth.deps import Admin, Principal, SignedIn
from app.db.models import AgentConfig, Methodology, Pentest, User
from app.db.session import SessionDep
from app.errors import AppError, problem
from app.methodology.spec import Category, Test
from app.pentests.checklist import effective_snapshot
from app.pentests.service import find
from app.studio import inspect as view
from app.studio.config import MAX_NOTE, Change, Problem, StudioConfig, diff_of, parse
from app.studio.effective import keys_for
from app.studio.service import (
    Target,
    add_version,
    narrowing_problems,
    parent_of,
    settings_of,
    spec_of,
    target_for,
    versions_of,
)
from app.tools.registry import load_registry

router = APIRouter(prefix="/api/agents/studio", tags=["agent-studio"])

Level = Annotated[str, StringConstraints(pattern=r"^[a-z]{3,8}$")]
Key = Annotated[str, StringConstraints(pattern=r"^(\*|[A-Za-z0-9][A-Za-z0-9-]{0,78})$")]
MethodologyId = Annotated[str, Query(pattern=r"^[a-z][a-z0-9-]{1,31}$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_NOTE)]
LEVEL_WORDS = {
    "all": "All test agents",
    "category": "The category",
    "test": "The test",
    "pentest": "The pentest",
}


class ChangeOut(BaseModel):
    field: str
    before: Any
    after: Any


class ProblemOut(BaseModel):
    code: str
    field: str
    message: str


class VersionOut(BaseModel):
    version: int
    note: str
    created_at: datetime | None
    created_by: str | None
    rolled_back_from: int | None
    active: bool
    config: dict[str, Any]


class ConfigOut(BaseModel):
    level: str
    key: str
    label: str
    active: int | None
    config: dict[str, Any]
    parent_tools: list[str] | None
    versions: list[VersionOut]


class SaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any]
    note: Note = ""


class PreviewOut(BaseModel):
    allowed: bool
    problems: list[ProblemOut]
    changes: list[ChangeOut]


class RollbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Annotated[int, Field(ge=1, le=100_000)]
    note: Note = ""


class DryRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pentest_id: uuid.UUID
    test_id: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)+$")]


def _changes(items: list[Change]) -> list[ChangeOut]:
    return [ChangeOut(field=one.field, before=one.before, after=one.after) for one in items]


def _problems(items: list[Problem]) -> list[ProblemOut]:
    return [ProblemOut(**one.record()) for one in items]


def _label(target: Target) -> str:
    name = target.test.name if target.test else target.category_id or ""
    if target.level == "pentest" and target.pentest is not None:
        name = target.pentest.name
    return f"{LEVEL_WORDS[target.level]}{f': {name}' if name else ''}"


async def _config_out(session: AsyncSession, target: Target) -> ConfigOut:
    rows = await versions_of(session, target.level, target.key)
    parent = await parent_of(session, target)
    newest = rows[0].version if rows else None
    return ConfigOut(
        level=target.level,
        key=target.key,
        label=_label(target),
        active=newest,
        config=settings_of(rows[0] if rows else None),
        parent_tools=parent.tools,
        versions=[
            VersionOut(
                version=row.version,
                note=row.note,
                created_at=row.created_at,
                created_by=row.created_by_name,
                rolled_back_from=row.rolled_back_from,
                active=row.version == newest,
                config=dict(row.config),
            )
            for row in rows
        ],
    )


def _refused(
    request: Request,
    session: AsyncSession,
    who: Principal,
    target: Target,
    problems: list[Problem],
    *,
    action: str,
) -> JSONResponse:
    """Refuse a change and write the refusal to the audit log (the request commits, so the entry
    is kept)."""
    audit.record(
        session,
        request,
        "agent.config.refused",
        actor=who.user,
        outcome="failure",
        target=("agent_config", f"{target.level}:{target.key}"),
        detail={"attempt": action, "problems": [one.record() for one in problems]},
    )
    widens = any(one.widens for one in problems)
    return problem(
        request,
        403 if widens else 422,
        "would_widen" if widens else problems[0].code,
        "That would give the agent more than it may have"
        if widens
        else "That setting cannot be saved",
        detail=" ".join(one.message for one in problems[:3]),
        extra={"problems": [one.record() for one in problems]},
    )


async def _checked(
    session: AsyncSession, target: Target, raw: object
) -> tuple[StudioConfig | None, list[Problem]]:
    config, problems = parse(raw)
    if config is not None:
        problems = await narrowing_problems(session, target, config)
    return config, problems


async def _located(
    session: AsyncSession, methodology: str | None, pentest_id: uuid.UUID | None, ref: str
) -> tuple[Category, Test]:
    """The category and the test of an agent, in the methodology a pentest is pinned to or the one
    asked for."""
    if pentest_id is not None:
        spec = await effective_snapshot(session, await find(session, pentest_id))
    else:
        chosen = methodology or await session.scalar(
            select(Methodology.id).where(Methodology.enabled.is_(True)).order_by(Methodology.name)
        )
        if chosen is None:
            raise AppError(404, "not_found", "There is no methodology")
        spec = await spec_of(session, chosen)
    found = spec.find(ref)
    if found is None:
        raise AppError(404, "no_such_agent", "There is no such test agent")
    return found


@router.get("/agent")
async def read_agent(  # what picks the agent, in the query
    _who: SignedIn,
    session: SessionDep,
    kind: Annotated[str, Query(pattern=r"^(commander|category|test)$")],
    ref: Annotated[str, Query(max_length=80)] = "commander",
    methodology: MethodologyId | None = None,
    pentest: uuid.UUID | None = None,
) -> view.AgentOut:
    """Everything one agent is programmed with."""
    if kind == "commander":
        return _plain("commander", "commander", "Mission Commander", view.COMMANDER_ABOUT)
    if kind == "category":
        spec = (
            await effective_snapshot(session, await find(session, pentest))
            if pentest
            else await spec_of(session, methodology or "wstg")
        )
        category = next((one for one in spec.categories if one.id == ref), None)
        if category is None:
            raise AppError(404, "no_such_agent", "There is no such category agent")
        return _plain("category", category.id, category.name, view.CATEGORY_ABOUT)
    category, test = await _located(session, methodology, pentest, ref)
    registry = await load_registry(session)
    resolved, rows = await view.resolved_for(session, category, test, pentest)
    keys = keys_for(category.id, test.id, pentest)
    return view.AgentOut(
        kind="test",
        id=test.id,
        name=test.name,
        about=view.TEST_ABOUT,
        model_driven=True,
        category=category.id,
        risk_class=test.risk_class.value,
        playbook=view.playbook_of(test),
        prompts=await view.prompts_of(session),
        tools=view.tools_of(registry, test, resolved),
        model=await view.model_for(session, resolved),
        effective=view.fields_of(resolved),
        prompt_parts=[
            view.PartOut(source=level, text=text) for level, text in resolved.prompt_parts
        ],
        layers=[
            view.LayerOut(
                level=level,
                key=key,
                label=LEVEL_WORDS[level],
                version=rows[level].version if rows[level] else None,
                config=settings_of(rows[level]),
            )
            for level, key in keys.items()
        ],
        memory=view.MEMORY,
        output_schema=view.output_schema(),
    )


def _plain(kind: str, ident: str, name: str, about: str) -> view.AgentOut:
    """An agent that is ordinary code: there is no prompt or model to show, only what it does."""
    return view.AgentOut(
        kind=kind,
        id=ident,
        name=name,
        about=about,
        model_driven=False,
        category=None,
        risk_class=None,
        playbook=None,
        prompts=[],
        tools=[],
        model=None,
        effective=[],
        prompt_parts=[],
        layers=[],
        memory={"reads": [], "writes": []},
        output_schema=None,
    )


@router.get("/config/{level}/{key}")
async def read_config(
    level: Level,
    key: Key,
    *,
    _who: SignedIn,
    session: SessionDep,
    methodology: MethodologyId | None = None,
) -> ConfigOut:
    """What is set at one level for one agent (or all of them), and every version of it."""
    return await _config_out(session, await target_for(session, level, key, methodology))


@router.post("/config/{level}/{key}/preview", response_model=None)
async def preview_config(  # the target, the body and who asks
    level: Level,
    key: Key,
    *,
    body: SaveIn,
    _who: Admin,
    session: SessionDep,
    methodology: MethodologyId | None = None,
) -> PreviewOut:
    """What saving this would change, and whether it would be refused, without saving anything."""
    target = await target_for(session, level, key, methodology)
    config, problems = await _checked(session, target, body.config)
    current = settings_of((await versions_of(session, level, key) or [None])[0])
    after = config.stored() if config is not None else current
    return PreviewOut(
        allowed=config is not None and not problems,
        problems=_problems(problems),
        changes=_changes(diff_of(current, after)),
    )


@router.put("/config/{level}/{key}", response_model=None)
async def save_config(  # the target, the body and who asks
    level: Level,
    key: Key,
    *,
    body: SaveIn,
    request: Request,
    who: Admin,
    session: SessionDep,
    methodology: MethodologyId | None = None,
) -> ConfigOut | JSONResponse:
    """Save what is set at a level as its next version, when it only narrows."""
    target = await target_for(session, level, key, methodology)
    config, problems = await _checked(session, target, body.config)
    if config is None or problems:
        return _refused(request, session, who, target, problems, action="save")
    before = settings_of((await versions_of(session, level, key) or [None])[0])
    row = await add_version(session, target, config, note=body.note, who=who.user)
    _saved(session, request, who.user, target, row, changes=diff_of(before, config.stored()))
    return await _config_out(session, target)


def _saved(
    session: AsyncSession,
    request: Request,
    user: User,
    target: Target,
    row: AgentConfig,
    *,
    changes: list[Change],
    rolled_back_from: int | None = None,
) -> None:
    audit.record(
        session,
        request,
        "agent.config.rollback" if rolled_back_from else "agent.config.save",
        actor=user,
        target=("agent_config", f"{target.level}:{target.key}"),
        detail={
            "version": row.version,
            "rolled_back_from": rolled_back_from,
            "changes": [one.record() for one in changes],
        },
    )


@router.post("/config/{level}/{key}/rollback", response_model=None)
async def rollback_config(  # the target, the body and who asks
    level: Level,
    key: Key,
    *,
    body: RollbackIn,
    request: Request,
    who: Admin,
    session: SessionDep,
    methodology: MethodologyId | None = None,
) -> ConfigOut | JSONResponse:
    """Make an older version the newest again, by adding a copy of it. It is checked as a new
    setting: one that would now widen what a narrowed level above allows is refused."""
    target = await target_for(session, level, key, methodology)
    rows = await versions_of(session, level, key)
    old = next((one for one in rows if one.version == body.version), None)
    if old is None:
        raise AppError(404, "no_such_version", "There is no such version")
    config, problems = await _checked(session, target, old.config)
    if config is None or problems:
        return _refused(request, session, who, target, problems, action="rollback")
    row = await add_version(
        session,
        target,
        config,
        note=body.note or f"Rolled back to version {old.version}",
        who=who.user,
        rolled_back_from=old.version,
    )
    _saved(
        session,
        request,
        who.user,
        target,
        row,
        changes=diff_of(rows[0].config, config.stored()),
        rolled_back_from=old.version,
    )
    return await _config_out(session, target)


@router.get("/config/{level}/{key}/compare")
async def compare_versions(  # the target and the two versions
    level: Level,
    key: Key,
    *,
    _who: SignedIn,
    session: SessionDep,
    older: Annotated[int, Query(ge=0, le=100_000)],
    newer: Annotated[int, Query(ge=0, le=100_000)],
    methodology: MethodologyId | None = None,
) -> list[ChangeOut]:
    """What differs between two versions (0 is nothing set)."""
    await target_for(session, level, key, methodology)
    rows = {one.version: one.config for one in await versions_of(session, level, key)}
    if any(number and number not in rows for number in (older, newer)):
        raise AppError(404, "no_such_version", "There is no such version")
    return _changes(diff_of(dict(rows.get(older, {})), dict(rows.get(newer, {}))))


@router.post("/dry-run")
async def dry_run(body: DryRunIn, _who: SignedIn, session: SessionDep) -> view.DryRunOut:
    """The first request a test agent would send on this pentest, built without calling a model."""
    pentest: Pentest = await find(session, body.pentest_id)
    found = (await effective_snapshot(session, pentest)).find(body.test_id)
    if found is None:
        raise AppError(404, "no_such_agent", "This pentest's methodology has no such test")
    category, test = found
    return await view.first_request(session, pentest, test, category, await load_registry(session))
