"""b.inject and b.upload from scripted servers."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from tests.analyzer_helpers import Answer, Scripted, Sent, reply

from app.tools.analyzers import HANDLERS
from app.tools.analyzers.fetch import FetchError
from app.tools.analyzers.injection import (
    CRLF_HEADER,
    EICAR,
    PROBE_HOST,
    SSTI_PRODUCT,
    accepted,
    multipart,
    with_value,
)
from app.tools.parsers.schema import Confidence, Severity

URL = "https://app.example.com/search?q=a&page=2"


def value_of(sent: Sent, name: str = "q") -> str:
    return parse_qs(urlsplit(sent.url).query, keep_blank_values=True).get(name, [""])[0]


def test_a_value_is_set_encoded_and_replaces_the_old_one() -> None:
    url = with_value(URL, "q", "a b&c")
    assert url == "https://app.example.com/search?page=2&q=a%20b%26c"
    assert with_value("https://a.example/", "q", "x") == "https://a.example/?q=x"


def refs(result_issues: object) -> list[str | None]:
    return [i.reference for i in result_issues]  # type: ignore[attr-defined]


async def test_a_clean_page_has_nothing_to_report() -> None:
    out = await HANDLERS["inject"]({"url": URL, "parameter": "q"}, Scripted(reply(URL, body="ok")))
    assert out.issues == []
    assert out.warnings == []


async def test_without_a_parameter_only_the_host_header_is_tried() -> None:
    client = Scripted(reply(URL, body="ok"))
    out = await HANDLERS["inject"]({"url": URL}, client)
    assert len(client.requests) == 2
    assert client.requests[1].headers == {"X-Forwarded-Host": PROBE_HOST}
    assert out.warnings == ["No parameter was named, so only the Host header was tried"]


async def test_a_host_header_that_builds_the_page_is_found() -> None:
    def script(sent: Sent) -> Answer:
        host = sent.headers.get("X-Forwarded-Host")
        return reply(URL, body=f"<a href='https://{host}/reset'>" if host else "ok")

    out = await HANDLERS["inject"]({"url": URL}, Scripted(script))
    (issue,) = out.issues
    assert (issue.reference, issue.severity) == ("inject:host-header", Severity.MEDIUM)


async def test_a_page_that_always_shows_the_host_is_not_blamed() -> None:
    out = await HANDLERS["inject"]({"url": URL}, Scripted(reply(URL, body=PROBE_HOST)))
    assert out.issues == []


async def test_a_redirect_built_from_the_host_header_is_found() -> None:
    def script(sent: Sent) -> Answer:
        if "X-Forwarded-Host" in sent.headers:
            return reply(URL, 302, headers=[("Location", f"https://{PROBE_HOST}/")])
        return reply(URL)

    out = await HANDLERS["inject"]({"url": URL}, Scripted(script))
    assert refs(out.issues) == ["inject:host-header"]


async def test_a_line_break_that_reaches_a_header_is_found() -> None:
    def script(sent: Sent) -> Answer:
        if "\r\n" in value_of(sent):
            return reply(URL, headers=[(CRLF_HEADER, "1")])
        return reply(URL)

    out = await HANDLERS["inject"]({"url": URL, "parameter": "q"}, Scripted(script))
    (issue,) = out.issues
    assert (issue.reference, issue.confidence) == ("inject:crlf", Confidence.CERTAIN)


async def test_a_template_that_is_evaluated_is_found_once() -> None:
    def script(sent: Sent) -> Answer:
        value = value_of(sent)
        if value == "${1337*7}":
            return reply(URL, body=f"you searched {SSTI_PRODUCT}")
        return reply(URL, body=f"you searched {value}")

    client = Scripted(script)
    out = await HANDLERS["inject"]({"url": URL, "parameter": "q"}, client)
    (issue,) = out.issues
    assert issue.reference == "inject:ssti"
    assert "${1337*7}" in (issue.evidence or "")
    assert SSTI_PRODUCT not in "".join(value_of(r) for r in client.requests)


async def test_a_page_that_shows_the_product_for_every_value_is_not_blamed() -> None:
    out = await HANDLERS["inject"](
        {"url": URL, "parameter": "q"}, Scripted(reply(URL, body=SSTI_PRODUCT))
    )
    assert out.issues == []


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("javax.naming.directory.InvalidSearchFilterException", "ldap"),
        ("XPathException: bad", "xpath"),
    ],
)
async def test_a_query_error_after_a_special_character_is_found(text: str, kind: str) -> None:
    def script(sent: Sent) -> Answer:
        return reply(URL, body=text if value_of(sent) == '"' else "ok")

    out = await HANDLERS["inject"]({"url": URL, "parameter": "q"}, Scripted(script))
    (issue,) = out.issues
    assert issue.reference == f"inject:{kind}"


async def test_an_error_that_was_there_before_is_not_blamed() -> None:
    body = "XPathException everywhere"
    out = await HANDLERS["inject"]({"url": URL, "parameter": "q"}, Scripted(reply(URL, body=body)))
    assert out.issues == []


async def test_a_refused_request_keeps_what_was_found_and_says_why() -> None:
    answers = [reply(URL), reply(URL), FetchError("Not sent")]
    client = Scripted(lambda _sent: answers.pop(0))
    out = await HANDLERS["inject"]({"url": URL, "parameter": "q"}, client)
    assert out.warnings == ["Not sent"]


# ---- upload


def test_a_multipart_body_carries_the_file_and_its_boundary() -> None:
    body, content_type = multipart("file", "a.txt", "text/plain", b"DATA")
    boundary = content_type.split("boundary=")[1]
    assert body.startswith(f"--{boundary}\r\n".encode())
    assert b'name="file"; filename="a.txt"' in body
    assert b"\r\n\r\nDATA\r\n" in body
    assert body.endswith(f"--{boundary}--\r\n".encode())


def test_the_test_string_is_the_standard_one_and_is_not_in_the_source_whole() -> None:
    assert EICAR.endswith(b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")
    assert len(EICAR) == 68
    source = open("app/tools/analyzers/injection.py").read()  # noqa: SIM115
    assert not re.search(r"\$EICAR-STANDARD", source)


def test_a_refusal_in_the_page_is_not_an_acceptance() -> None:
    assert accepted(reply(body="Saved"))
    assert accepted(reply(status=302))
    assert not accepted(reply(body="File type not allowed"))
    assert not accepted(reply(status=415))


def filename_of(sent: Sent) -> str:
    found = re.search(rb'filename="([^"]*)"', sent.body or b"")
    assert found
    return found.group(1).decode()


async def test_an_upload_that_takes_everything_is_reported_for_each_dangerous_name() -> None:
    client = Scripted(reply(URL, body="Saved"))
    out = await HANDLERS["upload"]({"url": URL, "field": "doc"}, client)
    assert len(client.requests) == 8
    assert {r.method for r in client.requests} == {"POST"}
    assert client.requests[0].headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="doc"' in (client.requests[0].body or b"")
    assert len(out.issues) == 7
    assert {i.reference for i in out.issues} == {"upload:accepted"}
    assert all(i.confidence is Confidence.TENTATIVE for i in out.issues)


async def test_an_upload_that_refuses_scripts_is_clean() -> None:
    def script(sent: Sent) -> Answer:
        ok = filename_of(sent) == "eicar.txt"
        return reply(URL, 200 if ok else 415, "Saved" if ok else "Unsupported type")

    out = await HANDLERS["upload"]({"url": URL}, Scripted(script))
    assert out.issues == []


async def test_an_upload_that_refuses_even_text_stops_after_one_request() -> None:
    client = Scripted(reply(URL, 403, "Login required"))
    out = await HANDLERS["upload"]({"url": URL}, client)
    assert len(client.requests) == 1
    assert out.warnings == ["A plain text file was refused (403), so nothing else was tried"]


async def test_a_failed_upload_keeps_what_was_found() -> None:
    answers = [reply(URL, body="Saved"), reply(URL, body="Saved"), FetchError("Slow")]
    client = Scripted(lambda _sent: answers.pop(0))
    out = await HANDLERS["upload"]({"url": URL}, client)
    assert len(out.issues) == 1
    assert out.warnings == ["Slow"]
