"""b.oast from a scripted target. Nothing here can see an out-of-band interaction, so the tool
only checks what was sent and where."""

import pytest
from tests.analyzer_helpers import Answer, GetOnly, Scripted, Sent, reply

from app.tools.analyzers import HANDLERS
from app.tools.analyzers.fetch import FetchError
from app.tools.analyzers.oast import PROBE_HEADERS, probe_targets, xxe_body
from app.tools.parsers.schema import Confidence, Severity

URL = "https://app.example.com/"
HOST = "abc123.oast.fun"


def test_the_xxe_body_names_the_callback_host() -> None:
    body = xxe_body(HOST)
    assert f'SYSTEM "http://{HOST}/xxe"' in body
    assert body.endswith("<r>&x;</r>")


def test_probe_targets_cover_every_header_and_the_body_and_a_parameter() -> None:
    targets = probe_targets(HOST, "id")
    assert set(targets) == {f"header:{name}" for name in PROBE_HEADERS} | {
        "body:xml",
        "parameter:id",
    }
    assert all(HOST in value for value in targets.values())
    assert "parameter:id" not in probe_targets(HOST, None)


async def test_the_handler_sends_every_probe_and_reports_where() -> None:
    client = Scripted(reply(URL))
    out = await HANDLERS["oast"]({"url": URL, "callback": HOST, "parameter": "id"}, client)
    (issue,) = out.issues
    assert issue.reference == "oast:sent"
    assert issue.severity is Severity.INFO
    assert issue.confidence is Confidence.TENTATIVE
    assert HOST in (issue.detail or "") or HOST in issue.title
    sent = {f"header:{n}" for n in PROBE_HEADERS} | {"body:xml", "parameter:id"}
    assert set((issue.evidence or "").split(", ")) == sent
    methods = {r.method for r in client.requests}
    assert methods == {"GET", "POST"}
    post = next(r for r in client.requests if r.method == "POST")
    assert post.headers["Content-Type"] == "application/xml"
    assert HOST in (post.body or b"").decode()


async def test_without_a_parameter_only_the_headers_and_body_are_tried() -> None:
    client = Scripted(reply(URL))
    out = await HANDLERS["oast"]({"url": URL, "callback": HOST}, client)
    assert "parameter" not in (out.issues[0].evidence or "")
    assert len(client.requests) == len(PROBE_HEADERS) + 1


async def test_a_refusal_on_every_probe_is_explained() -> None:
    out = await HANDLERS["oast"]({"url": URL, "callback": HOST}, Scripted(FetchError("Not sent")))
    assert out.issues == []
    assert out.warnings
    assert all("Not sent" in w for w in out.warnings)


async def test_some_probes_refused_still_reports_the_rest() -> None:
    def script(sent: Sent) -> Answer:
        if sent.method == "POST":
            raise FetchError("Method not allowed")
        return reply(URL)

    out = await HANDLERS["oast"]({"url": URL, "callback": HOST}, Scripted(script))
    assert out.issues
    assert "body:xml" not in (out.issues[0].evidence or "")
    assert out.warnings == ["body:xml: Method not allowed"]


async def test_a_tool_that_needs_a_client_that_can_post_refuses_one_that_cannot() -> None:
    with pytest.raises(FetchError, match="more than a GET"):
        await HANDLERS["oast"]({"url": URL, "callback": HOST}, GetOnly())
