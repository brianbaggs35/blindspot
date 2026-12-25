"""Running one program: the part that does the work, inside the launcher.

The program is started from an argument list, never a shell, in a process group of its own, in a
fresh work directory, with an environment that holds only what the request names. In the container
the launcher is root, and the program is run as an unprivileged user through `setpriv`, with no
capabilities, `no-new-privileges` and the operating system's limits on CPU, memory, processes,
files and open files. A run ends when the program does, or is killed, with every process it started,
when the wall clock or the output runs out. What the program wrote is kept exactly as it came.
"""

import asyncio
import contextlib
import os
import pwd
import resource
import shutil
import signal
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from app.tools.runner.model import BadRequestError, RunLimits, RunnerError, RunRequest, RunResult

SEARCH_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin"
# A program that is only a way to run other text. Refusing them is a second fence, not the only one:
# the first is that nothing here ever builds a command line out of text.
SHELLS = frozenset(
    {"sh", "ash", "bash", "dash", "ksh", "mksh", "zsh", "csh", "tcsh", "fish", "rbash", "busybox"}
)
READ_CHUNK = 64 * 1024
DRAIN_S = 2.0


CAP_SETPCAP = 8


def can_drop_bounding(status: str = "/proc/self/status") -> bool:
    """Whether this process may empty a child's bounding set (it holds CAP_SETPCAP)."""
    for line in Path(status).read_text().splitlines():
        if line.startswith("CapEff:"):
            return bool(int(line.split()[1], 16) >> CAP_SETPCAP & 1)
    return False  # pragma: no cover - /proc always has the line


class Sandbox:
    """Runs requests. `user` is the account programs run as (None runs them as the current user,
    for tests and development); `setpriv` is the program that drops to it."""

    name = "local"

    def __init__(
        self,
        *,
        user: str | None = None,
        work_root: str | None = None,
        setpriv: str | None = None,
        max_concurrent: int = 8,
        ceiling: RunLimits | None = None,
        drop_bounding: bool | None = None,
    ) -> None:
        self.user = user
        self._account = pwd.getpwnam(user) if user is not None else None
        self.work_root = work_root
        self.ceiling = ceiling
        self.drop_bounding = can_drop_bounding() if drop_bounding is None else drop_bounding
        self._slots = asyncio.Semaphore(max_concurrent)
        self._groups: set[int] = set()  # the process groups of the runs that are going now
        self.setpriv = setpriv
        if user is not None and setpriv is None:
            self.setpriv = shutil.which("setpriv")
            if self.setpriv is None:
                raise RunnerError("setpriv is not installed, so programs cannot be run as a user")

    # ---- what is run --------------------------------------------------------------------------

    def _executable(self, program: str) -> str:
        if os.path.basename(program) in SHELLS:
            raise BadRequestError("a shell cannot be run")
        if "/" in program:
            found: str | None = (
                program if os.access(program, os.X_OK) and os.path.isfile(program) else None
            )
        else:
            found = shutil.which(program, path=SEARCH_PATH)
        if found is None:
            raise RunnerError(f"{program} is not installed")
        # busybox is one program with many names (cat, env, sleep ...); it is refused by that name
        # above and when it is called as a shell, but a name that is no shell may be run.
        if os.path.basename(os.path.realpath(found)) in SHELLS - {"busybox"}:
            raise BadRequestError("a shell cannot be run")
        return found

    def _command(self, executable: str, argv: tuple[str, ...]) -> list[str]:
        if self._account is None or self.setpriv is None:
            return [executable, *argv[1:]]
        # Whoever is not root and has no capabilities, and cannot gain any (no-new-privileges),
        # has none. Emptying the bounding set as well takes CAP_SETPCAP, which the container does
        # not give, so it is done only where it can be.
        return [
            self.setpriv,
            f"--reuid={self._account.pw_uid}",
            f"--regid={self._account.pw_gid}",
            "--clear-groups",
            "--no-new-privs",
            *(["--bounding-set=-all"] if self.drop_bounding else []),
            "--inh-caps=-all",
            "--ambient-caps=-all",
            "--",
            executable,
            *argv[1:],
        ]

    def limited(self, limits: RunLimits) -> RunLimits:
        """The request's limits, held to the ceiling the launcher was started with."""
        if self.ceiling is None:
            return limits
        ceiling = self.ceiling
        return RunLimits(
            timeout_s=min(limits.timeout_s, ceiling.timeout_s),
            max_output_bytes=min(limits.max_output_bytes, ceiling.max_output_bytes),
            cpu_s=min(limits.cpu_s, ceiling.cpu_s),
            memory_bytes=min(limits.memory_bytes, ceiling.memory_bytes),
            processes=min(limits.processes, ceiling.processes),
            file_bytes=min(limits.file_bytes, ceiling.file_bytes),
            open_files=min(limits.open_files, ceiling.open_files),
        )

    # ---- the run ------------------------------------------------------------------------------

    async def run(self, request: RunRequest) -> RunResult:
        executable = self._executable(request.argv[0])
        limits = self.limited(request.limits)
        async with self._slots:
            work = self._work_directory()
            try:
                return await self._run(request, executable, limits, work)
            finally:
                shutil.rmtree(work, ignore_errors=True)

    @property
    def running(self) -> int:
        """How many runs are going now."""
        return len(self._groups)

    def kill_all(self) -> int:
        """Kill every run that is going now, with everything each started. Each one ends as a run
        that was killed (its signal is 9), so whoever asked for it gets an answer. Returns how many
        were stopped."""
        groups = list(self._groups)
        for group in groups:
            kill_group(group)
        return len(groups)

    def _work_directory(self) -> str:
        if self.work_root is not None:
            root = Path(self.work_root)
            root.mkdir(parents=True, exist_ok=True)
            # Set rather than asked of mkdir: the umask of whoever started the launcher would take
            # it away, and the tools' account must pass through to reach its own folder.
            root.chmod(0o711)
        work = tempfile.mkdtemp(prefix="run-", dir=self.work_root)
        if self._account is not None:
            os.chown(work, self._account.pw_uid, self._account.pw_gid)
        os.chmod(work, 0o700)
        return work

    async def _run(
        self, request: RunRequest, executable: str, limits: RunLimits, work: str
    ) -> RunResult:
        environment = {
            "PATH": SEARCH_PATH,
            "HOME": work,
            "TMPDIR": work,
            "LANG": "C.UTF-8",
            **request.env,
        }
        started = time.monotonic()
        try:
            process = await asyncio.create_subprocess_exec(
                *self._command(executable, request.argv),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=environment,
                cwd=work,
                start_new_session=True,
                preexec_fn=_limiter(limits),
            )
        except OSError as error:
            raise RunnerError(
                f"{request.argv[0]} could not be started ({error.strerror})"
            ) from error
        output = _Output(limits.max_output_bytes)
        timed_out = False
        self._groups.add(process.pid)
        try:
            async with asyncio.timeout(limits.timeout_s):
                await self._until_done(process, request.stdin, output)
        except TimeoutError:
            timed_out = True
        finally:
            self._groups.discard(process.pid)
            kill_group(process.pid)
        code = await reap(process)
        return RunResult(
            argv=request.argv,
            executable=executable,
            exit_code=code if code >= 0 else None,
            signal=-code if code < 0 else None,
            timed_out=timed_out,
            truncated=output.truncated,
            duration_s=round(time.monotonic() - started, 3),
            stdout=bytes(output.stdout),
            stderr=bytes(output.stderr),
            runner=self.name,
        )

    async def _until_done(
        self, process: asyncio.subprocess.Process, stdin: bytes, output: _Output
    ) -> None:
        out = cast("asyncio.StreamReader", process.stdout)  # all three are pipes, see _run
        err = cast("asyncio.StreamReader", process.stderr)
        feed = asyncio.create_task(_feed(cast("asyncio.StreamWriter", process.stdin), stdin))
        readers = [
            asyncio.create_task(_read(out, output.stdout, output, process.pid)),
            asyncio.create_task(_read(err, output.stderr, output, process.pid)),
        ]
        try:
            await asyncio.gather(*readers)
            await process.wait()
        finally:
            for task in (feed, *readers):
                task.cancel()
            await asyncio.gather(feed, *readers, return_exceptions=True)


class _Output:
    """What a run has written so far, held to a total size between the two streams."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.truncated = False

    @property
    def room(self) -> int:
        return self.limit - len(self.stdout) - len(self.stderr)


async def _read(stream: asyncio.StreamReader, into: bytearray, output: _Output, group: int) -> None:
    while chunk := await stream.read(READ_CHUNK):
        room = output.room
        if len(chunk) > room:
            into.extend(chunk[:room])
            output.truncated = True
            kill_group(group)
            return
        into.extend(chunk)


async def reap(process: asyncio.subprocess.Process) -> int:
    """How the program ended, once it has been killed. One that cannot be reaped in time (it is
    stuck in the kernel) is reported as killed."""
    try:
        async with asyncio.timeout(DRAIN_S):
            return await process.wait()
    except TimeoutError:
        return -signal.SIGKILL


async def _feed(stdin: asyncio.StreamWriter, data: bytes) -> None:
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stdin.write(data)
        await stdin.drain()
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stdin.close()


def kill_group(group: int) -> None:
    """Kill the program and everything it started that is still in its process group."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(group, signal.SIGKILL)


def _limiter(limits: RunLimits) -> Callable[[], None]:
    """What the child does between fork and exec: take on the limits. Set before `setpriv` runs,
    they hold for the program too; the process count is per user, so it is checked once the user
    has changed."""
    settings = (
        (resource.RLIMIT_CPU, int(limits.cpu_s)),
        (resource.RLIMIT_AS, int(limits.memory_bytes)),
        (resource.RLIMIT_NPROC, int(limits.processes)),
        (resource.RLIMIT_FSIZE, int(limits.file_bytes)),
        (resource.RLIMIT_NOFILE, int(limits.open_files)),
        (resource.RLIMIT_CORE, 0),
    )

    def apply() -> None:  # pragma: no cover - it runs in the child, between fork and exec
        for kind, value in settings:
            resource.setrlimit(kind, (value, value))

    return apply
