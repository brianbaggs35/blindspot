"""b.graphql, b.grpc, b.websocket and b.smuggle: the API styles a plain page scan does not read.

GraphQL and gRPC are asked their own questions (what is the schema; which services are listed).
A WebSocket or event-stream endpoint is asked to open from another origin. Request smuggling is
looked for with timing alone, on connections of its own, and says so when it is only a suspicion.
"""

import base64
import json
import re
import secrets
import struct
from collections.abc import Mapping
from typing import Final
from urllib.parse import quote, urlsplit

from app.tools.analyzers.common import finding, requester, result, wire
from app.tools.analyzers.fetch import Exchange, Fetched, Fetcher, FetchError, Requester
from app.tools.parsers.base import as_list, as_object
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

TOOL_GRAPHQL: Final = "b.graphql"
TOOL_GRPC: Final = "b.grpc"
TOOL_WEBSOCKET: Final = "b.websocket"
TOOL_SMUGGLE: Final = "b.smuggle"
CONNECTION_CLOSE: Final = "Connection: close"

# ---- graphql

SENSITIVE_TYPES: Final = re.compile(r"password|secret|token|credential|apikey|admin|internal", re.I)
ALIASES: Final = 60
JSON_HEADERS: Final = {"Content-Type": "application/json", "Accept": "application/json"}


def _load(answer: Fetched) -> object:
    """The JSON an answer holds, or None."""
    try:
        return json.loads(answer.text())
    except ValueError, RecursionError:
        return None


def _data(answer: Fetched) -> dict[str, object] | None:
    return as_object(_load(answer))


async def _ask(client: Requester, url: str, query: str | list[str]) -> Fetched:
    payload = [{"query": q} for q in query] if isinstance(query, list) else {"query": query}
    return await client.request("POST", url, JSON_HEADERS, json.dumps(payload).encode())


def type_names(document: Mapping[str, object]) -> list[str]:
    """The type names an introspection answer lists."""
    schema = as_object((as_object(document.get("data")) or {}).get("__schema")) or {}
    names = [as_object(t) or {} for t in as_list(schema.get("types")) or []]
    return [str(n["name"]) for n in names if isinstance(n.get("name"), str)]


def _append(issues: list[Issue], issue: Issue | None) -> None:
    if issue is not None:
        issues.append(issue)


def _introspection_issues(names: list[str], url: str) -> list[Issue]:
    custom = [n for n in names if not n.startswith("__")]
    issues = [
        finding(
            "graphql",
            "introspection",
            "Introspection is on",
            Severity.LOW,
            "Anyone can list every type and field, which is the whole map of the API. "
            "Turn it off outside development.",
            target=url,
            evidence=f"{len(custom)} types",
        )
    ]
    sensitive = sorted(n for n in custom if SENSITIVE_TYPES.search(n))[:10]
    if sensitive:
        issues.append(
            finding(
                "graphql",
                "sensitive-types",
                "The schema has types with sensitive-sounding names",
                Severity.INFO,
                "Look at who can query them.",
                target=url,
                evidence=", ".join(sensitive),
            )
        )
    return issues


def _suggestion_issue(hint: Fetched, url: str) -> Issue | None:
    if "did you mean" not in hint.text().lower():
        return None
    return finding(
        "graphql",
        "suggestions",
        "A misspelt field gets a suggestion",
        Severity.LOW,
        "Introspection is off, but the error names the nearest real field, so "
        "the schema can still be guessed one field at a time.",
        target=url,
    )


def _batching_issue(batch: list[object] | None, url: str) -> Issue | None:
    if batch is None or len(batch) != 2:
        return None
    return finding(
        "graphql",
        "batching",
        "Several queries can be sent in one request",
        Severity.INFO,
        "Batching lets a client try many passwords or codes in one request, past "
        "a limit that counts requests.",
        target=url,
    )


def _aliasing_issue(aliased: Mapping[str, object] | None, url: str) -> Issue | None:
    if aliased is None or len(aliased) != ALIASES:
        return None
    return finding(
        "graphql",
        "aliases",
        f"{ALIASES} aliases of one field were all answered",
        Severity.INFO,
        "With no limit on aliases, one request can repeat an expensive field or a "
        "login attempt many times.",
        target=url,
    )


def _get_query_issue(over_get: Fetched, url: str) -> Issue | None:
    if "__typename" not in over_get.text() or over_get.status != 200:
        return None
    return finding(
        "graphql",
        "get-queries",
        "Queries are accepted in the address",
        Severity.LOW,
        "A query that can be sent with GET can be sent by a form or an image on "
        "another site, and ends up in logs and the Referer header.",
        target=url,
    )


async def graphql(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is the GraphQL endpoint."""
    client = requester(fetcher)
    url = str(values["url"])
    try:
        document = _data(await _ask(client, url, "{__typename}"))
        if document is None or ("data" not in document and "errors" not in document):
            return result(TOOL_GRAPHQL, [], warnings=["The address did not answer like GraphQL"])
        introspection = _data(await _ask(client, url, "{__schema{types{name}}}")) or {}
        names = type_names(introspection)
        if names:
            issues = _introspection_issues(names, url)
        else:
            hint = await _ask(client, url, "{__typenam}")
            issue = _suggestion_issue(hint, url)
            issues = [issue] if issue else []
        batch = as_list(_load(await _ask(client, url, ["{__typename}"] * 2)))
        _append(issues, _batching_issue(batch, url))
        many = " ".join(f"a{i}:__typename" for i in range(ALIASES))
        aliased = as_object((_data(await _ask(client, url, "{" + many + "}")) or {}).get("data"))
        _append(issues, _aliasing_issue(aliased, url))
        over_get = await client.get(
            f"{url}{'&' if '?' in url else '?'}query={quote('{__typename}')}"
        )
        _append(issues, _get_query_issue(over_get, url))
    except FetchError as error:
        return result(TOOL_GRAPHQL, [], warnings=[str(error)])
    return result(TOOL_GRAPHQL, issues)


# ---- grpc

REFLECTION_PATHS: Final = (
    "/grpc.reflection.v1.ServerReflection/ServerReflectionInfo",
    "/grpc.reflection.v1alpha.ServerReflection/ServerReflectionInfo",
)
GRPC_HEADERS: Final = {"Content-Type": "application/grpc", "TE": "trailers"}
MAX_VARINT_BYTES: Final = 10


def varint(data: bytes, at: int) -> tuple[int, int]:
    """The number a protobuf varint holds, and where the next field starts."""
    value = shift = 0
    for index in range(at, min(len(data), at + MAX_VARINT_BYTES)):
        value |= (data[index] & 0x7F) << shift
        if not data[index] & 0x80:
            return value, index + 1
        shift += 7
    raise ValueError("Not a protobuf varint")


def fields(data: bytes) -> list[tuple[int, bytes]]:
    """The length-delimited fields of a protobuf message as (field number, bytes). Other kinds of
    field are skipped. A message that does not parse raises `ValueError`."""
    found: list[tuple[int, bytes]] = []
    at = 0
    while at < len(data):
        tag, at = varint(data, at)
        kind = tag & 7
        if kind == 0:
            _, at = varint(data, at)
        elif kind == 2:
            size, at = varint(data, at)
            if at + size > len(data):
                raise ValueError("A field runs past the end")
            found.append((tag >> 3, data[at : at + size]))
            at += size
        elif kind == 1:
            at += 8
        elif kind == 5:
            at += 4
        else:
            raise ValueError("A protobuf type that is not used here")
    return found


def grpc_frames(body: bytes) -> list[bytes]:
    """The messages in a gRPC body: a flag byte and a four-byte length before each."""
    messages: list[bytes] = []
    at = 0
    while at + 5 <= len(body):
        (size,) = struct.unpack(">I", body[at + 1 : at + 5])
        messages.append(body[at + 5 : at + 5 + size])
        at += 5 + size
    return messages


def listed_services(body: bytes) -> list[str]:
    """The service names in a reflection answer (`list_services_response`, field 6)."""
    names: list[str] = []
    for message in grpc_frames(body):
        for number, content in fields(message):
            if number == 6:
                names += [
                    name.decode("utf-8", "replace")
                    for _, service in fields(content)
                    for inner, name in fields(service)
                    if inner == 1
                ]
    return names


async def grpc(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is the server's address. Reflection is asked for over HTTP/2."""
    client = requester(fetcher)
    base = str(values["url"]).rstrip("/")
    request = b"\x3a\x00"  # ServerReflectionRequest { list_services = "" }
    framed = b"\x00" + struct.pack(">I", len(request)) + request
    try:
        for path in REFLECTION_PATHS:
            answer = await client.request("POST", f"{base}{path}", GRPC_HEADERS, framed)
            try:
                services = listed_services(answer.body)
            except ValueError:
                continue
            if services:
                custom = [s for s in services if not s.startswith("grpc.")]
                return result(
                    TOOL_GRPC,
                    [
                        finding(
                            "grpc",
                            "reflection",
                            "gRPC reflection lists the services",
                            Severity.LOW,
                            "Anyone can ask the server for every service and method it has. "
                            "Turn reflection off outside development.",
                            target=f"{base}{path}",
                            evidence=", ".join(custom[:20]) or ", ".join(services[:20]),
                        )
                    ],
                )
    except FetchError as error:
        return result(TOOL_GRPC, [], warnings=[str(error)])
    return result(
        TOOL_GRPC,
        [],
        warnings=["No gRPC reflection answer (it may be off, or not gRPC over HTTPS)"],
    )


# ---- websocket and event streams

EVIL_ORIGIN: Final = "https://blindspot-origin-probe.invalid"


def raw_http(method: str, url: str, headers: list[str], body: bytes = b"") -> bytes:
    """An HTTP/1.1 request written by hand: the request line, the Host header, `headers` as given,
    and `body`."""
    parts = urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    lines = [f"{method} {path} HTTP/1.1", f"Host: {parts.netloc}", *headers]
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def upgrade_request(url: str, origin: str | None) -> bytes:
    """A WebSocket opening handshake as raw bytes."""
    key = base64.b64encode(secrets.token_bytes(16)).decode()
    headers = ["Upgrade: websocket", "Connection: Upgrade", f"Sec-WebSocket-Key: {key}"]
    headers.append("Sec-WebSocket-Version: 13")
    return raw_http("GET", url, [*headers, *([f"Origin: {origin}"] if origin else [])])


def event_request(url: str, origin: str) -> bytes:
    return raw_http(
        "GET", url, ["Accept: text/event-stream", f"Origin: {origin}", CONNECTION_CLOSE]
    )


def parse_head(data: bytes) -> tuple[int, dict[str, str]]:
    """The status and lower-cased headers at the start of a raw HTTP answer. 0 if it is not one."""
    head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1").split("\r\n")
    match = re.match(r"HTTP/\d(?:\.\d)? (\d{3})", head[0])
    if match is None:
        return 0, {}
    pairs = (line.partition(":") for line in head[1:])
    return int(match.group(1)), {k.strip().lower(): v.strip() for k, _, v in pairs}


def websocket_issues(url: str, home: Exchange, foreign: Exchange, none: Exchange) -> list[Issue]:
    """What the three handshakes say: the endpoint's own origin, another origin, and none."""
    own, _ = parse_head(home.data)
    other, _ = parse_head(foreign.data)
    nothing, _ = parse_head(none.data)
    found: list[Issue] = []
    if own != 101 and other != 101:
        return found
    if url.startswith("http://"):
        found.append(
            finding(
                "websocket",
                "cleartext",
                "The WebSocket is not encrypted (ws://)",
                Severity.MEDIUM,
                "Messages and cookies can be read and changed on the way. Use wss://.",
                target=url,
            )
        )
    if other == 101:
        found.append(
            finding(
                "websocket",
                "cross-origin",
                "The WebSocket opens for a page from another origin",
                Severity.HIGH,
                "The server does not check the Origin header, so a malicious page can open "
                "the socket with the visitor's cookies and read or send messages as them "
                "(cross-site WebSocket hijacking).",
                target=url,
                evidence=f"Origin: {EVIL_ORIGIN} -> 101 Switching Protocols",
                confidence=Confidence.CERTAIN,
            )
        )
    elif nothing == 101:
        found.append(
            finding(
                "websocket",
                "no-origin",
                "The WebSocket opens with no Origin header",
                Severity.INFO,
                "Browsers always send Origin, so this is not a hole by itself, but other "
                "clients are not stopped.",
                target=url,
            )
        )
    return found


def stream_issues(url: str, foreign: Exchange) -> list[Issue]:
    """Whether an event stream is open to a page from another origin, with cookies."""
    status, headers = parse_head(foreign.data)
    if status != 200 or "text/event-stream" not in headers.get("content-type", ""):
        return []
    allowed = headers.get("access-control-allow-origin", "")
    if allowed in (EVIL_ORIGIN, "null") or (
        allowed == "*" and headers.get("access-control-allow-credentials") == "true"
    ):
        return [
            finding(
                "websocket",
                "stream-cross-origin",
                "The event stream may be read by a page from another origin",
                Severity.HIGH,
                "The stream answers with a CORS policy that lets any site read it with the "
                "visitor's cookies.",
                target=url,
                evidence=f"Access-Control-Allow-Origin: {allowed}",
            )
        ]
    return [
        finding(
            "websocket",
            "stream-open",
            "The event stream opens for any origin's request",
            Severity.INFO,
            "A stream is read by script only if CORS allows it, which it does not here; "
            "check that it does not carry data meant for one user.",
            target=url,
        )
    ]


async def websocket(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is the endpoint, and `kind` `websocket` (the default) or `stream`."""
    channel = wire(fetcher)
    url = str(values["url"])
    origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
    try:
        if values.get("kind") == "stream":
            seen = await channel.exchange(
                url, event_request(url, EVIL_ORIGIN), wait=3.0, limit=4096
            )
            return result(TOOL_WEBSOCKET, stream_issues(url, seen))
        home = await channel.exchange(url, upgrade_request(url, origin), wait=3.0, limit=4096)
        foreign = await channel.exchange(
            url, upgrade_request(url, EVIL_ORIGIN), wait=3.0, limit=4096
        )
        none = await channel.exchange(url, upgrade_request(url, None), wait=3.0, limit=4096)
    except FetchError as error:
        return result(TOOL_WEBSOCKET, [], warnings=[str(error)])
    issues = websocket_issues(url, home, foreign, none)
    notes = (
        []
        if issues or parse_head(home.data)[0] == 101
        else ["The address did not open a WebSocket"]
    )
    return result(TOOL_WEBSOCKET, issues, warnings=notes)


# ---- smuggling

SMUGGLE_WAIT: Final = 5.0
# A front end that frames by Content-Length and a back end by Transfer-Encoding hang on the first;
# the reverse hangs on the second. Each leaves the receiver waiting for bytes that never come.
CL_TE_BODY: Final = b"1\r\nA\r\nX"
TE_CL_BODY: Final = b"0\r\n\r\nX"


def smuggle_request(url: str, body: bytes, length: int) -> bytes:
    headers = [
        CONNECTION_CLOSE,
        "Content-Type: application/x-www-form-urlencoded",
        "Transfer-Encoding: chunked",
        f"Content-Length: {length}",
    ]
    return raw_http("POST", url, headers, body)


def smuggle_issue(url: str, kind: str, front: str, back: str) -> Issue:
    return finding(
        "smuggle",
        kind.lower().replace(".", "-"),
        f"{kind} request smuggling is suspected",
        Severity.HIGH,
        f"A request with both Content-Length and Transfer-Encoding made the server hang, twice, "
        f"while a plain request was answered at once. That is what happens when the front end "
        f"uses {front} and the back end uses {back}, which lets one user's request be glued to "
        "the next user's. This is only a suspicion from timing: confirm it by hand.",
        target=url,
        confidence=Confidence.TENTATIVE,
    )


async def smuggle(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url`. HTTP/1.1 on a fresh connection, one request per connection, and the
    reverse-proxy order the attacker needs is tested first so a server with neither never gets
    the second probe."""
    channel = wire(fetcher)
    url = str(values["url"])
    ordinary = raw_http("GET", url, [CONNECTION_CLOSE])
    try:
        base = await channel.exchange(url, ordinary, wait=SMUGGLE_WAIT)
        if base.timed_out or not base.data:
            return result(
                TOOL_SMUGGLE,
                [],
                warnings=["The server did not answer a plain request, so timing means nothing"],
            )
        for kind, body, length, front, back in (
            ("CL.TE", CL_TE_BODY, 4, "Content-Length", "Transfer-Encoding"),
            ("TE.CL", TE_CL_BODY, 6, "Transfer-Encoding", "Content-Length"),
        ):
            first = await channel.exchange(
                url, smuggle_request(url, body, length), wait=SMUGGLE_WAIT
            )
            if not first.timed_out:
                continue
            again = await channel.exchange(
                url, smuggle_request(url, body, length), wait=SMUGGLE_WAIT
            )
            if again.timed_out:
                return result(TOOL_SMUGGLE, [smuggle_issue(url, kind, front, back)])
    except FetchError as error:
        return result(TOOL_SMUGGLE, [], warnings=[str(error)])
    return result(TOOL_SMUGGLE, [])
