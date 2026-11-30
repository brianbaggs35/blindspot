"""The scoped HTTP client: the `Fetcher` the built-in tools are given in a pentest.

Every request, and every redirect it is sent to, is judged by the scope guard before it is sent,
so a tool cannot reach anything the pentest does not allow. Redirects are followed here, one at
a time, never by the HTTP library. A body is read only up to a limit. HTTP/1.1 and HTTP/2 are
both spoken (the server picks). What was sent and received is kept as raw text for evidence, with
the values of credentials left out.

The guard looks a name up and the library looks it up again to connect, so a name that changes
its answer between the two could be reached. The pentest scope lists, and the guard's refusal of
loopback, link-local and metadata addresses, are the second line.
"""

import asyncio
import re
import ssl
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import TracebackType
from typing import Final, Self
from urllib.parse import urljoin, urlsplit

import httpx2

from app.ai.netguard import Resolver, system_resolver
from app.pentests.scope import CompiledScope
from app.tools.analyzers.fetch import MAX_BODY, Exchange, Fetched, FetchError
from app.tools.guard import check_url

MAX_REDIRECTS: Final = 5
MAX_CAPTURES: Final = 200
TIMEOUT_S: Final = 15.0
USER_AGENT: Final = "Blindspot/0.0 (security test; https://github.com/brianbaggs35/blindspot)"
REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
# What a capture never holds: the value of a credential.
_SECRET_HEADERS: Final = frozenset({"authorization", "proxy-authorization", "cookie", "set-cookie"})
_LINE_BREAKS = re.compile(r"[\r\n]")


Opener = Callable[..., Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


@dataclass(frozen=True)
class Capture:
    """One request and its answer, as the text of an HTTP message."""

    url: str
    http_version: str
    request: str
    response: str
    truncated: bool


def _lines(pairs: list[tuple[str, str]]) -> list[str]:
    return [
        f"{name}: {'[hidden]' if name.lower() in _SECRET_HEADERS else _LINE_BREAKS.sub(' ', value)}"
        for name, value in pairs
    ]


def raw_request(request: httpx2.Request) -> str:
    """The request as HTTP text, without the values of credentials."""
    target = request.url.raw_path.decode("ascii", errors="replace")
    head = [f"{request.method} {target} HTTP/1.1"]
    pairs = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in request.headers.raw]
    return "\r\n".join([*head, *_lines(pairs)]) + "\r\n\r\n"


def raw_response(response: httpx2.Response, body: bytes) -> str:
    """The response as HTTP text: status line, headers (credentials hidden) and a preview of the
    body."""
    head = [f"{response.http_version} {response.status_code} {response.reason_phrase}"]
    pairs = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in response.headers.raw]
    preview = body[:2048].decode("utf-8", errors="replace")
    return "\r\n".join([*head, *_lines(pairs)]) + "\r\n\r\n" + preview


def _tls_context(*, verify: bool) -> ssl.SSLContext:
    """A client context. A pentest may be told to test a server whose certificate is not trusted
    (a self-signed test system), which is the one reason to skip the check."""
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname = False  # NOSONAR: the person chose to test an untrusted server
        context.verify_mode = ssl.CERT_NONE  # NOSONAR: same
    return context


async def _read(reader: asyncio.StreamReader, wait: float, limit: int) -> tuple[bytes, bool]:
    """Bytes until the server closes, `limit` is reached or `wait` seconds pass."""
    data = bytearray()
    try:
        async with asyncio.timeout(wait):
            while len(data) < limit:
                chunk = await reader.read(limit - len(data))
                if not chunk:
                    return bytes(data), False
                data += chunk
    except TimeoutError:
        return bytes(data), True
    return bytes(data), False


class ScopedFetcher:
    """Sends GET requests that the scope allows. Use it as an async context manager, or call
    `aclose`. `client` is for tests, which hand it a mock transport."""

    def __init__(
        self,
        scope: CompiledScope,
        *,
        client: httpx2.AsyncClient | None = None,
        resolver: Resolver = system_resolver,
        verify_tls: bool = True,
        max_body: int = MAX_BODY,
        opener: Opener = asyncio.open_connection,
    ) -> None:
        self.opener = opener
        self.verify_tls = verify_tls
        self.scope = scope
        self.resolver = resolver
        self.max_body = max_body
        self.captures: list[Capture] = []
        self.client = client or httpx2.AsyncClient(
            http2=True,
            follow_redirects=False,
            trust_env=False,
            verify=verify_tls,
            timeout=TIMEOUT_S,
            headers={"User-Agent": USER_AGENT},
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self.client.aclose()

    async def allows(self, url: str) -> bool:
        """Whether the scope lets a request to `url` be sent (for a browser that sends its own)."""
        return (await check_url(self.scope, url, self.resolver)).allowed

    async def exchange(
        self, url: str, payload: bytes, *, wait: float = 5.0, limit: int = 65536
    ) -> Exchange:
        """Send raw bytes on a new connection to the host of `url` and read the answer, for up to
        `wait` seconds or `limit` bytes. The scope allows the address first. Nothing is followed."""
        decision = await check_url(self.scope, url, self.resolver)
        if not decision.allowed:
            raise FetchError(f"Not sent: {decision.reason}")
        parts = urlsplit(url)
        secure = parts.scheme == "https"
        context = _tls_context(verify=self.verify_tls)
        started = time.monotonic()
        try:
            reader, writer = await asyncio.wait_for(
                self.opener(
                    parts.hostname,
                    parts.port or (443 if secure else 80),
                    ssl=context if secure else None,
                ),
                TIMEOUT_S,
            )
        except (OSError, TimeoutError, ssl.SSLError) as error:
            raise FetchError(f"The connection failed ({type(error).__name__})") from None
        try:
            writer.write(payload)
            await writer.drain()
            data, timed_out = await _read(reader, wait, limit)
        except OSError as error:
            raise FetchError(f"The connection broke ({type(error).__name__})") from None
        finally:
            writer.close()
        return Exchange(data, time.monotonic() - started, timed_out)

    async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
        """The page at `url`, after following redirects that stay in scope."""
        return await self.request("GET", url, headers)

    async def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
    ) -> Fetched:
        """Send a request the scope allows. A GET follows redirects that stay in scope; any other
        method returns the redirect as the answer (a browser would send it again as a GET, which
        is not what a test of a POST wants to see)."""
        method = method.upper()
        allowed = self.scope.allows_method(method)
        if not allowed.allowed:
            raise FetchError(allowed.reason)
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            decision = await check_url(self.scope, current, self.resolver)
            if not decision.allowed:
                raise FetchError(f"Not sent: {decision.reason}")
            fetched, location = await self._once(method, current, headers, body)
            if location is None or method != "GET":
                return fetched
            current = urljoin(current, location)
        raise FetchError(f"More than {MAX_REDIRECTS} redirects")

    async def _once(
        self, method: str, url: str, headers: Mapping[str, str] | None, body: bytes | None
    ) -> tuple[Fetched, str | None]:
        try:
            async with self.client.stream(
                method, url, headers=dict(headers or {}), content=body
            ) as response:
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data += chunk[: self.max_body - len(data)]
                    if len(data) >= self.max_body:
                        break
                cut = len(data) >= self.max_body
                self._keep(url, response, bytes(data), truncated=cut)
                pairs = tuple(
                    (k.decode("latin-1"), v.decode("latin-1")) for k, v in response.headers.raw
                )
                fetched = Fetched(str(response.url), response.status_code, pairs, bytes(data))
        except httpx2.InvalidURL:
            raise FetchError("The address is not valid") from None
        except httpx2.TimeoutException:
            raise FetchError("The server did not answer in time") from None
        except httpx2.HTTPError as error:
            raise FetchError(f"The request failed ({type(error).__name__})") from None
        location = fetched.header("location")
        if fetched.status in REDIRECTS and location:
            return fetched, location
        return fetched, None

    def _keep(self, url: str, response: httpx2.Response, body: bytes, *, truncated: bool) -> None:
        if len(self.captures) < MAX_CAPTURES:
            self.captures.append(
                Capture(
                    url=url,
                    http_version=response.http_version,
                    request=raw_request(response.request),
                    response=raw_response(response, body),
                    truncated=truncated,
                )
            )
