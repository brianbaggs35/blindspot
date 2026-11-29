"""The local runner: what the API uses to run a tool inside the container.

It sends the request to the launcher and returns the result. `LocalRunner` also runs on a
`Sandbox` directly (tests, development, and the launcher's own self-test), because both have the
same `run`.
"""

import asyncio
from typing import Protocol

from app.tools.runner import protocol
from app.tools.runner.model import RunnerError, RunRequest, RunResult


class Backend(Protocol):
    async def run(self, request: RunRequest) -> RunResult: ...


class LauncherClient:
    """Talks to the launcher on its unix socket."""

    def __init__(self, path: str) -> None:
        self.path = path

    async def run(self, request: RunRequest) -> RunResult:
        wait = (
            request.limits.timeout_s + 30
        )  # the launcher stops a run itself; this only guards a hang
        try:
            async with asyncio.timeout(wait):
                reader, writer = await asyncio.open_unix_connection(
                    self.path, limit=protocol.MAX_ANSWER_BYTES
                )
                try:
                    writer.write(protocol.frame(protocol.encode_request(request)))
                    await writer.drain()
                    header = await reader.readexactly(protocol.HEADER_SIZE)
                    size = protocol.frame_size(header, protocol.MAX_ANSWER_BYTES)
                    body = await reader.readexactly(size)
                finally:
                    writer.close()
        except (OSError, asyncio.IncompleteReadError) as error:  # a timeout is an OSError too
            raise RunnerError("the tool launcher did not answer") from error
        return protocol.decode_answer(body)


class LocalRunner:
    """Runs a validated tool call as an unprivileged process in this container."""

    name = "local"

    def __init__(self, backend: Backend) -> None:
        self._backend = backend

    @classmethod
    def at(cls, socket_path: str) -> LocalRunner:
        return cls(LauncherClient(socket_path))

    async def run(self, request: RunRequest) -> RunResult:
        return await self._backend.run(request)


def build_runner(socket_path: str) -> LocalRunner | None:
    """The runner for this installation, or None when no launcher is set up (outside the
    container); then nothing can run a tool, and the missions API says so."""
    return LocalRunner.at(socket_path) if socket_path else None
