"""The Docker Engine API, as little of it as tools need, and only through the allow-list.

`DockerEngine` wraps an HTTP client that talks to the Engine over a unix socket (or to a socket
proxy over TCP). Every request is checked by `policy` before it is sent, so nothing else in the
application can reach a Docker call that is not listed there.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any, cast
from urllib.parse import quote

import httpx2

from app.tools.docker import policy
from app.tools.docker.lock import DIGEST, ImagesLock

API_VERSION = "v1.45"  # Engine 26 (2024); newer engines still answer it
FRAME = 8  # the header of one chunk of a container's output
DEFAULT_TIMEOUT = httpx2.Timeout(30.0, connect=5.0)
QUICK = httpx2.Timeout(5.0)

JsonObject = dict[str, Any]
UNREACHABLE = "Docker could not be reached."


class DockerError(Exception):
    """Docker refused, failed, or could not be reached. `status` is the HTTP status (0 when there
    was no answer) and `message` is Docker's own words or ours; neither holds a secret."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def message_of(body: bytes) -> str:
    try:
        document = json.loads(body)
    except ValueError:
        return body[:200].decode("utf-8", "replace")
    found = cast("JsonObject", document).get("message") if isinstance(document, dict) else None
    return found if isinstance(found, str) else "Docker gave no reason."


def address_of(host: str) -> tuple[str | None, str]:
    """The unix socket to connect through, if it is one, and the base URL for a Docker address."""
    if host.startswith("unix://"):
        return host.removeprefix("unix://"), "http://docker"
    if host.startswith("tcp://"):
        # Docker's API is plain HTTP, to a private proxy address.
        return None, "http://" + host.removeprefix("tcp://")  # NOSONAR
    raise ValueError("The Docker address must start with unix:// or tcp://.")


class DockerEngine:
    """Calls the Docker Engine. The client's base URL is the engine (`http://docker` over a unix
    socket); the lock and the allow-list decide which images may be pulled and run."""

    def __init__(
        self,
        client: httpx2.AsyncClient,
        lock: ImagesLock,
        allow_list: frozenset[str] = frozenset(),
    ) -> None:
        self._client = client
        self.lock = lock
        self.allow_list = allow_list

    async def aclose(self) -> None:
        await self._client.aclose()

    def _build(
        self,
        method: str,
        path: str,
        query: Mapping[str, str],
        body: object | None,
        timeout: httpx2.Timeout | None = DEFAULT_TIMEOUT,
    ) -> httpx2.Request:
        policy.check_call(method, path, query)
        if path == "/images/create":
            policy.check_pull(query, self.lock, self.allow_list)
        if path == "/containers/create":
            policy.check_container(cast("Mapping[str, Any]", body), self.lock, self.allow_list)
        return self._client.build_request(
            method,
            f"/{API_VERSION}{path}",
            params=dict(query),
            json=cast("JsonObject", body) if isinstance(body, dict) else None,
            content=body if isinstance(body, bytes) else None,
            timeout=timeout,
        )

    async def send(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, str] | None = None,
        body: object | None = None,
        limit: httpx2.Timeout | None = DEFAULT_TIMEOUT,
    ) -> httpx2.Response:
        request = self._build(method, path, query or {}, body, limit)
        try:
            answer = await self._client.send(request)
        except httpx2.HTTPError:
            raise DockerError(0, UNREACHABLE) from None
        if answer.status_code >= 400:
            raise DockerError(answer.status_code, message_of(answer.content))
        return answer

    async def ping(self) -> bool:
        """Whether Docker answers."""
        try:
            return (await self.send("GET", "/_ping", limit=QUICK)).text.strip() == "OK"
        except DockerError:
            return False

    async def version(self) -> dict[str, Any]:
        """The engine's version document."""
        return cast("JsonObject", (await self.send("GET", "/version", limit=QUICK)).json())

    async def image_info(self, reference: str) -> dict[str, Any] | None:
        """What Docker knows about an image it has, or None when it does not have it."""
        try:
            answer = await self.send("GET", f"/images/{quote(reference, safe='@:')}/json")
        except DockerError as error:
            if error.status == 404:
                return None
            raise
        return cast("JsonObject", answer.json())

    async def has_image(self, reference: str) -> bool:
        """Whether Docker already has the image."""
        return await self.image_info(reference) is not None

    async def repo_digests(self, reference: str) -> list[str]:
        """The `repository@digest` names Docker knows the image by."""
        found = await self.image_info(reference)
        digests = found.get("RepoDigests") if found else None
        return [one for one in cast("list[object]", digests or []) if isinstance(one, str)]

    async def registry_digest(self, reference: str) -> str:
        """The digest the registry has for a name now. Docker asks the registry; nothing is
        downloaded."""
        answer = await self.send("GET", f"/distribution/{quote(reference, safe='@:')}/json")
        document = cast("JsonObject", answer.json())
        descriptor = document.get("Descriptor")
        digest = cast("JsonObject", descriptor).get("digest") if descriptor else None
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
            raise DockerError(answer.status_code, "The registry did not give a digest.")
        return digest

    async def pull_events(self, reference: str) -> AsyncIterator[dict[str, Any]]:
        """The events of pulling an image by its digest. Docker answers 200 and reports a failure
        inside the stream, so an `error` event is raised here."""
        request = self._build("POST", "/images/create", {"fromImage": reference}, None, None)
        try:
            answer = await self._client.send(request, stream=True)
        except httpx2.HTTPError:
            raise DockerError(0, UNREACHABLE) from None
        try:
            if answer.status_code >= 400:
                raise DockerError(answer.status_code, message_of(await answer.aread()))
            async for line in answer.aiter_lines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    raise DockerError(
                        answer.status_code, "Docker's progress was not readable."
                    ) from None
                if not isinstance(event, dict):
                    continue
                found = cast("JsonObject", event)
                if isinstance(found.get("error"), str):
                    raise DockerError(answer.status_code, cast("str", found["error"]))
                yield found
        except httpx2.HTTPError:
            raise DockerError(0, "The connection to Docker broke during the pull.") from None
        finally:
            await answer.aclose()

    async def load_image(self, archive: bytes) -> None:
        """Import a `docker save` archive. The caller has checked it against the lock file."""
        await self.send("POST", "/images/load", query={"quiet": "1"}, body=archive)

    async def create(self, spec: Mapping[str, Any], name: str) -> str:
        """Create a container from a checked spec; its id."""
        answer = await self.send("POST", "/containers/create", query={"name": name}, body=spec)
        container = cast("JsonObject", answer.json()).get("Id")
        if not isinstance(container, str):
            raise DockerError(answer.status_code, "Docker did not say which container it made.")
        return container

    async def start(self, container: str) -> None:
        await self.send("POST", f"/containers/{container}/start")

    async def wait(self, container: str) -> int:
        """Block until the container stops; its exit code."""
        answer = await self.send(
            "POST",
            f"/containers/{container}/wait",
            query={"condition": "not-running"},
            limit=None,
        )
        code = cast("JsonObject", answer.json()).get("StatusCode")
        if isinstance(code, bool) or not isinstance(code, int):
            raise DockerError(answer.status_code, "Docker did not say how the container ended.")
        return code

    async def kill(self, container: str) -> None:
        """Stop the container at once. One that already stopped is not an error."""
        try:
            await self.send("POST", f"/containers/{container}/kill", query={"signal": "SIGKILL"})
        except DockerError as error:
            if error.status not in (404, 409):  # gone, or not running any more
                raise

    async def remove(self, container: str) -> None:
        """Remove the container and its anonymous volumes. One that is gone is not an error."""
        try:
            await self.send("DELETE", f"/containers/{container}", query={"force": "1", "v": "1"})
        except DockerError as error:
            if error.status != 404:
                raise

    async def follow_logs(
        self, container: str, take: Callable[[bytes, bytes], Awaitable[None] | None]
    ) -> None:
        """Read the container's output as it is written, until it ends. `take(stdout, stderr)`
        gets each piece; exactly one of the two is not empty."""
        request = self._build(
            "GET",
            f"/containers/{container}/logs",
            {"stdout": "1", "stderr": "1", "follow": "1"},
            None,
            None,
        )
        try:
            answer = await self._client.send(request, stream=True)
        except httpx2.HTTPError:
            raise DockerError(0, UNREACHABLE) from None
        try:
            if answer.status_code >= 400:
                raise DockerError(answer.status_code, message_of(await answer.aread()))
            frames = Demux()
            async for chunk in answer.aiter_bytes():
                for out, err in frames.feed(chunk):
                    result = take(out, err)
                    if result is not None:
                        await result
        except httpx2.HTTPError:
            raise DockerError(
                0, "The connection to Docker broke while reading the output."
            ) from None
        finally:
            await answer.aclose()


class Demux:
    """Splits Docker's multiplexed output into standard output and standard error. Each piece has
    an 8-byte header: the stream (1 or 2), three zeros and a 4-byte length."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, chunk: bytes) -> list[tuple[bytes, bytes]]:
        """The complete frames the bytes so far hold, as (stdout, stderr) pairs."""
        self._buffer += chunk
        frames: list[tuple[bytes, bytes]] = []
        while len(self._buffer) >= FRAME:
            stream = self._buffer[0]
            size = int.from_bytes(self._buffer[4:8], "big")
            if len(self._buffer) < FRAME + size:
                break
            payload = bytes(self._buffer[FRAME : FRAME + size])
            del self._buffer[: FRAME + size]
            frames.append((payload, b"") if stream != 2 else (b"", payload))
        return frames
