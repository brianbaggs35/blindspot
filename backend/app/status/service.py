"""Checking each part. Looking never changes anything: a socket is opened and closed, a few
rows are counted, and the disk is asked how full it is."""

import asyncio
import platform
import shutil
from dataclasses import dataclass
from datetime import datetime
from importlib import metadata
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.migrate import alembic_config
from app.db.models import AiModel, AiProvider, CveFeed, Mission, MissionStep
from app.setup.acme import installed
from app.status.schemas import Component, Fact, State, SystemStatus, Version
from app.tools.docker.lock import LockError, load_lock
from app.tools.docker.own import OwnImage
from app.tools.registry import load_registry
from app.tools.settings import (
    DockerState,
    Probe,
    Status,
    resolve,
    run_mode,
    settings_by_tool,
)

LIVE_MISSIONS = ("pending", "running", "paused", "cancelling")
SOCKET_SECONDS = 2.0
DISK_WARNING_PERCENT = 90
CERTIFICATE_WARNING_DAYS = 14
TOOLS_PAGE = "/tools"
CERTIFICATE_PAGE = "/certificate"
PACKAGES = (
    ("FastAPI", "fastapi"),
    ("Uvicorn", "uvicorn"),
    ("Pydantic AI", "pydantic-ai-slim"),
    ("Anthropic SDK", "anthropic"),
    ("OpenAI SDK", "openai"),
    ("Ollama SDK", "ollama"),
    ("SQLAlchemy", "sqlalchemy"),
    ("Alembic", "alembic"),
    ("Playwright", "playwright"),
    ("SSLyze", "sslyze"),
)


@dataclass(frozen=True)
class Running:
    """What only the running server knows about itself."""

    agents_ready: bool
    uptime_seconds: int


class RememberedProbe:
    """A probe that asks about Docker once, since that is a network round trip."""

    def __init__(self, probe: Probe) -> None:
        self._probe = probe
        self._docker: DockerState | None = None
        self._own: OwnImage | None = None

    def locate(self, binary: str) -> str | None:
        return self._probe.locate(binary)

    def docker(self) -> DockerState:
        if self._docker is None:
            self._docker = self._probe.docker()
        return self._docker

    def own_image(self) -> OwnImage:
        if self._own is None:
            self._own = self._probe.own_image()
        return self._own


def overall_of(components: list[Component]) -> State:
    states = {one.state for one in components}
    return next((one for one in (State.DOWN, State.WARNING) if one in states), State.OK)


def duration_words(seconds: int) -> str:
    minutes = seconds // 60
    days, hours, minutes = minutes // 1440, (minutes // 60) % 24, minutes % 60
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def size_words(size: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def api_component(settings: Settings, running: Running) -> Component:
    return Component(
        id="api",
        name="API server",
        state=State.OK,
        summary="Serving requests.",
        facts=[
            Fact(label="Release", value=settings.release),
            Fact(label="Environment", value=settings.environment),
            Fact(label="Up for", value=duration_words(running.uptime_seconds)),
        ],
    )


def _head_revision(url: str) -> str:
    return str(ScriptDirectory.from_config(alembic_config(url)).get_current_head())


async def database_component(session: AsyncSession, url: str) -> tuple[Component, str]:
    """The database, and the version of PostgreSQL it runs."""
    server = str(await session.scalar(text("SHOW server_version"))).split(" ")[0]
    size = await session.scalar(text("SELECT pg_database_size(current_database())"))
    current = await session.scalar(text("SELECT version_num FROM alembic_version"))
    head = await asyncio.to_thread(_head_revision, url)
    pending = current != head
    component = Component(
        id="database",
        name="Database",
        state=State.WARNING if pending else State.OK,
        summary="Migrations are waiting to run." if pending else "Connected and up to date.",
        facts=[
            Fact(label="PostgreSQL", value=server),
            Fact(label="Size", value=size_words(float(size or 0))),
            Fact(label="Schema revision", value=str(current)),
        ],
    )
    return component, server


def storage_component(data_dir: Path) -> Component:
    try:
        usage = shutil.disk_usage(data_dir)
    except OSError:
        return Component(
            id="storage",
            name="Data storage",
            state=State.WARNING,
            summary="The data folder could not be read.",
        )
    used = round(100 * (usage.total - usage.free) / usage.total) if usage.total else 0
    full = used >= DISK_WARNING_PERCENT
    return Component(
        id="storage",
        name="Data storage",
        state=State.WARNING if full else State.OK,
        summary="The disk is almost full." if full else "There is room.",
        facts=[
            Fact(label="Used", value=f"{used}%"),
            Fact(label="Free", value=size_words(float(usage.free))),
        ],
    )


async def _answers(path: str) -> bool:
    """Whether something accepts a connection on this unix socket."""
    try:
        async with asyncio.timeout(SOCKET_SECONDS):
            _, writer = await asyncio.open_unix_connection(path)
            writer.close()
            await writer.wait_closed()
    except OSError:  # a timeout is one too
        return False
    return True


async def launcher_component(socket_path: str) -> Component:
    name = "Tool launcher"
    if not socket_path:
        return Component(
            id="launcher",
            name=name,
            state=State.OFF,
            summary="No launcher is set up, so no tool can run inside this server.",
            href=TOOLS_PAGE,
        )
    up = await _answers(socket_path)
    return Component(
        id="launcher",
        name=name,
        state=State.OK if up else State.DOWN,
        summary="Ready to run tools." if up else "The launcher does not answer.",
        href=TOOLS_PAGE,
    )


def docker_component(docker_host: str, probe: Probe) -> Component:
    if not docker_host:
        state, summary = State.OFF, "Docker is not connected. It is optional."
    elif (found := probe.docker()).reachable:
        state, summary = State.OK, "Connected."
    else:
        state, summary = State.DOWN, found.note
    return Component(id="docker", name="Docker", state=state, summary=summary, href=TOOLS_PAGE)


async def agents_component(session: AsyncSession, running: Running) -> Component:
    live = await session.scalar(
        select(func.count()).select_from(Mission).where(Mission.status.in_(LIVE_MISSIONS))
    )
    waiting = await session.scalar(
        select(func.count())
        .select_from(MissionStep)
        .where(MissionStep.status == "awaiting_approval")
    )
    return Component(
        id="agents",
        name="Agents",
        state=State.OK if running.agents_ready else State.DOWN,
        summary=(
            "Ready to run pentests."
            if running.agents_ready
            else "This server has nothing to run agents with, so pentests do not start."
        ),
        facts=[
            Fact(label="Missions going", value=str(live or 0)),
            Fact(label="Steps waiting for approval", value=str(waiting or 0)),
        ],
        href="/agents",
    )


async def ai_component(session: AsyncSession) -> Component:
    providers = await session.scalar(
        select(func.count()).select_from(AiProvider).where(AiProvider.enabled.is_(True))
    )
    models = await session.scalar(
        select(func.count())
        .select_from(AiModel)
        .join(AiProvider, AiProvider.id == AiModel.provider_id)
        .where(AiModel.enabled.is_(True), AiProvider.enabled.is_(True))
    )
    if not providers:
        state, summary = State.OFF, "No AI provider is switched on, so agents cannot think."
    elif not models:
        state, summary = State.WARNING, "No model is switched on."
    else:
        state, summary = State.OK, "Set up."
    return Component(
        id="ai",
        name="AI providers",
        state=state,
        summary=summary,
        facts=[
            Fact(label="Providers on", value=str(providers or 0)),
            Fact(label="Models on", value=str(models or 0)),
        ],
        href="/ai-providers",
    )


async def cve_component(session: AsyncSession, refresh_hours: int) -> Component:
    feeds = (await session.scalars(select(CveFeed).order_by(CveFeed.name))).all()
    facts = [
        Fact(
            label=feed.name.upper(),
            value=(
                f"{feed.row_count:,} entries, {feed.refreshed_at:%Y-%m-%d}"
                if feed.refreshed_at
                else "not downloaded yet"
            ),
        )
        for feed in feeds
    ]
    failed = [feed.name.upper() for feed in feeds if feed.error]
    if failed:
        state, summary = State.WARNING, f"The last download failed for {', '.join(failed)}."
    elif refresh_hours == 0:
        state, summary = State.OFF, "Daily downloads are switched off."
    elif not feeds:
        state, summary = State.WARNING, "The lists have not been downloaded yet."
    else:
        state, summary = State.OK, f"Downloaded every {refresh_hours} hours."
    return Component(
        id="cve", name="CVE data", state=state, summary=summary, facts=facts, href="/cve"
    )


async def tools_component(session: AsyncSession, probe: Probe) -> Component:
    default = await run_mode(session)
    rows = await settings_by_tool(session)
    tools = (await load_registry(session)).all()
    found = await asyncio.to_thread(
        lambda: [
            resolve(one.manifest, rows.get(one.manifest.id), default, probe).status for one in tools
        ]
    )
    ready = found.count(Status.READY)
    off = found.count(Status.DISABLED)
    broken = len(found) - ready - off
    return Component(
        id="tools",
        name="Tools",
        state=State.WARNING if broken else State.OK,
        summary=f"{broken} cannot run." if broken else "Every tool that is on can run.",
        facts=[
            Fact(label="Ready", value=str(ready)),
            Fact(label="Cannot run", value=str(broken)),
            Fact(label="Switched off", value=str(off)),
        ],
        href=TOOLS_PAGE,
    )


def certificate_component(settings: Settings) -> Component:
    name = "HTTPS certificate"
    found = installed(settings)
    if found is None:
        return Component(
            id="certificate",
            name=name,
            state=State.OFF,
            summary="No certificate was installed from here, so the server's own is in use.",
            href=CERTIFICATE_PAGE,
        )
    ending = found.days_left < CERTIFICATE_WARNING_DAYS
    return Component(
        id="certificate",
        name=name,
        state=State.WARNING if ending else State.OK,
        summary="It ends soon." if ending else "Valid.",
        facts=[
            Fact(label="Host", value=found.host),
            Fact(label="Ends", value=f"{found.expires_at:%Y-%m-%d}"),
            Fact(label="Days left", value=str(found.days_left)),
        ],
        href=CERTIFICATE_PAGE,
    )


def _tool_pack_version(lock_file: Path) -> str | None:
    try:
        return load_lock(lock_file).version
    except LockError:
        return None


def versions(settings: Settings, postgres: str) -> list[Version]:
    found = [
        Version(name="Blindspot", version=settings.release),
        Version(name="Python", version=platform.python_version()),
        Version(name="PostgreSQL", version=postgres),
    ]
    pack = _tool_pack_version(settings.docker_lock_file)
    if pack is not None:
        found.append(Version(name="Tool image lock", version=pack))
    for name, package in PACKAGES:
        try:
            found.append(Version(name=name, version=metadata.version(package)))
        except metadata.PackageNotFoundError:  # an optional package that is not installed
            continue
    return found


async def build_status(
    session: AsyncSession,
    settings: Settings,
    probe: Probe,
    running: Running,
    now: datetime,
) -> SystemStatus:
    remembered = RememberedProbe(probe)
    database, postgres = await database_component(session, settings.database_url)
    components = [
        api_component(settings, running),
        database,
        await asyncio.to_thread(storage_component, settings.data_dir),
        await agents_component(session, running),
        await ai_component(session),
        await launcher_component(settings.tools_socket),
        await asyncio.to_thread(docker_component, settings.docker_host, remembered),
        await tools_component(session, remembered),
        await cve_component(session, settings.cve_refresh_hours),
        await asyncio.to_thread(certificate_component, settings),
    ]
    return SystemStatus(
        overall=overall_of(components),
        checked_at=now,
        release=settings.release,
        uptime_seconds=running.uptime_seconds,
        components=components,
        versions=versions(settings, postgres),
    )
