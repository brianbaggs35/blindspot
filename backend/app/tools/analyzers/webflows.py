"""b.session, b.csrf, b.cache and b.race: how a site keeps state, and what it does when the same
thing arrives twice or from somewhere else.

Each judges plain answers. Nothing is guessed or brute-forced, and the tools that send anything
that could change state say so in their manifest.
"""

import asyncio
import re
import secrets
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Final

from app.tools.analyzers.common import finding, requester, result
from app.tools.analyzers.fetch import Fetched, Fetcher, FetchError
from app.tools.analyzers.spider import Form, read_page
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

SESSIONISH: Final = re.compile(r"sess|sid|auth|token|jwt|login", re.IGNORECASE)
FIXED_ID: Final = "blindspot-chosen-session-id-0123456789"
LONG_LIVED_S: Final = 30 * 24 * 3600
MAX_PARALLEL: Final = 30
MIN_TOKEN_CHARS: Final = 16
_SESSION_IN_URL = re.compile(r"[;?&](?:jsessionid|phpsessid|sid|sessionid)=", re.IGNORECASE)


# ---- session


@dataclass(frozen=True)
class Cookie:
    name: str
    value: str
    flags: dict[str, str] = field(default_factory=dict[str, str])


def parse_set_cookie(line: str) -> Cookie:
    """A `Set-Cookie` header as a name, a value and its lower-cased attributes."""
    parts = [part.strip() for part in line.split(";")]
    name, _, value = parts[0].partition("=")
    flags = {
        part.partition("=")[0].strip().lower(): part.partition("=")[2].strip() for part in parts[1:]
    }
    return Cookie(name.strip()[:100], value.strip(), flags)


def cookies_of(response: Fetched) -> list[Cookie]:
    return [parse_set_cookie(line) for line in response.headers_named("set-cookie")]


def lifetime_s(cookie: Cookie, now: datetime) -> float | None:
    """How long a cookie lives, in seconds, or None for one that ends with the browser session."""
    value = cookie.flags.get("max-age", "")
    if value.lstrip("-").isdecimal():
        return float(value)
    try:
        return (parsedate_to_datetime(cookie.flags["expires"]) - now).total_seconds()
    except KeyError, TypeError, ValueError:
        return None


def session_cookie_issues(url: str, cookies: list[Cookie], now: datetime) -> list[Issue]:
    """What the scope and lifetime of the session cookies say."""
    found: list[Issue] = []
    for cookie in cookies:
        if not SESSIONISH.search(cookie.name):
            continue
        if "domain" in cookie.flags:
            found.append(
                finding(
                    "session",
                    "domain-wide",
                    f"Session cookie {cookie.name} is shared with every subdomain",
                    Severity.LOW,
                    "A cookie with a Domain attribute is sent to all subdomains, so any of them "
                    "(a forgotten test site, a takeover) can read it or plant one. Use a "
                    "`__Host-` cookie without Domain.",
                    target=url,
                    evidence=f"Domain={cookie.flags['domain']}",
                )
            )
        age = lifetime_s(cookie, now)
        if age is not None and age > LONG_LIVED_S:
            found.append(
                finding(
                    "session",
                    "persistent",
                    f"Session cookie {cookie.name} lasts more than a month",
                    Severity.INFO,
                    "A session that is stored for weeks keeps working on a shared or stolen "
                    "device. Check that it can be ended and that it expires.",
                    target=url,
                    evidence=f"{int(age // 86400)} days",
                )
            )
    return found


def session_in_url_issues(response: Fetched) -> list[Issue]:
    """A session id carried in an address leaks through history, logs and the Referer header."""
    places = [response.header("location") or "", response.text()]
    if any(_SESSION_IN_URL.search(place) for place in places):
        return [
            finding(
                "session",
                "id-in-url",
                "A session id appears in an address",
                Severity.MEDIUM,
                "Addresses are kept in history, proxy logs and the Referer header. Keep the "
                "id in a cookie.",
                target=response.url,
            )
        ]
    return []


def fixation_issue(url: str, name: str, sent: Fetched) -> Issue | None:
    """Whether the server took the session id the tester chose. An id it never issued should be
    ignored and replaced."""
    answers = [c for c in cookies_of(sent) if c.name == name]
    if any(c.value == FIXED_ID for c in answers):
        return finding(
            "session",
            "fixation",
            f"The server adopts a session id the client chooses ({name})",
            Severity.HIGH,
            "An attacker can plant a known id in a victim's browser and use it once they log "
            "in (session fixation). The server must issue its own id, and a new one at login.",
            target=url,
            evidence=f"Set-Cookie: {name}=<the value that was sent>",
        )
    if not answers and sent.status < 400:
        return finding(
            "session",
            "id-not-replaced",
            f"The server did not replace a made-up {name}",
            Severity.LOW,
            "Sending an id the server never issued got no new one back. Check by hand that the "
            "id is rejected, and that a new one is issued at login.",
            target=url,
            confidence=Confidence.TENTATIVE,
        )
    return None


async def session(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is a page that starts a session."""
    url = str(values["url"])
    try:
        first = await fetcher.get(url)
        cookies = cookies_of(first)
        names = list(dict.fromkeys(c.name for c in cookies if SESSIONISH.search(c.name)))
        issues = [
            *session_cookie_issues(url, cookies, datetime.now(UTC)),
            *session_in_url_issues(first),
        ]
        for name in names:
            sent = await fetcher.get(url, {"Cookie": f"{name}={FIXED_ID}"})
            if (issue := fixation_issue(url, name, sent)) is not None:
                issues.append(issue)
    except FetchError as error:
        return result("b.session", [], warnings=[str(error)])
    notes = [] if names else ["No session cookie was set, so there was nothing to test"]
    return result("b.session", issues, warnings=notes)


# ---- csrf

_TOKEN_NAME = re.compile(r"csrf|xsrf|authenticity|nonce|_token|anti-?forgery", re.IGNORECASE)


def _samesite(cookies: list[Cookie]) -> str | None:
    """The strictest SameSite among the session cookies, or None when one has none."""
    values = [c.flags.get("samesite", "").lower() for c in cookies if SESSIONISH.search(c.name)]
    if not values:
        return "n/a"
    return None if "" in values else min(values)


def csrf_issues(forms: list[Form], cookies: list[Cookie]) -> list[Issue]:
    """What protects each state-changing form: a token, or cookies the browser will not send."""
    found: list[Issue] = []
    samesite = _samesite(cookies)
    # No session cookie on the page: nothing a forged request could ride on.
    protected_by_cookie = samesite in ("lax", "strict", "n/a")
    for form in forms:
        tokens = [n for n, kind in form.inputs if kind == "hidden" and _TOKEN_NAME.search(n)]
        if form.method == "post" and not tokens and not protected_by_cookie:
            found.append(
                finding(
                    "csrf",
                    "unprotected-form",
                    "A form that changes data has no token and its cookies are sent cross-site",
                    Severity.MEDIUM,
                    "Another site can make a visitor's browser submit this form. Add an "
                    "anti-forgery token and SameSite=Lax cookies, then test a forged request "
                    "from another origin.",
                    target=form.action,
                    confidence=Confidence.TENTATIVE,
                )
            )
        found += [
            finding(
                "csrf",
                "short-token",
                f"The token {name} is short",
                Severity.LOW,
                f"A token under {MIN_TOKEN_CHARS} characters can be guessed.",
                target=form.action,
            )
            for name in tokens
            if len(form.defaults.get(name, "")) < MIN_TOKEN_CHARS
        ]
        if form.method == "get" and form.has("password"):
            found.append(
                finding(
                    "csrf",
                    "password-in-url",
                    "A form sends a password in the address",
                    Severity.HIGH,
                    "GET puts what is typed in the address bar, history and server logs.",
                    target=form.action,
                )
            )
    return found


async def csrf(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is a page with forms."""
    url = str(values["url"])
    try:
        page = await fetcher.get(url)
    except FetchError as error:
        return result("b.csrf", [], warnings=[str(error)])
    _, forms = read_page(page.url, page.text())
    issues = csrf_issues(forms, cookies_of(page))
    notes = [] if forms else ["The page has no forms"]
    return result("b.csrf", issues, warnings=notes)


# ---- cache

POISON_HOST: Final = "blindspot-cache-probe.invalid"
POISON_HEADERS: Final = ("X-Forwarded-Host", "X-Host", "X-Forwarded-Server")
_CACHEABLE = re.compile(r"public|max-age=[1-9]|s-maxage=[1-9]", re.IGNORECASE)


def looks_cached(response: Fetched) -> bool:
    """Whether a shared cache may keep this answer: the headers say so or one has served it."""
    marker = (response.header("x-cache") or "") + (response.header("cf-cache-status") or "")
    return (
        "hit" in marker.lower()
        or response.header("age") is not None
        or bool(_CACHEABLE.search(response.header("cache-control") or ""))
    )


async def _poison_issue(fetcher: Fetcher, buster: str, header: str) -> Issue | None:
    """Whether `header` is reflected into the page, and whether a second, unbusted request shows
    it was also stored."""
    poisoned = await fetcher.get(buster, {header: POISON_HOST})
    if POISON_HOST not in poisoned.text() and POISON_HOST not in str(poisoned.headers):
        return None
    again = await fetcher.get(buster)
    stored = POISON_HOST in again.text() or POISON_HOST in str(again.headers)
    return finding(
        "cache",
        "poisoning" if stored else "unkeyed-header",
        f"{header} is reflected{' and stored' if stored else ''}",
        Severity.HIGH if stored else Severity.MEDIUM,
        "A header the cache ignores when it matches requests, but the page uses, "
        "lets one visitor change what everyone else is served."
        if stored
        else "The page uses this header. Where a cache sits in front of the page, "
        "that is cache poisoning.",
        target=buster,
        evidence=f"{header}: {POISON_HOST}",
        confidence=Confidence.CERTAIN if stored else Confidence.TENTATIVE,
    )


def _deception_issue(trick: Fetched, base: Fetched) -> Issue | None:
    """Whether a made-up static-looking path returns the same page and a cache may keep it."""
    if not (
        trick.status == 200
        and base.status == 200
        and trick.body == base.body
        and looks_cached(trick)
    ):
        return None
    return finding(
        "cache",
        "deception",
        "A made-up static path returns the page and may be cached",
        Severity.MEDIUM,
        "If a logged-in page answers at an address that ends in .css, a cache can "
        "keep it, and anyone who asks for that address then sees the visitor's page "
        "(web cache deception).",
        target=trick.url,
    )


async def cache(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is a page. Every probe has a cache-busting query of its own, so no real
    visitor can be served what the test caused."""
    url = str(values["url"])
    separator = "&" if "?" in url else "?"
    issues: list[Issue] = []
    try:
        for header in POISON_HEADERS:
            buster = f"{url}{separator}cb={secrets.token_hex(6)}"
            if (issue := await _poison_issue(fetcher, buster, header)) is not None:
                issues.append(issue)
        base = await fetcher.get(url)
        trick = await fetcher.get(f"{url.rstrip('/')}/blindspot-{secrets.token_hex(4)}.css")
    except FetchError as error:
        return result("b.cache", issues, warnings=[str(error)])
    if (issue := _deception_issue(trick, base)) is not None:
        issues.append(issue)
    return result("b.cache", issues)


# ---- race


def race_issue(url: str, statuses: list[int], bodies: int, expected: int) -> Issue | None:
    """More successes than the action allows means the server did not lock."""
    accepted = sum(1 for s in statuses if 200 <= s < 300)
    if accepted <= expected:
        return None
    return finding(
        "race",
        "accepted-many",
        f"{accepted} of {len(statuses)} simultaneous requests were accepted",
        Severity.HIGH,
        f"Only {expected} should succeed. The server checks and then acts without a lock, so "
        "a burst gets through a limit (a coupon, a transfer, a vote).",
        target=url,
        evidence=", ".join(f"{s}: {n}" for s, n in sorted(Counter(statuses).items()))
        + f"; {bodies} different bodies",
    )


async def race(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: send `count` identical requests at once. They go on separate connections, so
    this finds races a lock would stop, but not the narrowest ones that need a single packet."""
    client = requester(fetcher)
    url = str(values["url"])
    method = str(values.get("method", "POST"))
    count = min(int(str(values.get("count", 10))), MAX_PARALLEL)
    expected = int(str(values.get("expected", 1)))
    body = str(values.get("body", "")).encode() or None
    headers = {"Content-Type": str(values.get("content_type", "application/x-www-form-urlencoded"))}
    answers = await asyncio.gather(
        *(client.request(method, url, headers, body) for _ in range(count)), return_exceptions=True
    )
    fetched = [a for a in answers if isinstance(a, Fetched)]
    errors = {str(a) for a in answers if isinstance(a, FetchError)}
    if not fetched:
        return result("b.race", [], warnings=sorted(errors)[:3] or ["No request was answered"])
    issue = race_issue(url, [f.status for f in fetched], len({f.body for f in fetched}), expected)
    return result("b.race", [issue] if issue else [], warnings=sorted(errors)[:3])
