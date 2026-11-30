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

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import TracebackType
from typing import Final, Self
from urllib.parse import urljoin

import httpx2

from app.ai.netguard import Resolver, system_resolver
from app.pentests.scope import CompiledScope
from app.tools.analyzers.fetch import MAX_BODY, Fetched, FetchError
from app.tools.guard import check_url

MAX_REDIRECTS: Final = 5
MAX_CAPTURES: Final = 200
TIMEOUT_S: Final = 15.0
USER_AGENT: Final = "Blindspot/0.0 (security test; https://github.com/brianbaggs35/blindspot)"
REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
# What a capture never holds: the value of a credential.
_SECRET_HEADERS: Final = frozenset({"authorization", "proxy-authorization", "cookie", "set-cookie"})
_LINE_BREAKS = re.compile(r"[\r\n]")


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
    ) -> None:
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

    async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
        """The page at `url`, after following redirects that stay in scope."""
        method = self.scope.allows_method("GET")
        if not method.allowed:
            raise FetchError(method.reason)
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            decision = await check_url(self.scope, current, self.resolver)
            if not decision.allowed:
                raise FetchError(f"Not sent: {decision.reason}")
            fetched, location = await self._once(current, headers)
            if location is None:
                return fetched
            current = urljoin(current, location)
        raise FetchError(f"More than {MAX_REDIRECTS} redirects")

    async def _once(
        self, url: str, headers: Mapping[str, str] | None
    ) -> tuple[Fetched, str | None]:
        try:
            async with self.client.stream("GET", url, headers=dict(headers or {})) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk[: self.max_body - len(body)]
                    if len(body) >= self.max_body:
                        break
                cut = len(body) >= self.max_body
                self._keep(url, response, bytes(body), truncated=cut)
                pairs = tuple(
                    (k.decode("latin-1"), v.decode("latin-1")) for k, v in response.headers.raw
                )
                fetched = Fetched(str(response.url), response.status_code, pairs, bytes(body))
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
