"""The Docker runner: one tool call, one short-lived container.

The container is created from an image the lock allows, with a read-only root file system, no
capabilities, no new privileges, an unprivileged user, memory, process and CPU limits, only the
bridge or no network, and a few memory-backed folders to write in. Its output is read while it runs
and the container is killed when the clock or the output cap runs out, then it is removed, whatever
happened. Nothing from the host is mounted.
"""

import asyncio
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx2

from app.tools.docker import policy
from app.tools.docker.engine import DockerEngine, DockerError, address_of
from app.tools.docker.lock import is_image_id, load_lock
from app.tools.docker.pull import Report, pull_image
from app.tools.runner.model import RunnerError, RunRequest, RunResult

WORK_DIR = "/work"
# Memory-backed folders inside the container, writable by the tool and gone with it.
SCRATCH_DIRS = (WORK_DIR, "/tmp")  # noqa: S108  # NOSONAR  # nosec B108
SCRATCH_BYTES = 256 * 1024 * 1024
KILLED = 137  # 128 + SIGKILL, what Docker says about a container that was killed
SIGKILL = 9
LOG_GRACE_S = 10.0
NO_LOCAL_IMAGE = (
    "Docker does not have this image, and an image named by its id is on no registry. "
    "Build or load it on the Docker that runs tools; for Blindspot's own, that Docker must be "
    "the one that runs Blindspot."
)
# The images that may run or be pulled besides the lock's, asked for before every run.
Approved = Callable[[], Awaitable[frozenset[str]]]


class Collector:
    """Gathers a container's output up to a cap, and says when the cap was reached."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.truncated = False
        self.full = asyncio.Event()

    def take(self, out: bytes, err: bytes) -> None:
        for piece, held in ((out, self.stdout), (err, self.stderr)):
            room = max(self.cap - len(self.stdout) - len(self.stderr), 0)
            if len(piece) > room:
                self.truncated = True
                self.full.set()
            held.extend(piece[:room])
        if len(self.stdout) + len(self.stderr) >= self.cap:
            self.full.set()


def _ulimit(name: str, value: int) -> dict[str, str | int]:
    return {"Name": name, "Soft": value, "Hard": value}


def spec_for(request: RunRequest, image: str) -> dict[str, Any]:
    """The container for a request: `argv[0]` is the program, so the image's own entry point is
    replaced, and nothing of the host is shared."""
    limits = request.limits
    return {
        "Image": image,
        "Entrypoint": [request.argv[0]],
        "Cmd": list(request.argv[1:]),
        # The one writable place a tool may keep its own files (see SCRATCH_DIRS).
        "Env": [
            f"HOME={SCRATCH_DIRS[1]}",
            *(f"{name}={value}" for name, value in request.env.items()),
        ],
        "User": policy.RUN_AS,
        "WorkingDir": WORK_DIR,
        "Tty": False,
        "Labels": {"blindspot.tool": "1"},
        # An image's own health check is for the service it runs, not for one tool call.
        "Healthcheck": {"Test": ["NONE"]},
        "HostConfig": {
            "ReadonlyRootfs": True,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges:true"],
            "NetworkMode": request.network,
            "Memory": limits.memory_bytes,
            "MemorySwap": limits.memory_bytes,
            "NanoCpus": int(request.cpus * 1_000_000_000),
            "PidsLimit": limits.processes,
            "Init": True,
            "Ulimits": [
                _ulimit("nofile", limits.open_files),
                _ulimit("fsize", limits.file_bytes),
                _ulimit("cpu", limits.cpu_s),
            ],
            "Mounts": [
                {
                    "Type": "tmpfs",
                    "Target": target,
                    "TmpfsOptions": {"SizeBytes": SCRATCH_BYTES, "Mode": 0o1777},
                }
                for target in SCRATCH_DIRS
            ],
        },
    }


async def drain(logs: asyncio.Task[None], grace_s: float = LOG_GRACE_S) -> None:
    """Let the output reader finish what Docker still has for it, but not forever."""
    try:
        await asyncio.wait_for(logs, grace_s)
    except TimeoutError, DockerError:
        logs.cancel()


class DockerRunner:
    """Runs a validated tool call in a container. `pull_missing` says whether an image that
    Docker does not have is pulled first (the "pull on first use" setting) or the call fails."""

    name = "docker"

    def __init__(
        self, engine: DockerEngine, *, pull_missing: bool = True, approved: Approved | None = None
    ) -> None:
        self._engine = engine
        self._pull_missing = pull_missing
        self._approved = approved

    async def aclose(self) -> None:
        """Close the connection to Docker."""
        await self._engine.aclose()

    async def ensure_image(self, reference: str, report: Report | None = None) -> None:
        """Make sure Docker has the image. A pull that fails is a `RunnerError` in words."""
        if await self._engine.has_image(reference):
            return
        if is_image_id(reference):  # not a name a registry knows, so there is nothing to pull
            raise RunnerError(NO_LOCAL_IMAGE)
        if not self._pull_missing:
            raise RunnerError("The tool's image is not on this machine and pulling is off.")
        outcome = await pull_image(self._engine, reference, report)
        if not outcome.ok:
            raise RunnerError(outcome.detail)

    async def run(self, request: RunRequest) -> RunResult:
        if request.image is None:
            raise RunnerError("This call names no image to run in.")
        if request.stdin:
            raise RunnerError("A tool in Docker is not given input.")
        if self._approved is not None:
            self._engine.allow_list = await self._approved()
        try:
            await self.ensure_image(request.image)
            return await self._run(request, request.image)
        except DockerError as error:
            raise RunnerError(f"Docker failed: {error.message}") from None
        except policy.Refused as error:
            raise RunnerError(str(error)) from None

    async def _run(self, request: RunRequest, image: str) -> RunResult:
        engine = self._engine
        container = await engine.create(
            spec_for(request, image), f"blindspot-{secrets.token_hex(8)}"
        )
        started = time.monotonic()
        collector = Collector(request.limits.max_output_bytes)
        try:
            await engine.start(container)
            logs = asyncio.create_task(engine.follow_logs(container, collector.take))
            exit_code, forced = await self._finish(container, collector, request.limits.timeout_s)
            await drain(logs)
        finally:
            await engine.remove(container)
        timed_out = forced == "time"
        return RunResult(
            argv=request.argv,
            executable=image,
            exit_code=None if forced else exit_code,
            signal=SIGKILL if forced else None,
            timed_out=timed_out,
            truncated=collector.truncated,
            duration_s=time.monotonic() - started,
            stdout=bytes(collector.stdout),
            stderr=bytes(collector.stderr),
            runner=self.name,
        )

    async def _finish(
        self, container: str, collector: Collector, timeout_s: float
    ) -> tuple[int, str]:
        """Wait for the container to stop; kill it when the clock or the output cap runs out. The
        exit code, and why it was killed ("time", "output") or an empty text."""
        waiter = asyncio.create_task(self._engine.wait(container))
        capped = asyncio.create_task(collector.full.wait())
        try:
            done, _ = await asyncio.wait(
                {waiter, capped}, timeout=timeout_s, return_when=asyncio.FIRST_COMPLETED
            )
            forced = ""
            if waiter not in done:
                forced = "output" if capped in done else "time"
            if forced:
                await self._engine.kill(container)
            return await waiter, forced
        finally:
            capped.cancel()
            waiter.cancel()


def build_docker_runner(
    host: str, lock_path: str, *, pull_missing: bool = True, approved: Approved | None = None
) -> DockerRunner | None:
    """The runner for this installation, or None when no Docker address is set. `host` is a unix
    socket (`unix:///var/run/docker.sock`) or a socket proxy (`tcp://name:2375`)."""
    if not host:
        return None
    return DockerRunner(engine_for(host, lock_path), pull_missing=pull_missing, approved=approved)


def engine_for(host: str, lock_path: str) -> DockerEngine:
    """A connection to Docker that only does what the lock allows."""
    return DockerEngine(client_for(host), load_lock(Path(lock_path)))


def client_for(host: str) -> httpx2.AsyncClient:
    """An HTTP client for the Docker address. It never follows redirects and never uses a proxy
    from the environment: the Engine is a local service."""
    try:
        path, base_url = address_of(host)
    except ValueError as error:
        raise RunnerError(str(error)) from None
    transport = httpx2.AsyncHTTPTransport(uds=path) if path else None
    return httpx2.AsyncClient(transport=transport, base_url=base_url, trust_env=False)
