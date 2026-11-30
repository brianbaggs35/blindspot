"""b.browser: a real browser loads a page, and what it did is recorded.

Chromium (through Playwright) runs the page's script, which the plain fetcher never does. A small
script injected before the page's own watches the places where script turns text into code or
markup (`innerHTML`, `document.write`, `eval`, `new Function`, a string given to `setTimeout`),
the connections a page opens (WebSocket, EventSource, service workers) and the `message` events it
listens for. At the end the storage, cookies and every request the page made are read.

Every request the browser makes, the page's own and everything it loads after, is asked of the
scope guard first (`allow`); one that is not allowed is stopped, not sent, and counted.

The browser itself is behind `Driver` so the findings are tested without one.
"""

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import parse_qsl, urlsplit

from playwright.async_api import Request, Route, async_playwright

from app.config import get_settings
from app.tools.analyzers.fetch import Fetcher
from app.tools.analyzers.scoped import ScopedFetcher
from app.tools.parsers.base import Collector, clip
from app.tools.parsers.schema import Confidence, HttpResponse, Issue, Severity, ToolResult

MAX_REQUESTS: Final = 300
MAX_HITS: Final = 100
NAVIGATION_TIMEOUT_MS: Final = 20_000
SETTLE_MS: Final = 1500
SENSITIVE_KEY = re.compile(r"token|jwt|secret|passw|session|auth|api[_-]?key|bearer", re.I)

SCRIPTS: Final = Path(__file__).parent / "js"
# Runs in the page before any of its own script; only records.
INIT_SCRIPT: Final = (SCRIPTS / "watch.js").read_text(encoding="utf-8")
# What the page left behind, read at the end.
COLLECT_SCRIPT: Final = (SCRIPTS / "collect.js").read_text(encoding="utf-8")


@dataclass(frozen=True)
class Sink:
    kind: str
    value: str


@dataclass(frozen=True)
class Seen:
    """One request the page made."""

    url: str
    method: str
    kind: str
    status: int | None = None


@dataclass
class Observation:
    """Everything one page load showed."""

    url: str
    final_url: str = ""
    title: str | None = None
    sinks: list[Sink] = field(default_factory=list[Sink])
    sockets: list[str] = field(default_factory=list[str])
    event_sources: list[str] = field(default_factory=list[str])
    message_listeners: int = 0
    local_keys: list[str] = field(default_factory=list[str])
    session_keys: list[str] = field(default_factory=list[str])
    cookies: list[Mapping[str, Any]] = field(default_factory=list[Mapping[str, Any]])
    service_workers: list[str] = field(default_factory=list[str])
    requests: list[Seen] = field(default_factory=list[Seen])
    blocked: list[str] = field(default_factory=list[str])
    console: list[str] = field(default_factory=list[str])
    location_hash: str = ""
    location_search: str = ""


class BrowserError(Exception):
    """There is no browser to run, or it would not start. The message is safe to show."""


Allow = Callable[[str], Awaitable[bool]]


class Driver(Protocol):
    async def observe(self, url: str, allow: Allow) -> Observation: ...


# ---- the real browser


class PlaywrightDriver:
    """Chromium through Playwright. `executable` is the browser to run (the image's own)."""

    def __init__(self, executable: str | None = None, *, verify_tls: bool = True) -> None:
        self.executable = executable or None
        self.verify_tls = verify_tls

    async def observe(self, url: str, allow: Allow) -> Observation:
        seen = Observation(url=url)
        async with async_playwright() as playwright:
            try:
                browser = await playwright.chromium.launch(
                    executable_path=self.executable, headless=True
                )
            except Exception as error:  # the library has its own error classes for this
                raise BrowserError("The browser could not be started.") from error
            try:
                await self._load(browser, url, allow, seen)
            finally:
                await browser.close()
        return seen

    async def _load(self, browser: Any, url: str, allow: Allow, seen: Observation) -> None:
        context = await browser.new_context(ignore_https_errors=not self.verify_tls)
        await context.add_init_script(INIT_SCRIPT)

        async def guard(route: Route, request: Request) -> None:
            if await allow(request.url):
                await route.continue_()
                return
            seen.blocked.append(request.url[:300])
            await route.abort("blockedbyclient")

        await context.route("**/*", guard)
        page = await context.new_page()
        page.on("request", partial(self.on_request, seen))
        page.on("response", partial(self.on_response, seen))
        page.on("console", partial(self._console, seen))
        try:
            await page.goto(url, wait_until="load", timeout=NAVIGATION_TIMEOUT_MS)
        except Exception as error:  # a timeout or a refused load still leaves something to read
            seen.console.append(f"navigation: {type(error).__name__}")
        await page.wait_for_timeout(SETTLE_MS)
        collected = await page.evaluate(COLLECT_SCRIPT)
        fill(seen, collected)
        seen.title = clip(await page.title())
        seen.cookies = list(await context.cookies())
        seen.service_workers = [worker.url for worker in context.service_workers]
        await context.close()

    @staticmethod
    def _console(seen: Observation, message: Any) -> None:
        seen.console.append(f"{message.type}: {message.text}"[:300])

    @staticmethod
    def on_request(seen: Observation, request: Any) -> None:
        if len(seen.requests) < MAX_REQUESTS:
            seen.requests.append(Seen(request.url, request.method, request.resource_type))

    @staticmethod
    def on_response(seen: Observation, response: Any) -> None:
        for index, item in enumerate(seen.requests):
            if item.url == response.url and item.status is None:
                seen.requests[index] = Seen(item.url, item.method, item.kind, response.status)
                return


def fill(seen: Observation, collected: Mapping[str, Any]) -> None:
    """Copy what the page's own record (`window.__blindspot`) says into the observation."""
    record = collected["seen"]
    seen.sinks = [Sink(s["sink"], s["value"]) for s in record["sinks"][:MAX_HITS]]
    seen.sockets = [str(u)[:500] for u in record["sockets"][:20]]
    seen.event_sources = [str(u)[:500] for u in record["sources"][:20]]
    seen.message_listeners = int(record["listeners"])
    seen.local_keys = [str(k)[:100] for k in collected["local"][:100]]
    seen.session_keys = [str(k)[:100] for k in collected["session"][:100]]
    seen.final_url = str(collected["url"])[:4000]
    seen.location_hash = str(collected["hash"])
    seen.location_search = str(collected["search"])


# ---- judging


# One call per finding, with its fields in the order a sentence reads.
def _issue(  # noqa: PLR0917
    title: str, severity: Severity, detail: str, target: str, rule: str, evidence: str | None = None
) -> Issue:
    return Issue(
        title=title,
        severity=severity,
        confidence=Confidence.TENTATIVE,
        target=target[:4000],
        detail=detail,
        evidence=clip(evidence, 4000) if evidence else None,
        reference=f"browser:{rule}",
        tags=["browser"],
    )


def _from_location(seen: Observation, value: str) -> bool:
    """Whether a value a sink was given holds something from the address, which an attacker can
    put in a link."""
    pieces = [seen.location_hash.lstrip("#"), *(v for _, v in parse_qsl(seen.location_search[1:]))]
    return any(len(p) >= 4 and p in value for p in pieces)


def sink_issues(seen: Observation) -> list[Issue]:
    found: list[Issue] = []
    kinds: dict[str, int] = {}
    for hit in seen.sinks:
        kinds[hit.kind] = kinds.get(hit.kind, 0) + 1
        if _from_location(seen, hit.value):
            found.append(
                _issue(
                    f"Text from the address reaches {hit.kind}",
                    Severity.MEDIUM,
                    "A value the address carries ends up where script turns text into code or "
                    "markup. This is a likely DOM-based XSS: try a payload in the address.",
                    seen.url,
                    "dom-sink-from-url",
                    f"{hit.kind} <- {hit.value}",
                )
            )
    if kinds:
        summary = ", ".join(f"{k} x{n}" for k, n in sorted(kinds.items()))
        found.append(
            _issue(
                "The page uses dangerous DOM sinks",
                Severity.INFO,
                "Each is a place to look for untrusted data reaching it.",
                seen.url,
                "dom-sinks",
                summary,
            )
        )
    return found


def storage_issues(seen: Observation) -> list[Issue]:
    found: list[Issue] = []
    for kind, keys in (("localStorage", seen.local_keys), ("sessionStorage", seen.session_keys)):
        risky = [k for k in keys if SENSITIVE_KEY.search(k)]
        if risky:
            found.append(
                _issue(
                    f"{kind} holds what looks like a credential",
                    Severity.LOW,
                    "Script on the page can read anything in web storage, so one XSS flaw "
                    "takes it. Prefer an HttpOnly cookie.",
                    seen.url,
                    "storage-credential",
                    ", ".join(risky[:10]),
                )
            )
    return found


def connection_issues(seen: Observation) -> list[Issue]:
    found: list[Issue] = []
    plain = [u for u in seen.sockets if u.lower().startswith("ws://")]
    if plain and seen.url.startswith("https://"):
        found.append(
            _issue(
                "A page on HTTPS opens an unencrypted WebSocket",
                Severity.MEDIUM,
                "Browsers block this as mixed content in most cases; a page that tries "
                "is a sign of a misconfiguration.",
                seen.url,
                "ws-plain",
                ", ".join(plain[:5]),
            )
        )
    if seen.sockets or seen.event_sources:
        found.append(
            _issue(
                "The page opens live connections",
                Severity.INFO,
                "Test each for origin checks (cross-site WebSocket hijacking) and for "
                "authentication.",
                seen.url,
                "live-connections",
                ", ".join([*seen.sockets, *seen.event_sources][:10]),
            )
        )
    if seen.message_listeners:
        found.append(
            _issue(
                "The page listens for postMessage",
                Severity.INFO,
                "A handler that does not check `event.origin` can be driven by any site.",
                seen.url,
                "message-listener",
                f"{seen.message_listeners} listener(s)",
            )
        )
    if seen.service_workers:
        found.append(
            _issue(
                "The page registers a service worker",
                Severity.INFO,
                "A service worker can serve cached or rewritten answers; read its code.",
                seen.url,
                "service-worker",
                ", ".join(seen.service_workers[:5]),
            )
        )
    return found


def request_issues(seen: Observation) -> list[Issue]:
    found: list[Issue] = []
    page = urlsplit(seen.url)
    if page.scheme == "https":
        mixed = [r.url for r in seen.requests if r.url.startswith("http://")]
        if mixed:
            found.append(
                _issue(
                    "An HTTPS page loads content over HTTP",
                    Severity.MEDIUM,
                    "Mixed content can be read or changed by anyone on the network.",
                    seen.url,
                    "mixed-content",
                    ", ".join(mixed[:5]),
                )
            )
    outside = sorted({urlsplit(r.url).netloc for r in seen.requests} - {page.netloc, ""})
    if outside:
        found.append(
            _issue(
                "The page loads from other sites",
                Severity.INFO,
                "Each is code or data the site does not control. Check for subresource "
                "integrity and what each can read.",
                seen.url,
                "third-parties",
                ", ".join(outside[:20]),
            )
        )
    if seen.blocked:
        found.append(
            _issue(
                "Requests were stopped because they are out of scope",
                Severity.INFO,
                "The page asked for addresses the pentest does not allow, so they were not sent.",
                seen.url,
                "blocked",
                ", ".join(seen.blocked[:10]),
            )
        )
    return found


def analyze(seen: Observation) -> ToolResult:
    """What a page load showed, as findings."""
    found = Collector()
    kept: list[Issue] = []
    for issue in [
        *sink_issues(seen),
        *storage_issues(seen),
        *connection_issues(seen),
        *request_issues(seen),
    ]:
        found.add(kept, issue)
    http: list[HttpResponse] = []
    for request in seen.requests:
        found.add(
            http,
            HttpResponse(
                url=request.url[:4000],
                status=request.status if request.status and 100 <= request.status <= 599 else None,
                content_type=clip(request.kind),
                input=clip(request.method),
            ),
        )
    return ToolResult(
        tool="b.browser",
        parser="builtin",
        http=http,
        issues=kept,
        truncated=found.truncated,
        warnings=found.warnings,
    )


async def run_with(values: Mapping[str, object], driver: Driver, allow: Allow) -> ToolResult:
    url = str(values["url"])
    try:
        seen = await driver.observe(url, allow)
    except BrowserError as error:
        return ToolResult(tool="b.browser", parser="builtin", warnings=[str(error)])
    return analyze(seen)


async def run(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler. The scoped fetcher decides which addresses the browser may ask for; any
    other fetcher has no scope to ask, so the browser is allowed nothing."""

    async def allow(address: str) -> bool:
        return isinstance(fetcher, ScopedFetcher) and await fetcher.allows(address)

    driver = PlaywrightDriver(get_settings().browser_path)
    return await run_with(values, driver, allow)
