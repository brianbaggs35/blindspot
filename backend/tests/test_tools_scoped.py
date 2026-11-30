"""The scoped HTTP client: the scope guard sees every request and every redirect."""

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
