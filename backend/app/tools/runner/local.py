"""The local runner: what the API uses to run a tool inside the container.

It sends the request to the launcher and returns the result. `LocalRunner` also runs on a
`Sandbox` directly (tests, development, and the launcher's own self-test), because both have the
same `run`.
"""

import asyncio
from typing import Any, Protocol

from app.tools.runner import protocol
from app.tools.runner.model import RunnerError, RunRequest, RunResult


class Backend(Protocol):
    async def run(self, request: RunRequest) -> RunResult: ...

    async def kill_all(self) -> int: ...


class LauncherClient:
    """Talks to the launcher on its unix socket."""

    def __init__(self, path: str) -> None:
        self.path = path

    async def run(self, request: RunRequest) -> RunResult:
        # The launcher stops a run itself; the extra time only guards a hang.
        body = await self._ask(protocol.encode_request(request), request.limits.timeout_s + 30)
        return protocol.decode_answer(body)

    async def kill_all(self) -> int:
        """Stop every run that is going; how many were stopped."""
        return protocol.decode_killed(await self._ask(protocol.encode_kill_all(), 30))

    async def _ask(self, document: dict[str, Any], wait: float) -> bytes:
        try:
            async with asyncio.timeout(wait):
                reader, writer = await asyncio.open_unix_connection(
                    self.path, limit=protocol.MAX_ANSWER_BYTES
                )
                try:
                    writer.write(protocol.frame(document))
                    await writer.drain()
                    header = await reader.readexactly(protocol.HEADER_SIZE)
                    size = protocol.frame_size(header, protocol.MAX_ANSWER_BYTES)
                    return await reader.readexactly(size)
                finally:
                    writer.close()
        except (OSError, asyncio.IncompleteReadError) as error:  # a timeout is an OSError too
            raise RunnerError("the tool launcher did not answer") from error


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

    async def kill_all(self) -> int:
        """Stop every tool that is running now (the kill switch). How many were stopped."""
        return await self._backend.kill_all()


def build_runner(socket_path: str) -> LocalRunner | None:
    """The runner for this installation, or None when no launcher is set up (outside the
    container); then nothing can run a tool, and the missions API says so."""
    return LocalRunner.at(socket_path) if socket_path else None
