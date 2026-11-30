"""b.graphql, b.grpc, b.websocket and b.smuggle from scripted servers."""

import json
import struct
from typing import Any, cast

import pytest
from tests.analyzer_helpers import Answer, GetOnly, Scripted, Sent, reply, spoken

from app.tools.analyzers import HANDLERS
from app.tools.analyzers.apis import (
    EVIL_ORIGIN,
    REFLECTION_PATHS,
    fields,
    grpc_frames,
    listed_services,
    parse_head,
    varint,
)
from app.tools.analyzers.fetch import Exchange, FetchError
from app.tools.parsers.schema import Confidence, Severity

URL = "https://api.example.com/graphql"


def refs(out: object) -> set[str | None]:
    return {i.reference for i in out.issues}  # type: ignore[attr-defined]


# ---- graphql


def graphql_site(
    *,
    introspection: bool,
    suggestions: bool = False,
    batching: bool = False,
    aliases: bool = False,
    get: bool = False,
) -> Scripted:
    def script(sent: Sent) -> Answer:  # noqa: PLR0911
        if sent.method == "GET":
            return reply(URL, body='{"data":{"__typename":"Query"}}' if get else "Not found")
        payload: Any = json.loads(sent.body or b"null")
        if isinstance(payload, list):
            batch: list[object] = [{"data": {}} for _ in cast("list[object]", payload)]
            return reply(URL, body=json.dumps(batch if batching else {"errors": []}))
        query = payload["query"]
        if "__schema" in query:
            if introspection:
                types = [
                    {"name": "Query"},
                    {"name": "__Type"},
                    {"name": "AdminToken"},
                    {"name": "User"},
                ]
                return reply(URL, body=json.dumps({"data": {"__schema": {"types": types}}}))
            return reply(URL, body='{"errors":[{"message":"introspection disabled"}]}')
        if "__typenam}" in query:
            text = (
                'Cannot query field "__typenam". Did you mean "__typename"?'
                if suggestions
                else "no"
            )
            return reply(URL, body=json.dumps({"errors": [{"message": text}]}))
        if query.count("__typename") > 2:
            data = {f"a{i}": "Query" for i in range(60)} if aliases else {"a0": "Query"}
            return reply(URL, body=json.dumps({"data": data}))
        return reply(URL, body='{"data":{"__typename":"Query"}}')

    return Scripted(script)


async def test_a_graphql_endpoint_with_everything_on_is_reported_in_full() -> None:
    client = graphql_site(introspection=True, batching=True, aliases=True, get=True)
    out = await HANDLERS["graphql"]({"url": URL}, client)
    assert refs(out) == {
        "graphql:introspection",
        "graphql:sensitive-types",
        "graphql:batching",
        "graphql:aliases",
        "graphql:get-queries",
    }
    sensitive = next(i for i in out.issues if i.reference == "graphql:sensitive-types")
    assert sensitive.evidence == "AdminToken"
    assert all(r.method in ("POST", "GET") for r in client.requests)


async def test_a_graphql_endpoint_with_introspection_off_may_still_suggest() -> None:
    out = await HANDLERS["graphql"](
        {"url": URL}, graphql_site(introspection=False, suggestions=True)
    )
    assert refs(out) == {"graphql:suggestions"}
    clean = await HANDLERS["graphql"]({"url": f"{URL}?x=1"}, graphql_site(introspection=False))
    assert clean.issues == []


async def test_a_clean_schema_without_sensitive_names_has_only_the_introspection_note() -> None:
    def script(sent: Sent) -> Answer:
        if sent.method == "GET":
            return reply(URL, 404, "Not found")
        if sent.body and sent.body.startswith(b"["):
            return reply(URL, body='{"errors":[]}')
        query = cast("dict[str, str]", json.loads(sent.body or b"{}")).get("query", "")
        if "__schema" in query:
            return reply(
                URL, body='{"data":{"__schema":{"types":[{"name":"Query"},{"bad":1},{"name":3}]}}}'
            )
        return reply(URL, body='{"data":{"__typename":"Query"}}')

    out = await HANDLERS["graphql"]({"url": URL}, Scripted(script))
    assert refs(out) == {"graphql:introspection"}


@pytest.mark.parametrize("body", ["<html>", "[1]", '{"hello":1}'])
async def test_an_address_that_is_not_graphql_is_said_so(body: str) -> None:
    out = await HANDLERS["graphql"]({"url": URL}, Scripted(reply(URL, body=body)))
    assert out.warnings == ["The address did not answer like GraphQL"]


async def test_a_graphql_request_that_is_refused_is_explained() -> None:
    out = await HANDLERS["graphql"]({"url": URL}, Scripted(FetchError("Not sent")))
    assert out.warnings == ["Not sent"]


# ---- grpc


def lengthy(number: int, content: bytes) -> bytes:
    return bytes([number << 3 | 2, len(content)]) + content


def reflection_body(*names: str) -> bytes:
    services = b"".join(lengthy(1, lengthy(1, n.encode())) for n in names)
    message = lengthy(6, services)
    return b"\x00" + struct.pack(">I", len(message)) + message


def test_protobuf_numbers_and_fields_are_read() -> None:
    assert varint(b"\xac\x02", 0) == (300, 2)
    assert fields(b"\x08\x96\x01\x12\x03abc\x19" + b"\0" * 8 + b"\x25" + b"\0" * 4) == [(2, b"abc")]
    assert grpc_frames(b"\x00\x00\x00\x00\x02hi\x00\x00") == [b"hi"]


@pytest.mark.parametrize("data", [b"\x80" * 11, b"\x12\x09ab", b"\x0b"])
def test_protobuf_that_is_not_protobuf_is_refused(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"varint|runs past|not used"):
        fields(data)


def test_services_are_read_from_a_reflection_answer() -> None:
    body = reflection_body("grpc.reflection.v1.ServerReflection", "shop.Orders")
    assert listed_services(body) == ["grpc.reflection.v1.ServerReflection", "shop.Orders"]
    other = lengthy(1, b"x")
    framed = b"\x00" + struct.pack(">I", len(other)) + other
    assert listed_services(framed + body) == ["grpc.reflection.v1.ServerReflection", "shop.Orders"]
    assert listed_services(b"") == []
    assert listed_services(b"\x00\x00\x00\x00\x02\x08\x01") == []


async def test_reflection_that_lists_services_is_reported() -> None:
    client = Scripted(reply(URL, body=reflection_body("grpc.health.v1.Health", "shop.Orders")))
    out = await HANDLERS["grpc"]({"url": "https://api.example.com/"}, client)
    (issue,) = out.issues
    assert issue.reference == "grpc:reflection"
    assert issue.evidence == "shop.Orders"
    sent = client.requests[0]
    assert sent.url == f"https://api.example.com{REFLECTION_PATHS[0]}"
    assert sent.headers["Content-Type"] == "application/grpc"
    assert sent.body == b"\x00\x00\x00\x00\x02\x3a\x00"


async def test_only_standard_services_are_still_listed() -> None:
    client = Scripted(reply(URL, body=reflection_body("grpc.health.v1.Health")))
    out = await HANDLERS["grpc"]({"url": "https://api.example.com"}, client)
    assert out.issues[0].evidence == "grpc.health.v1.Health"


async def test_the_older_reflection_path_is_tried_and_silence_is_explained() -> None:
    answers = [reply(URL, body="garbage\x80"), reply(URL, body=reflection_body("a.B"))]
    client = Scripted(lambda _sent: answers.pop(0))
    out = await HANDLERS["grpc"]({"url": "https://api.example.com"}, client)
    assert [r.url.removeprefix("https://api.example.com") for r in client.requests] == list(
        REFLECTION_PATHS
    )
    assert refs(out) == {"grpc:reflection"}
    none = await HANDLERS["grpc"]({"url": "https://api.example.com"}, Scripted(reply(URL, 200)))
    assert none.issues == []
    assert "No gRPC reflection answer" in none.warnings[0]
    failed = await HANDLERS["grpc"](
        {"url": "https://api.example.com"}, Scripted(FetchError("Not sent"))
    )
    assert failed.warnings == ["Not sent"]


# ---- websocket and streams


def handshake(status: int, *headers: str) -> bytes:
    return ("\r\n".join([f"HTTP/1.1 {status} X", *headers]) + "\r\n\r\n").encode()


def origin_of(payload: bytes) -> str | None:
    for line in payload.decode().split("\r\n"):
        if line.lower().startswith("origin:"):
            return line.split(":", 1)[1].strip()
    return None


def test_a_raw_answer_is_split_into_status_and_headers() -> None:
    assert parse_head(handshake(200, "Content-Type: text/plain")) == (
        200,
        {"content-type": "text/plain"},
    )
    assert parse_head(b"SSH-2.0-OpenSSH") == (0, {})


async def test_a_socket_that_opens_for_any_origin_is_hijackable() -> None:
    client = Scripted(wire_script=lambda _payload: spoken(handshake(101)))
    out = await HANDLERS["websocket"]({"url": "https://app.example.com/ws"}, client)
    (issue,) = out.issues
    assert (issue.reference, issue.severity) == ("websocket:cross-origin", Severity.HIGH)
    assert issue.confidence is Confidence.CERTAIN
    assert [origin_of(p) for p in client.payloads] == [
        "https://app.example.com",
        EVIL_ORIGIN,
        None,
    ]
    assert b"Sec-WebSocket-Version: 13" in client.payloads[0]


async def test_a_socket_that_checks_origin_is_clean_and_one_without_origin_is_noted() -> None:
    def strict(payload: bytes) -> Exchange | FetchError:
        return spoken(handshake(101 if origin_of(payload) == "https://app.example.com" else 403))

    out = await HANDLERS["websocket"](
        {"url": "https://app.example.com/ws"}, Scripted(wire_script=strict)
    )
    assert out.issues == []

    def lax_about_none(payload: bytes) -> Exchange | FetchError:
        return spoken(handshake(403 if origin_of(payload) == EVIL_ORIGIN else 101))

    out = await HANDLERS["websocket"](
        {"url": "https://app.example.com/ws?a=1"}, Scripted(wire_script=lax_about_none)
    )
    assert refs(out) == {"websocket:no-origin"}


async def test_a_cleartext_socket_is_flagged() -> None:
    client = Scripted(wire_script=lambda _p: spoken(handshake(101)))
    out = await HANDLERS["websocket"]({"url": "http://app.example.com/ws"}, client)
    assert "websocket:cleartext" in refs(out)


async def test_an_address_that_is_not_a_socket_is_said_so_and_a_failure_is_explained() -> None:
    client = Scripted(wire_script=lambda _p: spoken(handshake(404)))
    out = await HANDLERS["websocket"]({"url": "https://app.example.com/"}, client)
    assert out.warnings == ["The address did not open a WebSocket"]
    failed = Scripted(wire_script=lambda _p: FetchError("Not sent"))
    out = await HANDLERS["websocket"]({"url": "https://app.example.com/"}, failed)
    assert out.warnings == ["Not sent"]


@pytest.mark.parametrize(
    ("headers", "rule"),
    [
        (
            ["Content-Type: text/event-stream", f"Access-Control-Allow-Origin: {EVIL_ORIGIN}"],
            "stream-cross-origin",
        ),
        (
            ["Content-Type: text/event-stream", "Access-Control-Allow-Origin: null"],
            "stream-cross-origin",
        ),
        (
            [
                "Content-Type: text/event-stream",
                "Access-Control-Allow-Origin: *",
                "Access-Control-Allow-Credentials: true",
            ],
            "stream-cross-origin",
        ),
        (["Content-Type: text/event-stream"], "stream-open"),
    ],
)
async def test_an_event_stream_is_judged_by_its_cors_policy(headers: list[str], rule: str) -> None:
    client = Scripted(wire_script=lambda _p: spoken(handshake(200, *headers)))
    out = await HANDLERS["websocket"](
        {"url": "https://app.example.com/events", "kind": "stream"}, client
    )
    assert refs(out) == {f"websocket:{rule}"}
    assert b"Accept: text/event-stream" in client.payloads[0]


async def test_a_page_that_is_not_a_stream_has_nothing() -> None:
    client = Scripted(wire_script=lambda _p: spoken(handshake(200, "Content-Type: text/html")))
    out = await HANDLERS["websocket"]({"url": "https://app.example.com/", "kind": "stream"}, client)
    assert out.issues == []


# ---- smuggle


def smuggle_server(*, hangs_on: tuple[str, ...]) -> Scripted:
    def script(payload: bytes) -> Exchange | FetchError:
        if payload.startswith(b"GET"):
            return spoken(b"HTTP/1.1 200 OK\r\n\r\nhi")
        kind = "CL.TE" if b"Content-Length: 4" in payload else "TE.CL"
        if kind in hangs_on:
            return spoken(b"", 5.0, timed_out=True)
        return spoken(b"HTTP/1.1 400 Bad Request\r\n\r\n")

    return Scripted(wire_script=script)


@pytest.mark.parametrize("kind", ["CL.TE", "TE.CL"])
async def test_a_hang_that_repeats_is_a_smuggling_suspicion(kind: str) -> None:
    client = smuggle_server(hangs_on=(kind,))
    out = await HANDLERS["smuggle"]({"url": "https://app.example.com/a?b=1"}, client)
    (issue,) = out.issues
    assert issue.reference == f"smuggle:{kind.lower().replace('.', '-')}"
    assert issue.confidence is Confidence.TENTATIVE
    assert client.payloads[0].startswith(b"GET /a?b=1 HTTP/1.1")
    assert b"Transfer-Encoding: chunked\r\nContent-Length:" in client.payloads[1]


async def test_a_server_that_answers_every_probe_is_clean_and_one_hang_alone_is_not_enough() -> (
    None
):
    clean = smuggle_server(hangs_on=())
    assert (await HANDLERS["smuggle"]({"url": "https://app.example.com/"}, clean)).issues == []
    assert len(clean.payloads) == 3
    state = {"n": 0}

    def once(payload: bytes) -> Exchange | FetchError:
        if payload.startswith(b"GET"):
            return spoken(b"HTTP/1.1 200 OK\r\n\r\n")
        state["n"] += 1
        return (
            spoken(b"", 5.0, timed_out=True)
            if state["n"] == 1
            else spoken(b"HTTP/1.1 400 X\r\n\r\n")
        )

    out = await HANDLERS["smuggle"]({"url": "https://app.example.com/"}, Scripted(wire_script=once))
    assert out.issues == []


async def test_timing_means_nothing_when_a_plain_request_is_not_answered() -> None:
    for answer in (spoken(b"", 5.0, timed_out=True), spoken(b"")):
        out = await HANDLERS["smuggle"](
            {"url": "https://app.example.com/"}, Scripted(wire_script=lambda _p, a=answer: a)
        )  # type: ignore[misc]
        assert out.warnings == [
            "The server did not answer a plain request, so timing means nothing"
        ]
    failed = await HANDLERS["smuggle"](
        {"url": "https://app.example.com/"}, Scripted(wire_script=lambda _p: FetchError("Not sent"))
    )
    assert failed.warnings == ["Not sent"]


async def test_a_tool_that_needs_raw_bytes_refuses_a_client_that_cannot() -> None:
    for name in ("smuggle", "websocket"):
        with pytest.raises(FetchError, match="raw bytes"):
            await HANDLERS[name]({"url": "https://app.example.com/"}, GetOnly())
