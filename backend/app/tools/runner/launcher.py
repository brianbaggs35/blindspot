"""The launcher: the one process in the container that is allowed to start a tool as another user.

The API runs as an unprivileged user that cannot change user, and should not be able to. The
launcher runs as root with only the few capabilities it needs (change user, kill, own files),
listens on a unix socket that only the API's account can use, and does one thing: run a checked
request in the sandbox, always as the tools user and never as root. Everything in a request is
checked again here, because the other side of the socket is the less trusted one, and what a
request asks for is held to the launcher's ceilings.

    python -m app.tools.runner.launcher

Settings come from the environment: BLINDSPOT_TOOLS_SOCKET, BLINDSPOT_TOOLS_USER,
BLINDSPOT_TOOLS_CLIENT_USER (the only account that may ask) and BLINDSPOT_TOOLS_WORK.
"""

import asyncio
import contextlib
import os
import pwd
import signal
import socket
import struct
import sys
from pathlib import Path

from app.tools.runner import protocol
from app.tools.runner.model import RunLimits, RunnerError
from app.tools.runner.sandbox import Sandbox

DEFAULT_SOCKET = "/run/blindspot-tools/launcher.sock"
DEFAULT_USER = "blindspot-tools"
DEFAULT_CLIENT = "blindspot"
DEFAULT_WORK = "/run/blindspot-work"
CEILING = RunLimits(
    timeout_s=3600,
    max_output_bytes=64 * 1024 * 1024,
    cpu_s=7200,
    memory_bytes=8 * 1024**3,
    processes=1024,
    file_bytes=2 * 1024**3,
    open_files=8192,
)
READ_TIMEOUT_S = 10.0


def peer_uid(writer: asyncio.StreamWriter) -> int:
    """Who is on the other end of the socket, as the kernel knows it."""
    sock: socket.socket = writer.get_extra_info("socket")
    credentials = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return int(struct.unpack("3i", credentials)[1])


class Launcher:
    def __init__(self, sandbox: Sandbox, allowed_uids: frozenset[int]) -> None:
        self.sandbox = sandbox
        self.allowed_uids = allowed_uids

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await self._answer(reader, writer)
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if peer_uid(writer) not in self.allowed_uids:
            return
        try:
            async with asyncio.timeout(READ_TIMEOUT_S):
                header = await reader.readexactly(protocol.HEADER_SIZE)
                size = protocol.frame_size(header, protocol.MAX_REQUEST_BYTES)
                body = await reader.readexactly(size)
            if protocol.operation(body) == "kill_all":
                document = protocol.encode_killed(await self.sandbox.kill_all())
            else:
                request = protocol.decode_request(body)
                document = protocol.encode_result(await self.sandbox.run(request))
        except (RunnerError, ValueError) as error:
            document = protocol.encode_error(str(error))
        except TimeoutError, asyncio.IncompleteReadError, ConnectionError:
            return
        with contextlib.suppress(ConnectionError):
            writer.write(protocol.frame(document))
            await writer.drain()


def _prepare(path: str, group: int | None) -> None:
    directory = Path(path).parent
    directory.mkdir(parents=True, exist_ok=True)
    if group is not None:
        os.chown(directory, -1, group)
    directory.chmod(0o750)
    with contextlib.suppress(FileNotFoundError):
        Path(path).unlink()


async def serve(path: str, launcher: Launcher, *, group: int | None = None) -> None:
    """Listen on `path` until cancelled. The directory is private to the launcher and `group`; the
    socket is made inside it, so no one else can swap it for something else, and is given to
    `group` too (a directory's setgid bit cannot be relied on: without CAP_FSETID the kernel drops
    it)."""
    await asyncio.to_thread(_prepare, path, group)
    previous = os.umask(0o117)
    try:
        server = await asyncio.start_unix_server(launcher.handle, path=path)
    finally:
        os.umask(previous)
    if group is not None:
        await asyncio.to_thread(os.chown, path, -1, group)
    async with server:
        await server.serve_forever()


def build() -> tuple[str, Launcher, int]:
    """The launcher the environment asks for."""
    path = os.environ.get("BLINDSPOT_TOOLS_SOCKET", DEFAULT_SOCKET)
    user = os.environ.get("BLINDSPOT_TOOLS_USER", DEFAULT_USER)
    client = pwd.getpwnam(os.environ.get("BLINDSPOT_TOOLS_CLIENT_USER", DEFAULT_CLIENT))
    if pwd.getpwnam(user).pw_uid == 0:
        raise RunnerError("programs must not run as root")
    sandbox = Sandbox(
        user=user,
        work_root=os.environ.get("BLINDSPOT_TOOLS_WORK", DEFAULT_WORK),
        ceiling=CEILING,
    )
    return path, Launcher(sandbox, frozenset({client.pw_uid})), client.pw_gid


def main() -> int:
    try:
        path, launcher, group = build()
    except (RunnerError, KeyError) as error:
        print(f"launcher: {error}", file=sys.stderr)  # noqa: T201 - this is a service's log
        return 1
    loop = asyncio.new_event_loop()
    task = loop.create_task(serve(path, launcher, group=group))
    for name in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(name, task.cancel)
    try:
        loop.run_until_complete(task)
    except asyncio.CancelledError:
        pass
    finally:
        loop.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
