"""Tools: list them, read a manifest, and (for administrators) see the exact command a set of
values would make and define, change and remove custom tools.

Anyone signed in can read. Everything else needs an administrator, goes through the same checks
as a bundled manifest, and a change is in the audit trail. Nothing here runs a tool.
"""

import contextlib
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import audit
from app.auth.deps import Admin, SignedIn
from app.config import get_settings
from app.db.models import CustomTool, ToolSetting
from app.db.session import SessionDep
from app.errors import AppError
from app.methodology.spec import ToolId
from app.tools.argv import build_call
from app.tools.docker.engine import DockerEngine, DockerError
from app.tools.docker.lock import LockError
from app.tools.docker.named import PROXY_HINT, ImageNameError, NamedImage, find_image, parse_name
from app.tools.docker.runner import engine_for
from app.tools.manifest import Manifest, Tier
from app.tools.params import ToolInputError
from app.tools.parsers import PARSERS
from app.tools.planned import PLANNED
from app.tools.registry import Tool, fingerprint, load_registry
from app.tools.runner.model import RunnerError

router = APIRouter(prefix="/api", tags=["tools"])

MAX_CUSTOM_TOOLS = 100


class ToolSummary(BaseModel):
    id: str
    name: str
    tier: str
    origin: str
    execution: str
    risk: str
    capabilities: list[str]
    explain: str


class ToolDetail(ToolSummary):
    fingerprint: str
    targets: list[str]
    manifest: Manifest


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any] = Field(default_factory=dict)


class Preview(BaseModel):
    argv: list[str]
    targets: list[str]


class PlannedOut(BaseModel):
    id: str
    name: str
    explain: str
    reason: str


class ImageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=300)


class ImageFound(BaseModel):
    """The pinned reference to save on a custom tool, and whether Docker has the image yet."""

    image: str
    present: bool
    size_mb: int | None


async def get_engine() -> AsyncIterator[DockerEngine | None]:
    """A connection to Docker for this request, or None when none is set up. Tests replace this."""
    settings = get_settings()
    engine = None
    if settings.docker_host:
        # The Tools page says what is wrong with a bad address or lock file.
        with contextlib.suppress(LockError, RunnerError):
            engine = engine_for(settings.docker_host, str(settings.docker_lock_file))
    try:
        yield engine
    finally:
        if engine is not None:
            await engine.aclose()


EngineDep = Annotated[DockerEngine | None, Depends(get_engine)]


def _summary(tool: Tool) -> ToolSummary:
    manifest = tool.manifest
    return ToolSummary(
        id=manifest.id,
        name=manifest.name,
        tier=manifest.tier.value,
        origin=tool.origin,
        execution=manifest.execution,
        risk=manifest.risk.value,
        capabilities=[capability.value for capability in manifest.capabilities],
        explain=manifest.explain,
    )


def _detail(tool: Tool) -> ToolDetail:
    return ToolDetail(
        **_summary(tool).model_dump(),
        fingerprint=tool.fingerprint,
        targets=tool.manifest.target_params(),
        manifest=tool.manifest,
    )


def _explain(error: ValidationError) -> str:
    """The first few mistakes in a manifest, in words."""
    found = [
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()
    ]
    return "; ".join(found[:5])


def _manifest_from(body: dict[str, Any]) -> Manifest:
    """A custom tool's manifest from what was sent. The tier is always custom, so it is not asked
    for."""
    try:
        return Manifest.model_validate({**body, "tier": Tier.CUSTOM.value})
    except ValidationError as error:
        raise AppError(
            422, "invalid_tool", "That tool definition is not valid", _explain(error)
        ) from None


async def _find(session: AsyncSession, tool_id: str) -> Tool:
    found = (await load_registry(session)).get(tool_id)
    if found is None:
        raise AppError(404, "tool_not_found", "There is no such tool")
    return found


async def _custom_row(session: AsyncSession, tool_id: str) -> CustomTool:
    row = await session.scalar(select(CustomTool).where(CustomTool.tool_id == tool_id))
    if row is None:
        raise AppError(404, "tool_not_found", "There is no such custom tool")
    return row


@router.get("/tools")
async def list_tools(_who: SignedIn, session: SessionDep) -> list[ToolSummary]:
    """Every tool, bundled and custom, by id."""
    return [_summary(tool) for tool in (await load_registry(session)).all()]


@router.get("/tools/planned")
async def list_planned(_who: SignedIn) -> list[PlannedOut]:
    """The tools a methodology names that Blindspot cannot run yet, with why."""
    return [PlannedOut(**asdict(tool)) for tool in PLANNED.values()]


@router.get("/tools/{tool_id}")
async def get_tool(tool_id: ToolId, _who: SignedIn, session: SessionDep) -> ToolDetail:
    """One tool with its whole manifest."""
    return _detail(await _find(session, tool_id))


@router.post("/tools/{tool_id}/preview")
async def preview(tool_id: ToolId, body: PreviewIn, _who: Admin, session: SessionDep) -> Preview:
    """The exact argument list a call would run and the targets it touches. It checks the values
    the way a run does, and runs nothing."""
    tool = await _find(session, tool_id)
    try:
        call = build_call(tool.manifest, body.values)
    except ToolInputError as error:
        raise AppError(
            422, "invalid_tool_input", "Those values do not fit the tool", str(error)
        ) from None
    return Preview(argv=list(call.argv), targets=list(call.targets))


@router.get("/tools/custom/parsers")
async def list_parsers(_who: Admin) -> list[str]:
    """The output readers a custom tool can use to turn what it prints into findings."""
    return sorted(PARSERS)


@router.post("/tools/custom/image")
async def resolve_image(body: ImageIn, _who: Admin, engine: EngineDep) -> ImageFound:
    """Pin an image named as people write it (`owner/tool:latest`) to its digest. Docker answers
    from what it has, or asks the registry. Nothing is downloaded or saved."""
    try:
        name = parse_name(body.name)
    except ImageNameError as error:
        raise AppError(422, "invalid_image_name", "That is not an image name", str(error)) from None
    if engine is None:
        if name.digest is None:
            raise AppError(
                409,
                "docker_not_connected",
                "Docker is not connected",
                "Connect Docker to look up a tag, or give the image with its @sha256 digest.",
            )
        return ImageFound(image=f"{name.path}@{name.digest}", present=False, size_mb=None)
    try:
        found: NamedImage = await find_image(engine, name)
    except DockerError as error:
        hint = PROXY_HINT if error.status == 403 else ""
        raise AppError(
            502, "image_not_found", "Docker could not find that image", error.message + hint
        ) from None
    return ImageFound(image=found.reference, present=found.present, size_mb=found.size_mb)


@router.post("/tools/custom", status_code=201)
async def create_custom(
    body: Annotated[dict[str, Any], Field(max_length=40)],
    request: Request,
    who: Admin,
    session: SessionDep,
) -> ToolDetail:
    """Define a custom tool. Its id starts with `x.`."""
    manifest = _manifest_from(body)
    registry = await load_registry(session)
    if registry.get(manifest.id) is not None:
        raise AppError(409, "tool_exists", "A tool with that id already exists")
    count = await session.scalar(select(func.count()).select_from(CustomTool))
    if (count or 0) >= MAX_CUSTOM_TOOLS:
        raise AppError(409, "too_many_tools", f"At most {MAX_CUSTOM_TOOLS} custom tools")
    session.add(
        CustomTool(
            tool_id=manifest.id,
            manifest=manifest.model_dump(mode="json"),
            created_by=who.user.id,
        )
    )
    audit.record(
        session,
        request,
        "tool.custom.create",
        actor=who.user,
        target=("tool", manifest.id),
        detail=_audit_detail(manifest),
    )
    return _detail(Tool(manifest, "custom", fingerprint(manifest)))


def _audit_detail(manifest: Manifest) -> dict[str, Any]:
    return {
        "risk": manifest.risk.value,
        "binary": manifest.binary,
        "image": manifest.image,  # an image named here may be run in Docker (approved.py)
        "name": manifest.name,
    }


@router.put("/tools/custom/{tool_id}")
async def replace_custom(
    tool_id: ToolId,
    body: Annotated[dict[str, Any], Field(max_length=40)],
    request: Request,
    who: Admin,
    session: SessionDep,
) -> ToolDetail:
    """Replace a custom tool's definition. Its id cannot change."""
    row = await _custom_row(session, tool_id)
    manifest = _manifest_from(body)
    if manifest.id != tool_id:
        raise AppError(422, "tool_id_changed", "A tool's id cannot be changed")
    row.manifest = manifest.model_dump(mode="json")
    audit.record(
        session,
        request,
        "tool.custom.update",
        actor=who.user,
        target=("tool", tool_id),
        detail=_audit_detail(manifest),
    )
    return _detail(Tool(manifest, "custom", fingerprint(manifest)))


@router.delete("/tools/custom/{tool_id}", status_code=204)
async def delete_custom(
    tool_id: ToolId, request: Request, who: Admin, session: SessionDep
) -> Response:
    """Remove a custom tool."""
    row = await _custom_row(session, tool_id)
    await session.delete(row)
    if (setting := await session.get(ToolSetting, tool_id)) is not None:
        await session.delete(setting)
    audit.record(session, request, "tool.custom.delete", actor=who.user, target=("tool", tool_id))
    return Response(status_code=204)
