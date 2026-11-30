"""The scoped HTTP client: the scope guard sees every request and every redirect."""

import asyncio
import ssl
from collections.abc import Callable

import httpx2
import pytest

from app.pentests.scope import CompiledScope
from app.tools.analyzers.fetch import FetchError
from app.tools.analyzers.scoped import (
    MAX_CAPTURES,
    MAX_REDIRECTS,
    ScopedFetcher,
    raw_request,
)

SHOP = "93.184.216.34"
OTHER = "93.184.216.99"


async def lookup(host: str, port: int) -> list[str]:
    assert port
    return {"shop.example.com": [SHOP], "other.example.com": [OTHER]}[host]


Handler = Callable[[httpx2.Request], httpx2.Response]


def fetcher(handler: Handler, *, max_body: int = 1024) -> ScopedFetcher:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), follow_redirects=False)
    compiled = CompiledScope.compile(("shop.example.com",))
    return ScopedFetcher(compiled, client=client, resolver=lookup, max_body=max_body)


async def test_a_page_in_scope_is_fetched_and_kept_as_raw_text() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(
            200,
            headers=[("Set-Cookie", "sid=secret; Secure"), ("X-A", "1\r\nInjected: yes")],
            content=b"<html>hello</html>",
        )

    async with fetcher(handler) as client:
        page = await client.get("https://shop.example.com/a?b=1", {"Authorization": "Bearer abc"})
    assert (page.status, page.text()) == (200, "<html>hello</html>")
    assert page.header("set-cookie") == "sid=secret; Secure"
    [capture] = client.captures
    assert capture.request.startswith("GET /a?b=1 HTTP/1.1\r\n")
    assert "Authorization: [hidden]" in capture.request
    assert "abc" not in capture.request
    assert "Set-Cookie: [hidden]" in capture.response
    assert "secret" not in capture.response
    assert "Injected" not in capture.response.split("\r\n\r\n")[0].splitlines()
    assert capture.response.endswith("<html>hello</html>")
    assert not capture.truncated
    assert seen[0].headers["authorization"] == "Bearer abc"


async def test_a_page_out_of_scope_is_never_sent() -> None:
    calls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(str(request.url))
        return httpx2.Response(200)

    async with fetcher(handler) as client:
        with pytest.raises(FetchError, match="Not sent"):
            await client.get("https://other.example.com/")
        with pytest.raises(FetchError, match="Not sent"):
            await client.get("ftp://shop.example.com/")
    assert calls == []


async def test_a_method_the_pentest_does_not_allow_is_refused() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    scope = CompiledScope.compile(("shop.example.com",), methods=("POST",))
    async with ScopedFetcher(scope, client=client, resolver=lookup) as limited:
        with pytest.raises(FetchError, match="GET requests are not allowed"):
            await limited.get("https://shop.example.com/")


async def test_a_redirect_in_scope_is_followed_and_each_hop_is_kept() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/old":
            return httpx2.Response(302, headers={"Location": "/new"})
        return httpx2.Response(200, content=b"new")

    async with fetcher(handler) as client:
        page = await client.get("https://shop.example.com/old")
    assert (page.url, page.text()) == ("https://shop.example.com/new", "new")
    assert [capture.url for capture in client.captures] == [
        "https://shop.example.com/old",
        "https://shop.example.com/new",
    ]


async def test_a_redirect_out_of_scope_is_not_followed() -> None:
    calls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(str(request.url))
        return httpx2.Response(302, headers={"Location": "https://other.example.com/x"})

    async with fetcher(handler) as client:
        with pytest.raises(FetchError, match="Not sent"):
            await client.get("https://shop.example.com/")
    assert calls == ["https://shop.example.com/"]


async def test_a_loop_of_redirects_stops() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"Location": "/again"})

    async with fetcher(handler) as client:
        with pytest.raises(FetchError, match=f"More than {MAX_REDIRECTS} redirects"):
            await client.get("https://shop.example.com/")


async def test_a_redirect_without_a_place_to_go_is_the_answer() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302)

    async with fetcher(handler) as client:
        assert (await client.get("https://shop.example.com/")).status == 302


async def test_a_body_is_read_only_up_to_the_limit() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=b"x" * 5000)

    async with fetcher(handler, max_body=100) as client:
        page = await client.get("https://shop.example.com/")
    assert len(page.body) == 100
    assert client.captures[0].truncated


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (httpx2.ReadTimeout("slow"), "did not answer in time"),
        (httpx2.ConnectError("refused"), r"failed \(ConnectError\)"),
        (httpx2.InvalidURL("bad"), "not valid"),
    ],
)
async def test_a_failed_request_says_why_without_the_details(
    error: Exception, message: str
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error

    async with fetcher(handler) as client:
        with pytest.raises(FetchError, match=message):
            await client.get("https://shop.example.com/")


async def test_only_so_many_exchanges_are_kept() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200)

    async with fetcher(handler) as client:
        for _ in range(MAX_CAPTURES + 3):
            await client.get("https://shop.example.com/")
    assert len(client.captures) == MAX_CAPTURES


def test_a_fetcher_makes_its_own_client_with_http2_and_no_redirects() -> None:
    client = ScopedFetcher(CompiledScope.compile(("shop.example.com",)))
    assert not client.client.follow_redirects
    assert raw_request(httpx2.Request("GET", "https://a.example/")).startswith("GET / HTTP/1.1")


async def test_a_post_is_sent_with_its_body_and_a_redirect_is_the_answer() -> None:
    seen: list[tuple[str, bytes]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append((request.method, request.content))
        return httpx2.Response(302, headers={"Location": "/done"})

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    scope = CompiledScope.compile(("shop.example.com",), methods=("GET", "POST"))
    async with ScopedFetcher(scope, client=client, resolver=lookup) as sender:
        page = await sender.request("post", "https://shop.example.com/a", None, b"x=1")
        with pytest.raises(FetchError, match="PUT requests are not allowed"):
            await sender.request("PUT", "https://shop.example.com/a")
    assert (page.status, seen) == (302, [("POST", b"x=1")])


# ---- raw exchange


class Server:
    """A local server that answers each connection with `answer` (after `delay`) and notes what it
    was sent. The opener hands the fetcher a connection to it, whatever address was asked for."""

    def __init__(self, answer: bytes, delay: float = 0.0, *, close: bool = True) -> None:
        self.answer, self.delay, self.close = answer, delay, close
        self.received: list[bytes] = []
        self.asked: list[tuple[object, ...]] = []

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.received.append(await reader.read(4096))
        await asyncio.sleep(self.delay)
        writer.write(self.answer)
        await writer.drain()
        if self.close:
            writer.close()
        else:
            await asyncio.sleep(1)

    async def opener(
        self, host: str | None, port: int, *, ssl: object = None
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        self.asked.append((host, port, ssl))
        return await asyncio.open_connection(*self.address)

    async def __aenter__(self) -> Server:
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.address = self.server.sockets[0].getsockname()[:2]
        return self

    async def __aexit__(self, *_: object) -> None:
        self.server.close()
        await self.server.wait_closed()


def raw_fetcher(server: Server, *, verify_tls: bool = True) -> ScopedFetcher:
    compiled = CompiledScope.compile(("shop.example.com",))
    return ScopedFetcher(compiled, resolver=lookup, opener=server.opener, verify_tls=verify_tls)


async def test_raw_bytes_are_sent_and_the_answer_read() -> None:
    async with Server(b"HTTP/1.1 200 OK\r\n\r\nhi") as server:
        client = raw_fetcher(server)
        seen = await client.exchange("http://shop.example.com:8080/", b"GET / HTTP/1.1\r\n\r\n")
        await client.aclose()
    assert seen.data.endswith(b"hi")
    assert not seen.timed_out
    assert server.received == [b"GET / HTTP/1.1\r\n\r\n"]
    assert server.asked == [("shop.example.com", 8080, None)]


async def test_a_server_that_goes_quiet_is_a_timeout_with_what_it_sent() -> None:
    async with Server(b"partial", close=False) as server:
        client = raw_fetcher(server)
        seen = await client.exchange("http://shop.example.com/", b"x", wait=0.1)
        await client.aclose()
    assert (seen.data, seen.timed_out) == (b"partial", True)
    assert server.asked[0][1] == 80


async def test_the_read_stops_at_the_limit() -> None:
    async with Server(b"a" * 100) as server:
        client = raw_fetcher(server)
        seen = await client.exchange("http://shop.example.com/", b"x", limit=10)
        await client.aclose()
    assert seen.data == b"a" * 10


async def test_a_secure_connection_gets_a_context_that_may_skip_the_check_only_on_request() -> None:
    async with Server(b"ok") as server:
        strict, lax = raw_fetcher(server), raw_fetcher(server, verify_tls=False)
        for client in (strict, lax):
            await client.exchange("https://shop.example.com/", b"x")
            await client.aclose()
    first, second = (asked[2] for asked in server.asked)
    assert isinstance(first, ssl.SSLContext)
    assert first.verify_mode is ssl.CERT_REQUIRED
    assert isinstance(second, ssl.SSLContext)
    assert second.verify_mode is ssl.CERT_NONE


async def test_raw_bytes_are_not_sent_outside_the_scope() -> None:
    async with Server(b"") as server:
        client = raw_fetcher(server)
        with pytest.raises(FetchError, match="Not sent"):
            await client.exchange("http://other.example.com/", b"x")
        await client.aclose()
    assert server.received == []


async def test_a_connection_that_fails_is_reported() -> None:
    async def refuse(*_: object, **__: object) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        raise ConnectionRefusedError

    compiled = CompiledScope.compile(("shop.example.com",))
    client = ScopedFetcher(compiled, resolver=lookup, opener=refuse)
    with pytest.raises(FetchError, match="connection failed"):
        await client.exchange("http://shop.example.com/", b"x")
    await client.aclose()


async def test_a_connection_that_breaks_while_writing_is_reported() -> None:
    class Broken:
        def write(self, _data: bytes) -> None:
            raise BrokenPipeError

        def close(self) -> None:
            return None

    async def open_broken(
        *_: object, **__: object
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return asyncio.StreamReader(), Broken()  # type: ignore[return-value]

    compiled = CompiledScope.compile(("shop.example.com",))
    client = ScopedFetcher(compiled, resolver=lookup, opener=open_broken)
    with pytest.raises(FetchError, match="connection broke"):
        await client.exchange("http://shop.example.com/", b"x")
    await client.aclose()
