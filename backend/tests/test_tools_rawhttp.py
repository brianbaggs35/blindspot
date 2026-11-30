"""b.http: one page described, with the exchange as evidence."""

import httpx2

from app.pentests.scope import CompiledScope
from app.tools.analyzers import HANDLERS, Fetched, rawhttp
from app.tools.analyzers.scoped import ScopedFetcher

PAGE = "<html><head><title>\n  Shop  home </title></head>\n<body>hello world</body></html>"


async def lookup(host: str, port: int) -> list[str]:
    assert host
    assert port
    return ["93.184.216.34"]


async def test_a_page_is_described_with_the_exchange_that_was_sent() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET"
        return httpx2.Response(
            200, headers={"Server": "nginx", "Content-Type": "text/html"}, content=PAGE.encode()
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    async with ScopedFetcher(
        CompiledScope.compile(("shop.example.com",)), client=client, resolver=lookup
    ) as fetcher:
        result = await rawhttp.run({"url": "https://shop.example.com/"}, fetcher)
    [shown] = result.http
    assert (shown.status, shown.title, shown.server) == (200, "Shop home", "nginx")
    assert (shown.words, shown.lines, shown.length) == (6, 3, len(PAGE))
    [exchange] = result.issues
    assert exchange.evidence is not None
    assert exchange.evidence.startswith("GET / HTTP/1.1")
    assert "sent and received" in str(exchange.detail)


async def test_any_other_fetcher_gives_what_was_received() -> None:
    class Plain:
        async def get(self, url: str, headers: object = None) -> Fetched:
            assert headers is None
            return Fetched(url, 302, (("Location", "/next"),), b"")

    result = await rawhttp.run({"url": "https://shop.example.com/"}, Plain())
    [shown] = result.http
    assert (shown.redirect, shown.title, shown.lines, shown.words) == ("/next", None, 0, 0)
    [exchange] = result.issues
    assert exchange.evidence is not None
    assert exchange.evidence.startswith("HTTP 302\r\nLocation: /next")
    assert "as received" in str(exchange.detail).lower()


def test_an_odd_status_is_left_out_of_the_result() -> None:
    assert rawhttp.describe(Fetched("https://a.example/", 99)).status is None
    assert HANDLERS["rawhttp"] is rawhttp.run
