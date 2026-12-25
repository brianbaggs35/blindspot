"""What a runner is given and what it hands back.

A `RunRequest` is an argument list and its limits, never a command line for a shell. A `RunResult`
is the whole story of one run: the exact arguments, how it ended, how long it took, whether the
output was cut, and the output itself, verbatim, ready for the audit trail and the results store.
The local runner (`local.py`) and the Docker runner share this interface.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

from app.tools.docker.lock import is_image_id, split_reference

MAX_ARGUMENTS = 2000
MAX_ARGUMENT_BYTES = 8192
MAX_TOTAL_BYTES = 128 * 1024
MAX_STDIN_BYTES = 1024 * 1024
MAX_ENV_VARIABLES = 32
MAX_ENV_VALUE_BYTES = 4096
MAX_TIMEOUT_S = 3600.0
MAX_OUTPUT_BYTES = 64 * 1024 * 1024
MAX_MEMORY_BYTES = 8 * 1024**3
MAX_FILE_BYTES = 4 * 1024**3

_ENV_NAME = re.compile(r"[A-Za-z_]\w{0,63}", re.ASCII)
# What a request may not set: where programs are looked up, what code they load first, and the
# application's own settings. Everything else starts empty.
_REFUSED_ENV = frozenset(
    {"PATH", "HOME", "TMPDIR", "IFS", "SHELL", "USER", "LOGNAME", "ENV", "BASH_ENV"}
)
_REFUSED_ENV_PREFIXES = ("LD_", "BLINDSPOT_", "PYTHON", "SSL_CERT", "GCONV", "LOCPATH", "NLSPATH")


class RunnerError(Exception):
    """A run could not be started or its result could not be had. The message is safe to show."""


class BadRequestError(RunnerError):
    """The request breaks a rule, before anything was run."""


@dataclass(frozen=True)
class RunLimits:
    """What a run is held to. The process is killed (with everything it started) when the wall
    clock or the output runs out; the rest are the operating system's limits on the process."""

    timeout_s: float = 300.0
    max_output_bytes: int = 10 * 1024 * 1024
    cpu_s: int = 600
    memory_bytes: int = 2 * 1024**3
    processes: int = 256
    file_bytes: int = 256 * 1024 * 1024
    open_files: int = 1024

    def __post_init__(self) -> None:
        _within("timeout_s", self.timeout_s, 0.05, MAX_TIMEOUT_S)
        _within("max_output_bytes", self.max_output_bytes, 1, MAX_OUTPUT_BYTES)
        _within("cpu_s", self.cpu_s, 1, int(MAX_TIMEOUT_S) * 4)
        _within("memory_bytes", self.memory_bytes, 16 * 1024**2, MAX_MEMORY_BYTES)
        _within("processes", self.processes, 1, 4096)
        _within("file_bytes", self.file_bytes, 1, MAX_FILE_BYTES)
        _within("open_files", self.open_files, 16, 65536)

    def to_json(self) -> dict[str, float | int]:
        return {
            "timeout_s": self.timeout_s,
            "max_output_bytes": self.max_output_bytes,
            "cpu_s": self.cpu_s,
            "memory_bytes": self.memory_bytes,
            "processes": self.processes,
            "file_bytes": self.file_bytes,
            "open_files": self.open_files,
        }

    @classmethod
    def from_json(cls, data: object) -> RunLimits:
        if not isinstance(data, dict):
            raise BadRequestError("limits must be an object")
        given = cast("dict[str, object]", data)
        names = set(cls().to_json())
        if set(given) - names:
            raise BadRequestError("limits has a field that is not known")
        for name, value in given.items():
            _number(name, value)
        return cls(**cast("dict[str, Any]", given))


def _number(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise BadRequestError(f"{name} must be a number")


def _within(name: str, value: float, low: float, high: float) -> None:
    _number(name, value)
    if not low <= value <= high:
        raise BadRequestError(f"{name} must be between {low:g} and {high:g}")


@dataclass(frozen=True)
class RunRequest:
    """One program and its arguments. `argv[0]` is a program name, looked up in the runner's own
    fixed search path, or an absolute path. `env` is added to an otherwise empty environment."""

    argv: tuple[str, ...]
    limits: RunLimits = field(default_factory=RunLimits)
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    stdin: bytes = b""
    # Only for the Docker runner (the local runner ignores them): the image to run in, by digest,
    # the CPUs it may use and the network it joins ("bridge" or "none").
    image: str | None = None
    cpus: float = 1.0
    network: str = "bridge"

    def __post_init__(self) -> None:
        if not self.argv:
            raise BadRequestError("there is nothing to run")
        if len(self.argv) > MAX_ARGUMENTS:
            raise BadRequestError("too many arguments")
        total = 0
        for argument in self.argv:
            if "\0" in argument:
                raise BadRequestError("an argument has a NUL byte")
            size = len(argument.encode())
            if size > MAX_ARGUMENT_BYTES:
                raise BadRequestError("one argument is too long")
            total += size
        if total > MAX_TOTAL_BYTES:
            raise BadRequestError("the command line is too long")
        if not self.argv[0]:
            raise BadRequestError("the program name is empty")
        if len(self.stdin) > MAX_STDIN_BYTES:
            raise BadRequestError("the input is too long")
        check_env(self.env)
        if self.image is not None and not (split_reference(self.image) or is_image_id(self.image)):
            raise BadRequestError("the image must be a reference by digest")
        _within("cpus", self.cpus, 0.05, 64)
        if self.network not in ("bridge", "none"):
            raise BadRequestError("the network must be bridge or none")


def check_env(env: Mapping[str, str]) -> None:
    if len(env) > MAX_ENV_VARIABLES:
        raise BadRequestError("too many environment variables")
    for name, value in env.items():
        if not _ENV_NAME.fullmatch(name):
            raise BadRequestError("an environment variable name is not valid")
        if name in _REFUSED_ENV or name.startswith(_REFUSED_ENV_PREFIXES):
            raise BadRequestError(f"{name} may not be set")
        if "\0" in value or len(value.encode()) > MAX_ENV_VALUE_BYTES:
            raise BadRequestError(f"the value of {name} is not valid")


@dataclass(frozen=True)
class RunResult:
    """How a run went. `exit_code` is None when a signal ended it (`signal` says which), `timed_out`
    and `truncated` say why the runner stopped it, and `stdout` and `stderr` are exactly what the
    program wrote, up to `limits.max_output_bytes` between them."""

    argv: tuple[str, ...]
    executable: str
    exit_code: int | None
    signal: int | None
    timed_out: bool
    truncated: bool
    duration_s: float
    stdout: bytes
    stderr: bytes
    runner: str

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.truncated


class Runner(Protocol):
    """Where a validated tool call is executed. The Docker runner has the same shape."""

    name: str

    async def run(self, request: RunRequest) -> RunResult: ...
