"""b.session, b.csrf, b.cache and b.race from scripted answers."""

from datetime import UTC, datetime

import pytest
from tests.analyzer_helpers import Answer, GetOnly, Scripted, Sent, reply

from app.tools.analyzers import HANDLERS
from app.tools.analyzers.fetch import Fetched, FetchError
from app.tools.analyzers.spider import read_page
from app.tools.analyzers.webflows import (
    FIXED_ID,
    Cookie,
    cookies_of,
    csrf_issues,
    fixation_issue,
    lifetime_s,
    looks_cached,
    parse_set_cookie,
    race_issue,
    session_cookie_issues,
    session_in_url_issues,
)
from app.tools.parsers.schema import Confidence, Severity

URL = "https://app.example.com/"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def cookie_reply(*lines: str, status: int = 200, body: str = "") -> Fetched:
    return reply(URL, status, body, [("Set-Cookie", line) for line in lines])


# ---- session


def test_a_set_cookie_header_is_read_into_a_name_value_and_flags() -> None:
    cookie = parse_set_cookie("sid=abc=; Path=/; HttpOnly; Max-Age=60")
    assert (cookie.name, cookie.value) == ("sid", "abc=")
    assert cookie.flags == {"path": "/", "httponly": "", "max-age": "60"}


def test_how_long_a_cookie_lives_comes_from_max_age_or_expires() -> None:
    assert lifetime_s(Cookie("a", "1", {"max-age": "90"}), NOW) == 90
    assert lifetime_s(Cookie("a", "1", {"max-age": "-1"}), NOW) == -1
    expires = Cookie("a", "1", {"expires": "Fri, 02 Jan 2026 00:00:00 GMT"})
    assert lifetime_s(expires, NOW) == 86400
    assert lifetime_s(Cookie("a", "1", {"expires": "never"}), NOW) is None
    assert lifetime_s(Cookie("a", "1"), NOW) is None


def test_session_cookies_that_are_wide_or_long_lived_are_flagged() -> None:
    cookies = [
        Cookie("sid", "1", {"domain": "example.com", "max-age": str(40 * 86400)}),
        Cookie("theme", "dark", {"domain": "example.com"}),
        Cookie("auth", "1", {"max-age": "60"}),
    ]
    found = {i.reference for i in session_cookie_issues(URL, cookies, NOW)}
    assert found == {"session:domain-wide", "session:persistent"}


def test_a_session_id_in_an_address_is_flagged() -> None:
    assert not session_in_url_issues(reply(URL, body="<a href='/a'>"))
    (issue,) = session_in_url_issues(reply(URL, body="<a href='/a;jsessionid=AB'>"))
    assert issue.severity is Severity.MEDIUM
    moved = reply(URL, 302, headers=[("Location", "/home?PHPSESSID=abc")])
    assert session_in_url_issues(moved)


def test_a_server_that_adopts_the_id_it_was_given_has_fixation() -> None:
    adopted = reply(URL, headers=[("Set-Cookie", f"sid={FIXED_ID}; Path=/")])
    issue = fixation_issue(URL, "sid", adopted)
    assert issue is not None
    assert issue.severity is Severity.HIGH
    assert FIXED_ID not in (issue.evidence or "")
    assert fixation_issue(URL, "sid", reply(URL, headers=[("Set-Cookie", "sid=new")])) is None


def test_a_server_that_says_nothing_about_a_made_up_id_is_noted_not_blamed() -> None:
    issue = fixation_issue(URL, "sid", reply(URL))
    assert issue is not None
    assert issue.confidence is Confidence.TENTATIVE
    assert fixation_issue(URL, "sid", reply(URL, 403)) is None


async def test_the_session_handler_sends_a_chosen_id_for_each_session_cookie() -> None:
    def script(sent: Sent) -> Answer:
        if sent.headers.get("Cookie", "").startswith("token="):
            return reply(URL, headers=[("Set-Cookie", "token=fresh; Path=/")])
        if "Cookie" in sent.headers:
            return reply(URL, headers=[("Set-Cookie", f"{sent.headers['Cookie']}; Path=/")])
        return reply(
            URL,
            headers=[
                ("Set-Cookie", "sid=abc; Path=/"),
                ("Set-Cookie", "token=abc"),
                ("Set-Cookie", "theme=dark"),
            ],
        )

    client = Scripted(script)
    out = await HANDLERS["session"]({"url": URL}, client)
    assert [r.headers.get("Cookie") for r in client.requests] == [
        None,
        f"sid={FIXED_ID}",
        f"token={FIXED_ID}",
    ]
    assert [i.reference for i in out.issues] == ["session:fixation"]


async def test_the_session_handler_says_when_there_is_nothing_to_test_or_it_fails() -> None:
    out = await HANDLERS["session"]({"url": URL}, Scripted(reply(URL)))
    assert out.warnings == ["No session cookie was set, so there was nothing to test"]
    out = await HANDLERS["session"]({"url": URL}, Scripted(FetchError("Not sent")))
    assert out.warnings == ["Not sent"]


# ---- csrf

FORM = """<form method="post" action="/pay"><input name="amount"><input type="hidden"
 name="{token}" value="{value}"></form>"""


def forms(html: str):
    return read_page(URL, html)[1]


def test_a_post_form_without_a_token_and_with_sendable_cookies_is_flagged() -> None:
    page = forms("<form method=post action=/pay><input name=amount></form>")
    (issue,) = csrf_issues(page, [Cookie("sid", "1")])
    assert issue.reference == "csrf:unprotected-form"
    assert issue.confidence is Confidence.TENTATIVE


def test_samesite_cookies_or_a_token_protect_a_form() -> None:
    page = forms("<form method=post action=/pay><input name=amount></form>")
    assert csrf_issues(page, [Cookie("sid", "1", {"samesite": "Lax"})]) == []
    assert csrf_issues(page, [Cookie("sid", "1", {"samesite": "strict"})]) == []
    assert csrf_issues(page, [Cookie("theme", "1")]) == []
    tokened = forms(FORM.format(token="csrf_token", value="a" * 32))
    assert csrf_issues(tokened, [Cookie("sid", "1")]) == []


def test_a_short_token_and_a_password_in_the_address_are_flagged() -> None:
    short = forms(FORM.format(token="csrf_token", value="abc"))
    assert [i.reference for i in csrf_issues(short, [])] == ["csrf:short-token"]
    login = forms("<form method=get action=/login><input type=password name=p></form>")
    assert [i.reference for i in csrf_issues(login, [Cookie("sid", "1", {"samesite": "lax"})])] == [
        "csrf:password-in-url"
    ]


async def test_the_csrf_handler_reads_the_page() -> None:
    html = "<form method=post action=/pay><input name=amount></form>"
    page = reply(URL, body=html, headers=[("Set-Cookie", "sid=1")])
    out = await HANDLERS["csrf"]({"url": URL}, Scripted(page))
    assert [i.reference for i in out.issues] == ["csrf:unprotected-form"]
    empty = await HANDLERS["csrf"]({"url": URL}, Scripted(reply(URL, body="hi")))
    assert empty.warnings == ["The page has no forms"]
    failed = await HANDLERS["csrf"]({"url": URL}, Scripted(FetchError("Not sent")))
    assert failed.warnings == ["Not sent"]


# ---- cache


def test_an_answer_is_cached_when_its_headers_say_so() -> None:
    assert looks_cached(reply(headers=[("X-Cache", "HIT from edge")]))
    assert looks_cached(reply(headers=[("CF-Cache-Status", "HIT")]))
    assert looks_cached(reply(headers=[("Age", "4")]))
    assert looks_cached(reply(headers=[("Cache-Control", "public, max-age=60")]))
    assert not looks_cached(reply(headers=[("Cache-Control", "no-store")]))
    assert not looks_cached(reply())


def poisoned_site(*, stores: bool, deception: bool = False) -> Scripted:
    memory: dict[str, str] = {}

    def script(sent: Sent) -> Answer:
        if sent.url.endswith(".css"):
            return reply(sent.url, body="private page", headers=[("Age", "3")] if deception else [])
        if "private" in sent.url or "cb=" not in sent.url:
            return reply(sent.url, body="private page")
        header = sent.headers.get("X-Forwarded-Host")
        if header and stores:
            memory[sent.url] = header
        shown = header or memory.get(sent.url, "")
        return reply(sent.url, body=f"<a href='//{shown}/x'>")

    return Scripted(script)


async def test_a_reflected_header_that_is_stored_is_poisoning() -> None:
    out = await HANDLERS["cache"]({"url": URL}, poisoned_site(stores=True))
    (issue,) = out.issues
    assert issue.reference == "cache:poisoning"
    assert issue.confidence is Confidence.CERTAIN
    assert "cb=" in (issue.target or "")


async def test_a_reflected_header_that_is_not_stored_is_only_noted() -> None:
    out = await HANDLERS["cache"]({"url": URL}, poisoned_site(stores=False))
    (issue,) = out.issues
    assert issue.reference == "cache:unkeyed-header"
    assert issue.confidence is Confidence.TENTATIVE


async def test_a_cacheable_page_at_a_made_up_css_path_is_cache_deception() -> None:
    out = await HANDLERS["cache"](
        {"url": f"{URL}account?a=1"}, poisoned_site(stores=False, deception=True)
    )
    assert "cache:deception" in [i.reference for i in out.issues]


async def test_a_quiet_site_has_nothing_and_a_failure_is_explained() -> None:
    quiet = await HANDLERS["cache"]({"url": URL}, Scripted(reply(URL, body="x")))
    assert quiet.issues == []
    failed = await HANDLERS["cache"]({"url": URL}, Scripted(FetchError("Not sent")))
    assert failed.warnings == ["Not sent"]


# ---- race


def test_more_successes_than_allowed_is_a_race() -> None:
    issue = race_issue(URL, [200, 200, 200, 409], 2, 1)
    assert issue is not None
    assert issue.severity is Severity.HIGH
    assert issue.evidence == "200: 3, 409: 1; 2 different bodies"
    assert race_issue(URL, [200, 409, 409], 2, 1) is None


async def test_the_race_handler_sends_the_burst_in_parallel() -> None:
    state = {"left": 1}

    def script(_sent: Sent) -> Answer:
        # No await between the check and the act, so this server cannot race; make it fail by
        # letting the first three through.
        state["left"] += 1
        return reply(URL, 200 if state["left"] <= 4 else 409, body=str(state["left"]))

    client = Scripted(script)
    values = {"url": URL, "count": 6, "expected": 1, "body": "code=X", "method": "POST"}
    out = await HANDLERS["race"](values, client)
    assert len(client.requests) == 6
    assert {r.method for r in client.requests} == {"POST"}
    assert client.requests[0].body == b"code=X"
    assert client.requests[0].headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert [i.reference for i in out.issues] == ["race:accepted-many"]


async def test_a_burst_that_is_held_to_the_limit_is_clean_and_failures_are_reported() -> None:
    answers = iter([reply(URL, 200), reply(URL, 409), FetchError("Slow"), reply(URL, 409)])
    client = Scripted(lambda _sent: next(answers))
    out = await HANDLERS["race"]({"url": URL, "count": 4}, client)
    assert out.issues == []
    assert out.warnings == ["Slow"]


async def test_a_burst_that_got_no_answers_says_so() -> None:
    out = await HANDLERS["race"]({"url": URL, "count": 2}, Scripted(FetchError("Not sent")))
    assert out.warnings == ["Not sent"]


async def test_a_race_needs_a_client_that_can_send_a_body() -> None:
    with pytest.raises(FetchError, match="more than a GET"):
        await HANDLERS["race"]({"url": URL}, GetOnly())


def test_cookies_come_from_every_set_cookie_header() -> None:
    names = [c.name for c in cookies_of(cookie_reply("a=1", "b=2"))]
    assert names == ["a", "b"]
