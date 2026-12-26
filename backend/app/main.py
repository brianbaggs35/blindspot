"""The application factory."""

import asyncio
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from typing import cast

import structlog
from fastapi import FastAPI, Request, Response

from app.agents.startup import build_supervisor, open_agents
from app.agents.supervisor import MissionSupervisor
from app.auth.csrf import csrf_guard
from app.auth.ratelimit import FailureLimiter
from app.auth.setup_code import SetupGate
from app.config import get_settings
from app.cve.refresh import refresh_loop
from app.cve.service import Enrichment
from app.db.session import Database
from app.errors import install_error_handlers
from app.log import configure_logging
from app.routers import ROUTERS
from app.setup.acme import JobBoard
from app.setup.renewal import renewal_loop
from app.tools.approved import approved_images
from app.tools.docker.downloads import ImageDownloads
from app.tools.docker.runner import build_docker_runner, engine_for
from app.tools.runner import build_runner
from app.vault import open_vault

REQUEST_ID_HEADER = "X-Request-ID"


async def add_request_id(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Give every request an id, use it in the logs and return it to the caller."""
    request_id = uuid.uuid4().hex
    request.state.request_id = request_id
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    response = await call_next(request)
    response.headers[REQUEST_ID_HEADER] = request_id
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Open the vault and the database pool when the server starts, and close the pool when it
    stops. A missing or too short secret key stops the server from starting. Connecting to the
    database is lazy, so the server starts while the database is still coming up (/api/ready)."""
    app.state.vault = open_vault(get_settings())
    app.state.database = Database(get_settings().database_url)
    # Agents run only where a tool can: this is set to a MissionSupervisor once one is built and
    # has picked up what was running. Until then the missions API answers "no_runner".
    app.state.missions = None
    app.state.tool_runner = build_runner(get_settings().tools_socket)
    # The Docker runner, when a Docker address is set (see docs/how-to/docker.md).
    app.state.docker_runner = build_docker_runner(
        get_settings().docker_host,
        str(get_settings().docker_lock_file),
        pull_missing=get_settings().docker_pull_missing,
        approved=partial(approved_images, app.state.database.sessions, get_settings().docker_host),
    )
    # Images an administrator downloads from the Tools page.
    app.state.image_downloads = (
        ImageDownloads(
            partial(engine_for, get_settings().docker_host, str(get_settings().docker_lock_file))
        )
        if get_settings().docker_host
        else None
    )
    # The CVE cache: asked of public services, and its KEV and EPSS lists are downloaded daily.
    app.state.cve = Enrichment.build()
    await app.state.setup_gate.prepare(app.state.database)
    supervisor = build_supervisor(
        app.state.database,
        local=app.state.tool_runner,
        docker=app.state.docker_runner,
        docker_host=get_settings().docker_host,
    )
    agents = (
        asyncio.create_task(open_agents(supervisor, partial(setattr, app.state, "missions")))
        if supervisor
        else None
    )
    # A certificate that app installed is renewed when it is nearly due (see app.setup.acme).
    renewals = asyncio.create_task(
        renewal_loop(app.state.acme_jobs, get_settings(), app.state.database)
    )
    downloads = asyncio.create_task(
        refresh_loop(app.state.cve, app.state.database, get_settings().cve_refresh_hours)
    )
    try:
        yield
    finally:
        renewals.cancel()
        downloads.cancel()
        waiting = [renewals, downloads]
        if agents is not None:
            agents.cancel()
            waiting.append(agents)
        await asyncio.gather(*waiting, return_exceptions=True)
        await app.state.acme_jobs.stop()
        missions = cast("MissionSupervisor | None", app.state.missions)
        if missions is not None:
            await missions.stop()
        if app.state.docker_runner is not None:
            await app.state.docker_runner.aclose()
        if app.state.image_downloads is not None:
            await app.state.image_downloads.aclose()
        await app.state.database.close()


def create_app() -> FastAPI:
    """Build the app. Called by the server (`app.main:create_app`) and by the tests."""
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Blindspot",
        version=settings.release,
        lifespan=lifespan,
        # The interactive docs are for development only.
        docs_url="/api/docs" if settings.environment == "development" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.environment == "development" else None,
    )
    app.state.limiter = FailureLimiter(
        settings.throttle_failures, settings.throttle_window_minutes * 60
    )
    app.state.passkey_limiter = FailureLimiter(
        settings.passkey_failures, settings.throttle_window_minutes * 60
    )
    chosen = settings.setup_code.get_secret_value() if settings.setup_code else None
    app.state.setup_gate = SetupGate(chosen)
    app.state.acme_jobs = JobBoard()
    app.state.started = time.monotonic()
    # The last one added runs first: the request id is made before anything can refuse a request.
    app.middleware("http")(csrf_guard)
    app.middleware("http")(add_request_id)
    install_error_handlers(app)
    for router in ROUTERS:
        app.include_router(router)
    return app
