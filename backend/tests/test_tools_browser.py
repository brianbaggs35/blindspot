"""b.browser: findings from canned page loads, the driver against a pretend Playwright, and (where
a Chromium is installed) the real thing against a page on this machine."""

import http.server
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import get_settings
from app.pentests.scope import CompiledScope
from app.tools.analyzers import HANDLERS, Fetched, browser
from app.tools.analyzers.browser import (
    BrowserError,
    Observation,
    PlaywrightDriver,
    Seen,
    Sink,
    analyze,
    fill,
    run_with,
)
from app.tools.analyzers.scoped import ScopedFetcher

PAGE = "https://app.example.com/"


def seen_page(**changes: Any) -> Observation:
    return Observation(url=PAGE, final_url=PAGE, **changes)


def reasons(observation: Observation) -> list[str]:
    return [str(i.reference) for i in analyze(observation).issues]


def test_a_quiet_page_has_nothing_to_report() -> None:
    result = analyze(seen_page(requests=[Seen(PAGE, "GET", "document", 200)]))
    assert result.issues == []
    assert [(r.url, r.status, r.content_type, r.input) for r in result.http] == [
        (PAGE, 200, "document", "GET")
    ]


def test_text_from_the_address_that_reaches_a_sink_is_a_likely_dom_xss() -> None:
    observation = seen_page(
        sinks=[Sink("innerHTML", "<img src=x onerror=alert(1)>"), Sink("eval", "1+1")],
        location_hash="#<img src=x onerror=alert(1)>",
        location_search="?name=short&q=ab",
    )
    found = analyze(observation).issues
    assert [i.reference for i in found] == ["browser:dom-sink-from-url", "browser:dom-sinks"]
    assert found[0].severity.value == "medium"
    assert found[0].evidence is not None
    assert found[0].evidence.startswith("innerHTML <- ")
    assert found[1].evidence == "eval x1, innerHTML x1"


def test_a_value_in_the_query_counts_as_from_the_address() -> None:
    observation = seen_page(
        sinks=[Sink("document.write", "hello world")], location_search="?a=world"
    )
    assert reasons(observation) == ["browser:dom-sink-from-url", "browser:dom-sinks"]
    unrelated = seen_page(sinks=[Sink("document.write", "hello")], location_search="?a=world&b=")
    assert reasons(unrelated) == ["browser:dom-sinks"]


def test_credentials_in_web_storage_are_found() -> None:
    observation = seen_page(local_keys=["theme", "authToken"], session_keys=["jwt", "tab"])
    found = analyze(observation).issues
    assert [(i.title.split()[0], i.evidence) for i in found] == [
        ("localStorage", "authToken"),
        ("sessionStorage", "jwt"),
    ]
    assert reasons(seen_page(local_keys=["theme"])) == []


def test_live_connections_listeners_and_service_workers_are_listed() -> None:
    observation = seen_page(
        sockets=["ws://app.example.com/live", "wss://app.example.com/ok"],
        event_sources=["https://app.example.com/events"],
        message_listeners=2,
        service_workers=["https://app.example.com/sw.js"],
    )
    assert reasons(observation) == [
        "browser:ws-plain",
        "browser:live-connections",
        "browser:message-listener",
        "browser:service-worker",
    ]
    insecure_page = Observation(url="http://a.example/", sockets=["ws://a.example/x"])
    assert reasons(insecure_page) == ["browser:live-connections"]


def test_requests_to_other_sites_and_over_http_are_found() -> None:
    observation = seen_page(
        requests=[
            Seen(PAGE, "GET", "document"),
            Seen("http://app.example.com/old.js", "GET", "script"),
            Seen("https://cdn.example.net/lib.js", "GET", "script"),
        ],
        blocked=["https://tracker.example.org/p.gif"],
    )
    found = analyze(observation).issues
    assert [i.reference for i in found] == [
        "browser:mixed-content",
        "browser:third-parties",
        "browser:blocked",
    ]
    assert found[1].evidence == "cdn.example.net"
    plain = Observation(
        url="http://a.example/", requests=[Seen("http://a.example/x", "GET", "xhr")]
    )
    assert reasons(plain) == []


def test_the_pages_own_record_is_copied_into_the_observation() -> None:
    observation = Observation(url=PAGE)
    fill(
        observation,
        {
            "seen": {
                "sinks": [{"sink": "eval", "value": "x"}],
                "sockets": ["wss://a/"],
                "sources": ["https://a/e"],
                "listeners": 3,
            },
            "local": ["a"],
            "session": ["b"],
            "url": PAGE + "#x",
            "hash": "#x",
            "search": "?y=1",
        },
    )
    assert observation.sinks == [Sink("eval", "x")]
    assert (observation.sockets, observation.event_sources) == (["wss://a/"], ["https://a/e"])
    assert (observation.message_listeners, observation.local_keys, observation.session_keys) == (
        3,
        ["a"],
        ["b"],
    )
    assert (observation.final_url, observation.location_hash) == (PAGE + "#x", "#x")


# ---- the handler


class Driver:
    def __init__(self, observation: Observation | BrowserError) -> None:
        self.observation = observation

    async def observe(self, url: str, allow: browser.Allow) -> Observation:
        assert url == PAGE
        assert await allow(PAGE)
        if isinstance(self.observation, BrowserError):
            raise self.observation
        return self.observation


async def yes(address: str) -> bool:
    return bool(address)


async def test_a_page_load_is_judged() -> None:
    result = await run_with({"url": PAGE}, Driver(seen_page(message_listeners=1)), yes)
    assert [i.reference for i in result.issues] == ["browser:message-listener"]


async def test_a_missing_browser_is_said_not_raised() -> None:
    result = await run_with({"url": PAGE}, Driver(BrowserError("No browser.")), yes)
    assert (result.issues, result.warnings) == ([], ["No browser."])


async def lookup(host: str, port: int) -> list[str]:
    assert host
    assert port
    return ["93.184.216.34"]


async def test_the_handler_lets_the_browser_ask_only_for_what_the_scope_allows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str | None, list[bool]]] = []

    class Fake:
        def __init__(self, executable: str | None) -> None:
            self.executable = executable

        async def observe(self, url: str, allow: browser.Allow) -> Observation:
            asked.append(
                (
                    self.executable,
                    [await allow(PAGE), await allow("https://other.example.org/")],
                )
            )
            return seen_page()

    monkeypatch.setenv("BLINDSPOT_BROWSER_PATH", "/usr/bin/chromium")
    get_settings.cache_clear()
    monkeypatch.setattr(browser, "PlaywrightDriver", Fake)
    scoped = ScopedFetcher(CompiledScope.compile(("app.example.com",)), resolver=lookup)
    await browser.run({"url": PAGE}, scoped)
    await scoped.aclose()

    class Plain:
        async def get(self, url: str, headers: object = None) -> Fetched:
            raise AssertionError((url, headers))

    await browser.run({"url": PAGE}, Plain())
    assert asked == [("/usr/bin/chromium", [True, False]), ("/usr/bin/chromium", [False, False])]
    assert HANDLERS["browser"] is browser.run


# ---- the driver, against a pretend Playwright


class FakePage:
    def __init__(self, context: FakeContext) -> None:
        self.context = context
        self.handlers: dict[str, Any] = {}

    def on(self, event: str, handler: Any) -> None:
        self.handlers[event] = handler

    async def goto(self, url: str, wait_until: str, **limits: int) -> None:
        assert (wait_until, limits) == ("load", {"timeout": browser.NAVIGATION_TIMEOUT_MS})
        if self.context.fail:
            raise TimeoutError("slow")
        for address in (url, "https://tracker.example.org/p.gif"):
            request = SimpleNamespace(url=address, method="GET", resource_type="script")
            route = SimpleNamespace(
                continue_=self.context.record("continue", address),
                abort=self.context.record("abort", address),
            )
            await self.context.guard(route, request)
            self.handlers["request"](request)
        self.handlers["response"](SimpleNamespace(url=url, status=200))
        self.handlers["response"](SimpleNamespace(url="https://nowhere/", status=404))
        self.handlers["console"](SimpleNamespace(type="error", text="Refused by CSP"))

    async def wait_for_timeout(self, ms: int) -> None:
        assert ms == browser.SETTLE_MS

    async def evaluate(self, script: str) -> dict[str, Any]:
        assert script == browser.COLLECT_SCRIPT
        return {
            "seen": {"sinks": [], "sockets": [], "sources": [], "listeners": 1},
            "local": [],
            "session": [],
            "url": PAGE,
            "hash": "",
            "search": "",
        }

    async def title(self) -> str:
        return "  Home  "


class FakeContext:
    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.init_scripts: list[str] = []
        self.service_workers = [SimpleNamespace(url="https://app.example.com/sw.js")]
        self.log: list[tuple[str, str]] = []
        self.closed = False
        self.guard: Any = None

    def record(self, what: str, address: str) -> Any:
        async def done(*_: object) -> None:
            self.log.append((what, address))

        return done

    async def add_init_script(self, script: str) -> None:
        self.init_scripts.append(script)

    async def route(self, pattern: str, handler: Any) -> None:
        assert pattern == "**/*"
        self.guard = handler

    async def new_page(self) -> FakePage:
        return FakePage(self)

    async def cookies(self) -> list[dict[str, Any]]:
        return [{"name": "sid"}]

    async def close(self) -> None:
        self.closed = True


class FakeBrowser:
    def __init__(self, fail: bool) -> None:
        self.context = FakeContext(fail)
        self.closed = False

    async def new_context(self, ignore_https_errors: bool) -> FakeContext:
        self.ignore_https_errors = ignore_https_errors
        return self.context

    async def close(self) -> None:
        self.closed = True


def pretend_playwright(
    monkeypatch: pytest.MonkeyPatch, *, fail_launch: bool = False, fail_goto: bool = False
) -> FakeBrowser:
    fake = FakeBrowser(fail_goto)

    class Chromium:
        async def launch(self, executable_path: str | None, headless: bool) -> FakeBrowser:
            assert headless
            fake.executable = executable_path  # type: ignore[attr-defined]
            if fail_launch:
                raise OSError("no chromium")
            return fake

    class Playwright:
        async def __aenter__(self) -> SimpleNamespace:
            return SimpleNamespace(chromium=Chromium())

        async def __aexit__(self, *_: object) -> None:
            return None

    def playwright() -> Playwright:
        return Playwright()

    monkeypatch.setattr(browser, "async_playwright", playwright)
    return fake


async def only_the_page(address: str) -> bool:
    return address == PAGE


async def test_the_driver_loads_the_page_with_every_request_asked_of_the_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = pretend_playwright(monkeypatch)
    seen = await PlaywrightDriver("/usr/bin/chromium", verify_tls=False).observe(
        PAGE, only_the_page
    )
    assert fake.executable == "/usr/bin/chromium"  # type: ignore[attr-defined]
    assert fake.ignore_https_errors
    assert fake.context.init_scripts == [browser.INIT_SCRIPT]
    assert fake.context.log == [
        ("continue", PAGE),
        ("abort", "https://tracker.example.org/p.gif"),
    ]
    assert seen.blocked == ["https://tracker.example.org/p.gif"]
    assert [(r.url, r.status) for r in seen.requests] == [
        (PAGE, 200),
        ("https://tracker.example.org/p.gif", None),
    ]
    assert (seen.title, seen.message_listeners, seen.console) == (
        "Home",
        1,
        ["error: Refused by CSP"],
    )
    assert seen.cookies == [{"name": "sid"}]
    assert seen.service_workers == ["https://app.example.com/sw.js"]
    assert fake.context.closed
    assert fake.closed


async def test_the_driver_keeps_what_it_has_when_the_page_does_not_finish_loading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pretend_playwright(monkeypatch, fail_goto=True)
    seen = await PlaywrightDriver().observe(PAGE, only_the_page)
    assert seen.console == ["navigation: TimeoutError"]


async def test_a_browser_that_will_not_start_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    pretend_playwright(monkeypatch, fail_launch=True)
    with pytest.raises(BrowserError, match="could not be started"):
        await PlaywrightDriver().observe(PAGE, only_the_page)


def test_a_response_for_a_request_that_was_not_seen_is_ignored() -> None:
    observation = Observation(url=PAGE)
    PlaywrightDriver.on_response(observation, SimpleNamespace(url=PAGE, status=200))
    observation.requests.extend(Seen(PAGE, "GET", "document") for _ in range(browser.MAX_REQUESTS))
    PlaywrightDriver.on_request(
        observation, SimpleNamespace(url="x", method="GET", resource_type="y")
    )
    assert len(observation.requests) == browser.MAX_REQUESTS


# ---- a real browser, where there is one


def installed_browser() -> str | None:
    wanted = os.environ.get("BLINDSPOT_TEST_BROWSER")
    if wanted:
        return wanted
    found = sorted(Path("/opt/pw-browsers").glob("chromium-*/chrome-linux*/chrome"))
    return str(found[-1]) if found else None


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (
            b"<html><head><title>Real</title></head><body><div id=o></div><script>"
            b"localStorage.setItem('authToken','x');"
            b"document.getElementById('o').innerHTML = location.hash.slice(1);"
            b"window.addEventListener('message', () => {});"
            b"</script></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


@pytest.fixture
def local_page() -> Iterator[str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


@pytest.mark.skipif(installed_browser() is None, reason="no Chromium is installed here")
async def test_a_real_browser_sees_the_sink_the_storage_and_the_listener(local_page: str) -> None:
    async def allow(address: str) -> bool:
        return address.startswith(local_page)

    seen = await PlaywrightDriver(installed_browser()).observe(
        local_page + "#<img src=x onerror=1>", allow
    )
    result = analyze(seen)
    references = [i.reference for i in result.issues]
    assert "browser:dom-sink-from-url" in references
    assert "browser:storage-credential" in references
    assert "browser:message-listener" in references
    assert seen.title == "Real"
