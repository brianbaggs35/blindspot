"""Running the calls the engine has allowed.

A built-in tool is Python in this process and reads the target only through a fetcher held to the
pentest's scope. A program is started by the launcher inside the container, or in its own Docker
container, whichever the Tools settings say, under the tool's limits, and what it prints is read
into the one result shape. Either way the answer is an `Execution`: a result, or why there is none.
"""

import asyncio
import time
from collections.abc import Callable
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.ports import Execution
from app.config import get_settings
from app.db.models import ToolSetting
from app.pentests.scope import CompiledScope
from app.tools.analyzers import HANDLERS, FetchError
from app.tools.analyzers.scoped import Capture, ScopedFetcher
from app.tools.argv import Call
from app.tools.manifest import CACHE, Manifest
from app.tools.parsers import ParseError, parse_output
from app.tools.parsers.schema import ToolResult
from app.tools.parsers.summary import UNREAD
from app.tools.registry import Tool
from app.tools.runner.model import (
    MAX_FILE_BYTES,
    MAX_MEMORY_BYTES,
    MAX_OUTPUT_BYTES,
    MAX_TIMEOUT_S,
    RunLimits,
    Runner,
    RunnerError,
    RunRequest,
    RunResult,
)
from app.tools.settings import (
    Limits,
    Probe,
    Resolution,
    Where,
    docker_image,
    limits_of,
    resolve,
    run_mode,
    settings_by_tool,
)

MEGABYTE = 1024 * 1024
MIN_MEMORY_BYTES = 16 * MEGABYTE
MIN_CPU_S = 600
MAX_EVIDENCE = 2 * MEGABYTE
NO_RUNNER = "No tool runner is connected for this tool."
NO_FILES_IN_DOCKER = (
    "This tool reads a file from the data folder, which a container cannot see. "
    "Set the tool to run locally."
)
NO_SOURCE_IN_DOCKER = (
    "This tool reads the imported source code, which a container cannot see. "
    "Set the tool to run locally."
)

Fetchers = Callable[[CompiledScope], ScopedFetcher]


class ToolExecutor:
    """The `Executor` of the engine. `local` is the launcher and `docker` the Docker runner; either
    is None when this installation has none."""

    def __init__(  # the collaborators the tests swap
        self,
        sessions: async_sessionmaker[AsyncSession],
        *,
        local: Runner | None,
        docker: Runner | None,
        probe: Probe,
        fetchers: Fetchers = ScopedFetcher,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.sessions = sessions
        self.local = local
        self.docker = docker
        self.probe = probe
        self.fetchers = fetchers
        self.clock = clock

    async def run(self, tool: Tool, call: Call, scope: CompiledScope) -> Execution:
        manifest = tool.manifest
        async with self.sessions() as session:
            setting = await session.get(ToolSetting, manifest.id)
            mode = await run_mode(session)
        # Looking for Docker talks to its socket, so it is kept off the event loop.
        found = await asyncio.to_thread(resolve, manifest, setting, mode, self.probe)
        if problem := self._why_not(manifest, found):
            return _failed(problem)
        limits = limits_of(manifest, setting)
        if found.mode is Where.BUILTIN:
            return await self._builtin(manifest, call, scope, limits)
        runner = cast("Runner", self.local if found.mode is Where.LOCAL else self.docker)
        # The launcher and a container of Blindspot's own image are given the program's full
        # path; a container of another image looks the name up itself.
        argv = (found.path, *call.argv[1:]) if found.path else call.argv
        image = None
        if found.mode is Where.DOCKER:
            image = (await asyncio.to_thread(docker_image, manifest, setting, self.probe)).reference
        try:
            ran = await runner.run(run_request(manifest, argv, limits, image))
        except RunnerError as error:
            return _failed(str(error))
        return _read(manifest, ran, limits)

    async def unavailable(self, tools: list[Tool]) -> dict[str, str]:
        async with self.sessions() as session:
            settings = await settings_by_tool(session)
            mode = await run_mode(session)

        def check() -> dict[str, str]:
            problems: dict[str, str] = {}
            for tool in tools:
                manifest = tool.manifest
                found = resolve(manifest, settings.get(manifest.id), mode, self.probe)
                if problem := self._why_not(manifest, found):
                    problems[manifest.id] = problem
            return problems

        return await asyncio.to_thread(check)

    def _why_not(self, manifest: Manifest, found: Resolution) -> str | None:
        """Why this tool cannot run here, or None when it can."""
        if found.mode is None:
            return found.problem
        if found.mode is Where.BUILTIN:
            return None
        if (self.local if found.mode is Where.LOCAL else self.docker) is None:
            return NO_RUNNER
        if found.mode is Where.DOCKER and manifest.reads_source():
            return NO_SOURCE_IN_DOCKER
        if found.mode is Where.DOCKER and manifest.reads_files():
            return NO_FILES_IN_DOCKER
        return None

    async def _builtin(
        self, manifest: Manifest, call: Call, scope: CompiledScope, limits: Limits
    ) -> Execution:
        handler = HANDLERS.get(manifest.handler or "")
        if handler is None:
            return _failed(f"There is no built-in tool called {manifest.handler}.")
        started = self.clock()
        result: ToolResult | None = None
        problem: str | None = None
        async with self.fetchers(scope) as fetcher:
            try:
                async with asyncio.timeout(limits.timeout_s):
                    result = await handler(call.values, fetcher)
            except TimeoutError:
                problem = _too_long(limits)
            except FetchError as error:
                problem = str(error)
            evidence = _evidence(fetcher.captures)
        if result is not None:
            result = result.model_copy(update={"tool": manifest.id})
        duration = int((self.clock() - started) * 1000)
        return Execution(result, evidence, None, duration, error=problem)


def _failed(problem: str) -> Execution:
    return Execution(None, None, None, 0, error=problem)


def _too_long(limits: Limits) -> str:
    return f"It ran for longer than {limits.timeout_s} seconds and was stopped."


def _evidence(captures: list[Capture]) -> str | None:
    """What a built-in tool sent and received, to keep with its result."""
    text = "\n\n".join(f"{one.url}\n{one.request}{one.response}" for one in captures)
    return text[:MAX_EVIDENCE] or None


def run_request(
    manifest: Manifest, argv: tuple[str, ...], limits: Limits, image: str | None
) -> RunRequest:
    """The run, with the tool's limits held to what a runner accepts. A run in the app's own
    container (no `image`) gets the variables the manifest names."""
    defaults = RunLimits()
    timeout = min(float(limits.timeout_s), MAX_TIMEOUT_S)
    memory = limits.memory_mb * MEGABYTE if limits.memory_mb else defaults.memory_bytes
    env, keeps_files = _environment(manifest) if image is None else ({}, False)
    return RunRequest(
        argv,
        RunLimits(
            timeout_s=timeout,
            max_output_bytes=min(limits.max_output_mb * MEGABYTE, MAX_OUTPUT_BYTES),
            cpu_s=max(int(timeout), MIN_CPU_S),
            memory_bytes=max(min(memory, MAX_MEMORY_BYTES), MIN_MEMORY_BYTES),
            # A downloaded vulnerability database is far bigger than anything a tool prints.
            file_bytes=MAX_FILE_BYTES if keeps_files else defaults.file_bytes,
        ),
        env,
        image=image,
        cpus=limits.cpus or 1.0,
    )


def _environment(manifest: Manifest) -> tuple[dict[str, str], bool]:
    """The manifest's variables, and whether the tool keeps files between runs. A variable that
    needs the cache folder is left out where there is none."""
    cache = get_settings().tool_cache_dir
    kept = f"{cache}/{manifest.binary}"
    env = {
        name: value.replace(CACHE, kept)
        for name, value in manifest.env.items()
        if cache or CACHE not in value
    }
    return env, bool(cache) and any(CACHE in value for value in manifest.env.values())


def _last_line(data: bytes) -> str:
    lines = [line.strip() for line in data.decode("utf-8", errors="replace").splitlines()]
    return next((line for line in reversed(lines) if line), "")[:300]


def _problem(manifest: Manifest, ran: RunResult, limits: Limits) -> str | None:
    """Why a run that ended counts as failed, or None."""
    if ran.timed_out:
        return _too_long(limits)
    if ran.truncated and ran.exit_code is None:
        return "It printed more than it is allowed to and was stopped."
    if ran.exit_code is None:
        return f"It was stopped by signal {ran.signal}."
    if ran.exit_code not in manifest.ok_exit_codes:
        said = _last_line(ran.stderr) or _last_line(ran.stdout)
        return f"It ended with exit code {ran.exit_code}" + (f": {said}" if said else ".")
    return None


def _parsed(manifest: Manifest, ran: RunResult) -> ToolResult:
    """The result of a run that succeeded. A tool with no parser is not reported as having found
    nothing: the result says its output was not read."""
    if not manifest.parsers:
        return ToolResult(tool=manifest.id, parser=UNREAD)
    result = parse_output(manifest.parsers[0], manifest.id, ran.stdout)
    return result.model_copy(update={"truncated": True}) if ran.truncated else result


def _read(manifest: Manifest, ran: RunResult, limits: Limits) -> Execution:
    raw = (ran.stdout + ran.stderr).decode("utf-8", errors="replace")[:MAX_EVIDENCE]
    duration = int(ran.duration_s * 1000)
    result: ToolResult | None = None
    problem = _problem(manifest, ran, limits)
    if problem is None:
        try:
            result = _parsed(manifest, ran)
        except ParseError as error:
            problem = f"Its output could not be read. {error}"
    return Execution(result, raw or None, ran.exit_code, duration, error=problem)
