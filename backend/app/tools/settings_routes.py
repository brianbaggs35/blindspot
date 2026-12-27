"""The Tools settings: how each tool is run, and a button that checks one.

Anyone signed in can read. Changing a setting and testing a tool need an administrator, and a
change is in the audit trail. Reading never runs a program; Test runs one tool's version check
(the arguments of its manifest, as a list, never through a shell) when its mode is Local.
"""

import asyncio
import os
import re
import time
from decimal import Decimal
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import audit
from app.auth.deps import Admin, SignedIn
from app.config import get_settings
from app.db.models import ToolSetting
from app.db.session import SessionDep
from app.errors import AppError
from app.methodology.spec import Strict, ToolId
from app.redact import redact
from app.tools.docker.downloads import ImageDownloads
from app.tools.docker.lock import ImagesLock, LockError, is_image_id, load_lock
from app.tools.install_help import InstallStep, connect_steps, install_steps
from app.tools.manifest import (
    INTERPRETERS,
    RISK_ORDER,
    SHELLS,
    Binary,
    Category,
    Image,
    Manifest,
    ToolRisk,
)
from app.tools.registry import Tool, load_registry
from app.tools.settings import (
    DockerState,
    Limits,
    Probe,
    Resolution,
    RunMode,
    Status,
    SystemProbe,
    Where,
    binary_of,
    docker_image,
    limits_of,
    resolve,
    run_mode,
    set_run_mode,
    settings_by_tool,
)

router = APIRouter(prefix="/api/tools/settings", tags=["tools"])

TEST_SECONDS = 10
TEST_OUTPUT = 4000
_SAFE_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C"}


def get_probe() -> Probe:
    """What the machine has. Tests replace this."""
    return SystemProbe(get_settings().docker_host)


ProbeDep = Annotated[Probe, Depends(get_probe)]


def get_lock() -> ImagesLock:
    """The images a release pins. A lock file that cannot be read offers nothing to download; the
    runner says what is wrong with it."""
    try:
        return load_lock(get_settings().docker_lock_file)
    except LockError:
        return ImagesLock(version="none")


def get_downloads(request: Request) -> ImageDownloads | None:
    return getattr(request.app.state, "image_downloads", None)


LockDep = Annotated[ImagesLock, Depends(get_lock)]
DownloadsDep = Annotated[ImageDownloads | None, Depends(get_downloads)]


class GlobalIn(Strict):
    mode: RunMode


class SettingIn(Strict):
    """Everything an administrator can set for one tool. What is left empty is the manifest's."""

    enabled: bool = True
    mode: Literal["local", "docker"] | None = None
    binary_path: Binary | None = None
    image: Image | None = None
    cpus: Annotated[Decimal, Field(ge=Decimal("0.1"), le=64, decimal_places=2)] | None = None
    memory_mb: Annotated[int, Field(ge=16, le=1_048_576)] | None = None
    timeout_s: Annotated[int, Field(ge=1, le=86_400)] | None = None
    max_output_mb: Annotated[int, Field(ge=1, le=512)] | None = None
    rate_per_s: Annotated[int, Field(ge=1, le=10_000)] | None = None
    max_risk: ToolRisk | None = None

    @field_validator("binary_path")
    @classmethod
    def _plain_program(cls, path: str | None) -> str | None:
        if path is None:
            return None
        name = path.rsplit("/", 1)[-1]
        if ".." in path.split("/") or name.lower() in SHELLS or INTERPRETERS.match(name.lower()):
            raise ValueError("that cannot be a tool: no shells or interpreters, and no '..'")
        return path

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.mode == "docker" and self.binary_path:
            raise ValueError("a program path is for Local, so it cannot be set with Docker")
        if self.mode == "local" and self.image:
            raise ValueError("an image is for Docker, so it cannot be set with Local")
        return self


class ResolutionOut(BaseModel):
    mode: Where | None
    status: Status
    problem: str
    fell_back: bool
    offer: Where | None
    path: str | None


class InstallCommandOut(BaseModel):
    label: str
    text: str


class InstallStepOut(BaseModel):
    title: str
    detail: str
    commands: list[InstallCommandOut]
    link: str | None


def _step(step: InstallStep) -> InstallStepOut:
    return InstallStepOut(
        title=step.title,
        detail=step.detail,
        commands=[InstallCommandOut(label=one.label, text=one.text) for one in step.commands],
        link=step.link,
    )


class LimitsOut(BaseModel):
    cpus: float | None
    memory_mb: int | None
    timeout_s: int
    max_output_mb: int
    rate_per_s: int | None
    max_risk: ToolRisk


class ToolSettingOut(BaseModel):
    id: str
    name: str
    category: Category
    tier: str
    origin: str
    execution: str
    risk: ToolRisk
    explain: str
    license: str | None
    licensing_note: str | None
    enabled: bool
    mode: Literal["local", "docker"] | None
    binary_path: str | None
    image: str | None
    default_binary: str | None
    default_image: str | None
    limits: LimitsOut
    overrides: SettingIn
    effective: ResolutionOut
    install: list[InstallStepOut]


class SettingsOut(BaseModel):
    run_mode: RunMode
    docker: DockerStateOut
    tools: list[ToolSettingOut]


class DockerStateOut(BaseModel):
    reachable: bool
    note: str
    # How to connect one, when none answers.
    steps: list[InstallStepOut]


class ImageOut(BaseModel):
    """The image a tool runs from when it is downloaded from its maker."""

    tool_id: str
    size_mb: int | None
    present: bool
    running: bool
    percent: int
    problem: str


class TestOut(BaseModel):
    mode: Where
    command: list[str]
    exit_code: int | None
    output: str
    duration_ms: int
    version: str | None
    timed_out: bool


SettingsOut.model_rebuild()


def _limits(limits: Limits) -> LimitsOut:
    return LimitsOut(**limits.__dict__)


def _overrides(row: ToolSetting | None) -> SettingIn:
    if row is None:
        return SettingIn()
    return SettingIn.model_construct(
        enabled=row.enabled,
        mode=row.mode,  # pyright: ignore[reportArgumentType]
        binary_path=row.binary_path,
        image=row.image,
        cpus=row.cpus,
        memory_mb=row.memory_mb,
        timeout_s=row.timeout_s,
        max_output_mb=row.max_output_mb,
        rate_per_s=row.rate_per_s,
        max_risk=ToolRisk(row.max_risk) if row.max_risk else None,
    )


def _out(tool: Tool, row: ToolSetting | None, default: RunMode, probe: Probe) -> ToolSettingOut:
    manifest = tool.manifest
    found: Resolution = resolve(manifest, row, default, probe)
    return ToolSettingOut(
        id=manifest.id,
        name=manifest.name,
        category=manifest.category,
        tier=manifest.tier.value,
        origin=tool.origin,
        execution=manifest.execution,
        risk=manifest.risk,
        explain=manifest.explain,
        license=manifest.license,
        licensing_note=manifest.licensing_note,
        enabled=row.enabled if row else True,
        mode=row.mode if row else None,  # pyright: ignore[reportArgumentType]
        binary_path=binary_of(manifest, row),
        image=docker_image(manifest, row, probe).reference,
        default_binary=manifest.binary,
        default_image=docker_image(manifest, None, probe).reference,
        limits=_limits(limits_of(manifest, row)),
        overrides=_overrides(row),
        effective=ResolutionOut(**found.__dict__),
        install=[_step(one) for one in install_steps(manifest, row, found)],
    )


async def _tool(session: AsyncSession, tool_id: str) -> Tool:
    found = (await load_registry(session)).get(tool_id)
    if found is None:
        raise AppError(404, "tool_not_found", "There is no such tool")
    return found


@router.get("")
async def read_settings(_who: SignedIn, session: SessionDep, probe: ProbeDep) -> SettingsOut:
    """The default, the state of Docker and every tool with how it would run now."""
    default = await run_mode(session)
    rows = await settings_by_tool(session)
    state: DockerState = probe.docker()
    return SettingsOut(
        run_mode=default,
        docker=DockerStateOut(
            reachable=state.reachable,
            note=state.note,
            steps=[] if state.reachable else [_step(one) for one in connect_steps()],
        ),
        tools=[
            _out(tool, rows.get(tool.manifest.id), default, probe)
            for tool in (await load_registry(session)).all()
        ],
    )


def _image_out(
    tool_id: str, size_mb: int | None, reference: str, present: bool, downloads: ImageDownloads
) -> ImageOut:
    download = downloads.get(reference)
    running = download is not None and download.running
    return ImageOut(
        tool_id=tool_id,
        size_mb=size_mb,
        present=present and not running,
        running=running,
        percent=download.percent if download else 0,
        problem=download.problem if download and not present else "",
    )


def _image_of_tool(tool: Tool, lock: ImagesLock) -> tuple[str, int | None] | None:
    """The image to download for a tool, and its size when a release knows it: a bundled tool's
    pinned image from its maker, or the image an administrator named for a custom tool. An image
    only known by its id is on no registry, so there is nothing to download."""
    image = tool.manifest.image
    if image is None or is_image_id(image):
        return None
    if tool.origin == "custom":
        return image, None
    locked = lock.find(image)
    return (locked.reference, locked.size_mb) if locked else None


@router.get("/images")
async def read_images(
    _who: SignedIn, session: SessionDep, *, lock: LockDep, downloads: DownloadsDep
) -> list[ImageOut]:
    """The tools that have an image to download, and whether Docker has each one yet."""
    if downloads is None:
        return []
    wanted = [
        (tool.manifest.id, found)
        for tool in (await load_registry(session)).all()
        if (found := _image_of_tool(tool, lock))
    ]
    there = await downloads.present([reference for _, (reference, _size) in wanted])
    return [
        _image_out(tool_id, size_mb, reference, reference in there, downloads)
        for tool_id, (reference, size_mb) in wanted
    ]


@router.post("/{tool_id}/image", status_code=202)
async def download_image(
    tool_id: ToolId,
    request: Request,
    *,
    who: Admin,
    session: SessionDep,
    lock: LockDep,
    downloads: DownloadsDep,
) -> ImageOut:
    """Start downloading the tool's pinned image."""
    tool = await _tool(session, tool_id)
    found = _image_of_tool(tool, lock)
    if found is None:
        raise AppError(409, "no_pinned_image", "This tool has no image to download")
    if downloads is None:
        raise AppError(409, "docker_not_connected", "Docker is not connected")
    reference, size_mb = found
    downloads.start(reference, approved=tool.origin == "custom")
    audit.record(
        session,
        request,
        "tool.image.download",
        actor=who.user,
        target=("tool", tool_id),
        detail={"image": reference},
    )
    return _image_out(tool_id, size_mb, reference, False, downloads)


@router.put("/default")
async def put_default(
    body: GlobalIn, request: Request, who: Admin, session: SessionDep
) -> GlobalIn:
    """Choose how tools run when a tool has no choice of its own."""
    await set_run_mode(session, body.mode)
    audit.record(
        session,
        request,
        "tool.settings.default",
        actor=who.user,
        target=("setting", "tools.run_mode"),
        detail={"mode": body.mode.value},
    )
    return body


def _check(manifest: Manifest, body: SettingIn) -> None:
    """What cannot be set on this tool."""
    if manifest.execution == "builtin" and (body.mode or body.binary_path or body.image):
        raise AppError(
            422, "builtin_tool", "A built-in tool runs inside the app, so it has no mode or image"
        )
    if body.max_risk and RISK_ORDER.index(body.max_risk) > RISK_ORDER.index(manifest.risk):
        raise AppError(
            422, "risk_above_manifest", "A tool cannot be allowed more than its manifest says"
        )


@router.put("/{tool_id}")
async def put_setting(
    tool_id: ToolId,
    body: SettingIn,
    request: Request,
    *,
    who: Admin,
    session: SessionDep,
    probe: ProbeDep,
) -> ToolSettingOut:
    """Set how one tool runs. Everything is replaced: what is left empty is the manifest's."""
    tool = await _tool(session, tool_id)
    _check(tool.manifest, body)
    row = await session.get(ToolSetting, tool_id)
    if row is None:
        row = ToolSetting(tool_id=tool_id)
        session.add(row)
    row.enabled = body.enabled
    row.mode = body.mode
    row.binary_path = body.binary_path
    row.image = body.image
    row.cpus = body.cpus
    row.memory_mb = body.memory_mb
    row.timeout_s = body.timeout_s
    row.max_output_mb = body.max_output_mb
    row.rate_per_s = body.rate_per_s
    row.max_risk = body.max_risk.value if body.max_risk else None
    row.updated_by = who.user.id
    audit.record(
        session,
        request,
        "tool.settings.update",
        actor=who.user,
        target=("tool", tool_id),
        detail=body.model_dump(mode="json", exclude_none=True),
    )
    await session.flush()
    return _out(tool, row, await run_mode(session), probe)


@router.delete("/{tool_id}", status_code=204)
async def reset_setting(
    tool_id: ToolId, request: Request, who: Admin, session: SessionDep
) -> Response:
    """Put a tool back to what its manifest and the default say."""
    await _tool(session, tool_id)
    row = await session.get(ToolSetting, tool_id)
    if row is not None:
        await session.delete(row)
    audit.record(session, request, "tool.settings.reset", actor=who.user, target=("tool", tool_id))
    return Response(status_code=204)


async def _run(path: str, args: list[str], limit: int) -> tuple[int | None, str, bool]:
    """Run one program with these arguments (no shell, no input, a bare environment) and read the
    start of what it printed. Returns the exit code, the output and whether it had to be stopped."""
    process = await asyncio.create_subprocess_exec(
        path,
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=_SAFE_ENV,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), TEST_SECONDS)
    except TimeoutError:
        process.kill()
        await process.wait()
        return None, "", True
    return process.returncode, stdout[:limit].decode("utf-8", errors="replace"), False


@router.post("/{tool_id}/test")
async def test_tool(
    tool_id: ToolId, request: Request, who: Admin, session: SessionDep, probe: ProbeDep
) -> TestOut:
    """Run the tool's version check the way a run would, and show the command, what it printed
    and how long it took. Only a Local tool that is ready can be tested; anything else says what
    is wrong and is never switched to another way."""
    tool = await _tool(session, tool_id)
    manifest = tool.manifest
    row = await session.get(ToolSetting, tool_id)
    found = resolve(manifest, row, await run_mode(session), probe)
    if found.mode is not Where.LOCAL or found.path is None:
        raise AppError(
            409,
            "cannot_test",
            "This tool cannot be tested here",
            found.problem or "Only a tool that runs Local can be tested for now.",
        )
    if manifest.version is None:
        raise AppError(409, "no_version_check", "This tool has no version check to run")
    args = list(manifest.version.args)
    started = time.monotonic()
    code, text, timed_out = await _run(found.path, args, TEST_OUTPUT)
    audit.record(
        session,
        request,
        "tool.settings.test",
        actor=who.user,
        target=("tool", tool_id),
        detail={"exit_code": code, "timed_out": timed_out},
    )
    match = re.search(manifest.version.pattern, text) if text else None
    return TestOut(
        mode=Where.LOCAL,
        command=[os.path.basename(found.path), *args],
        exit_code=code,
        output=redact(text),
        duration_ms=int((time.monotonic() - started) * 1000),
        version=match.group(1) if match else None,
        timed_out=timed_out,
    )
