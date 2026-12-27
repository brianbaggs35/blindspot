"""A fake Docker Engine for the tests: an HTTP handler that remembers what it was asked."""

import asyncio
import json
import re
import struct
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2

from app.tools.docker.engine import DockerEngine
from app.tools.docker.lock import ImagesLock, LockedImage

DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
REPOSITORY = "blindspot/tools-recon"
REF = f"ghcr.io/{REPOSITORY}@{DIGEST}"
LOCK = ImagesLock(
    version="test",
    registries=frozenset({"ghcr.io"}),
    images=(
        LockedImage(
            id="recon",
            registry="ghcr.io",
            repository=REPOSITORY,
            digest=DIGEST,
            archive_sha256="c" * 64,
        ),
    ),
)
ContainerHandler = Callable[[httpx2.Request], Awaitable[httpx2.Response | None]]


def frames(*pieces: tuple[int, bytes]) -> bytes:
    """Docker's multiplexed output: each piece has the stream (1 out, 2 err) and its length."""
    return b"".join(struct.pack(">BxxxI", stream, len(data)) + data for stream, data in pieces)


def ndjson(*events: dict[str, Any]) -> bytes:
    return b"\n".join(json.dumps(one).encode() for one in events) + b"\n"


class FakeDocker:
    """The parts of the Engine API that Blindspot uses. Set the attributes to script a case."""

    def __init__(self) -> None:
        self.images: dict[str, list[Any]] = {}
        # What else is said about an image, such as its id and size, and the digest a registry
        # has for a name.
        self.info: dict[str, dict[str, Any]] = {}
        self.registry: dict[str, Any] = {}
        self.calls: list[tuple[str, str]] = []
        self.created: list[dict[str, Any]] = []
        self.removed: list[str] = []
        self.killed: list[str] = []
        self.started: list[str] = []
        self.loaded: list[bytes] = []
        self.pull_script: list[bytes] = [
            ndjson(
                {"status": "Pulling from x", "id": "latest"},
                {
                    "status": "Downloading",
                    "id": "l1",
                    "progressDetail": {"current": 5, "total": 10},
                },
                {"status": "Pull complete", "id": "l1"},
            )
        ]
        self.pull_status = 200
        self.exit_code = 0
        self.output = frames((1, b"hello\n"), (2, b"warn\n"))
        self.hang = False
        self.wait_body: dict[str, Any] | None = None
        self.create_body: dict[str, Any] | None = None
        self.fail: dict[str, tuple[int, str]] = {}
        self._stopped = asyncio.Event()

    def engine(self, lock: ImagesLock = LOCK) -> DockerEngine:
        client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(self.handle), base_url="http://docker"
        )
        return DockerEngine(client, lock)

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        route = re.sub(r"^/v[0-9.]+", "", request.url.path)
        self.calls.append((request.method, route))
        for suffix, (status, message) in self.fail.items():
            if route.endswith(suffix):
                return httpx2.Response(status, json={"message": message})
        return await self._route(request, route)

    async def _route(  # noqa: PLR0911 - one branch per Engine route
        self, request: httpx2.Request, route: str
    ) -> httpx2.Response:
        if route == "/_ping":
            return httpx2.Response(200, text="OK")
        if route == "/version":
            return httpx2.Response(200, json={"Version": "27.0.0", "ApiVersion": "1.46"})
        if route.startswith("/images/") and route.endswith("/json"):
            name = route.removeprefix("/images/").removesuffix("/json")
            return self._inspect(name)
        if route.startswith("/distribution/") and route.endswith("/json"):
            return self._distribution(route.removeprefix("/distribution/").removesuffix("/json"))
        if route == "/images/create":
            return self.pull_by_digest(request)
        if route == "/images/load":
            self.loaded.append(request.content)
            return httpx2.Response(200, text="{}")
        return await self._container(request, route)

    def _distribution(self, name: str) -> httpx2.Response:
        name = name.replace("%2F", "/")
        if name not in self.registry:
            return httpx2.Response(404, json={"message": "manifest unknown"})
        return httpx2.Response(200, json={"Descriptor": {"digest": self.registry[name]}})

    def _inspect(self, name: str) -> httpx2.Response:
        name = name.replace("%2F", "/").replace("%40", "@").replace("%3A", ":")
        if name not in self.images:
            return httpx2.Response(404, json={"message": "No such image"})
        found = {"RepoDigests": self.images[name], **self.info.get(name, {})}
        return httpx2.Response(200, json=found)

    def pull_by_digest(self, request: httpx2.Request) -> httpx2.Response:
        reference = request.url.params["fromImage"]
        if self.pull_status != 200:
            return httpx2.Response(self.pull_status, json={"message": "pull failed"})
        script = self.pull_script.pop(0) if len(self.pull_script) > 1 else self.pull_script[0]
        if b'"error"' not in script:
            self.images[reference] = [reference]
        return httpx2.Response(200, content=script)

    async def _container(  # noqa: PLR0911 - one branch per Engine route
        self, request: httpx2.Request, route: str
    ) -> httpx2.Response:
        if route == "/containers/create":
            self.created.append(json.loads(request.content))
            return httpx2.Response(201, json=self.create_body or {"Id": "c0ffee"})
        if route.endswith("/start"):
            self.started.append(route.split("/")[2])
            return httpx2.Response(204)
        if route.endswith("/wait"):
            if self.hang:
                await self._stopped.wait()
                return httpx2.Response(200, json={"StatusCode": 137})
            return httpx2.Response(200, json=self.wait_body or {"StatusCode": self.exit_code})
        if route.endswith("/kill"):
            self.killed.append(route.split("/")[2])
            self._stopped.set()
            return httpx2.Response(204)
        if route.endswith("/logs"):
            return httpx2.Response(200, content=self.output)
        if request.method == "DELETE":
            self.removed.append(route.split("/")[2])
            return httpx2.Response(204)
        return httpx2.Response(404, json={"message": "not handled by the fake"})
