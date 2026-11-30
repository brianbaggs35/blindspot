"""b.jsstatic and b.wasm: a quick, offline look at JavaScript and WebAssembly a site serves.

Neither tool runs anything. JavaScript is matched with regular expressions, never executed; a
WASM module is only parsed into its sections (types, imports, exports), never instantiated.
"""

import re
from collections.abc import Mapping
from typing import Final

from app.tools.analyzers.common import finding, result
from app.tools.analyzers.fetch import Fetcher, FetchError
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

MAX_SOURCE: Final = 2 * 1024 * 1024
TOOL_WASM: Final = "b.wasm"

# ---- javascript

SECRET_PATTERNS: Final = {
    "aws-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "google-key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "stripe-live-key": re.compile(r"\bsk_live_[0-9A-Za-z]{20,}\b"),
    "slack-token": re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"),
    "generic-secret": re.compile(
        r"""(?:api[_-]?key|secret|token|password)["']?\s*[:=]\s*["'][A-Z0-9_\-/+=]{16,}["']""",
        re.IGNORECASE,
    ),
}
DANGEROUS_CALLS: Final = {
    "eval": re.compile(r"\beval\s*\("),
    "new-function": re.compile(r"\bnew\s+Function\s*\("),
    "document-write": re.compile(r"\bdocument\.write(?:ln)?\s*\("),
    "insecure-random": re.compile(r"\bMath\.random\s*\("),
}
POSTMESSAGE_LISTEN: Final = re.compile(r"addEventListener\s*\(\s*['\"]message['\"]")
ORIGIN_CHECK: Final = re.compile(r"\.origin\b")
POSTMESSAGE_SEND: Final = re.compile(r"\.postMessage\s*\([^,]+,\s*['\"]\*['\"]")
SOURCE_MAP: Final = re.compile(r"//[#@]\s*sourceMappingURL=(\S+)")
CLEARTEXT_URL: Final = re.compile(r"""["'](http://[^"'\s]{4,}?)["']""")
LOCALHOST = re.compile(r"localhost|127\.0\.0\.1|0\.0\.0\.0", re.IGNORECASE)


def _window(text: str, index: int, radius: int = 60) -> str:
    return text[max(0, index - radius) : index + radius].replace("\n", " ").strip()


def secret_issues(url: str, text: str) -> list[Issue]:
    found: list[Issue] = []
    for name, pattern in SECRET_PATTERNS.items():
        match = pattern.search(text)
        if match is None:
            continue
        found.append(
            finding(
                "jsstatic",
                "secret",
                f"A {name.replace('-', ' ')} looks like it is in the script",
                Severity.HIGH,
                "A secret shipped to the browser is available to every visitor. Remove it and "
                "treat it as leaked: rotate it.",
                target=url,
                evidence=f"{name} near: {_window(text, match.start())[:120]}",
                confidence=Confidence.TENTATIVE,
            )
        )
    return found


def call_issues(url: str, text: str) -> list[Issue]:
    found = [
        finding(
            "jsstatic",
            name,
            f"The script uses {name.replace('-', ' ')}",
            Severity.MEDIUM
            if name in ("eval", "new-function", "document-write")
            else Severity.INFO,
            {
                "eval": "Running text as code makes any value that reaches it a code "
                "execution bug.",
                "new-function": "The Function constructor runs text as code, like eval.",
                "document-write": "Writing to the document with unescaped input is a classic "
                "DOM XSS sink.",
                "insecure-random": "Math.random() is not meant for anything security-sensitive "
                "(a token, a password, a key). Use crypto.getRandomValues.",
            }[name],
            target=url,
            evidence=_window(text, match.start())[:200],
        )
        for name, pattern in DANGEROUS_CALLS.items()
        if (match := pattern.search(text)) is not None
    ]
    if POSTMESSAGE_SEND.search(text):
        found.append(
            finding(
                "jsstatic",
                "postmessage-any-origin",
                "A message is posted to any origin ('*')",
                Severity.LOW,
                "Any frame, including one an attacker controls, receives the message. Name "
                "the target origin.",
                target=url,
            )
        )
    listens = POSTMESSAGE_LISTEN.search(text)
    if listens and not ORIGIN_CHECK.search(text[listens.start() : listens.start() + 500]):
        found.append(
            finding(
                "jsstatic",
                "postmessage-no-origin-check",
                "A message listener does not look like it checks the sender's origin",
                Severity.MEDIUM,
                "Without checking event.origin, any page can send this listener a message, "
                "which is how cross-origin postMessage attacks work. This is a text match, "
                "not proof; read the handler.",
                target=url,
                confidence=Confidence.TENTATIVE,
            )
        )
    return found


def source_map_issue(url: str, text: str) -> Issue | None:
    match = SOURCE_MAP.search(text)
    if match is None:
        return None
    return finding(
        "jsstatic",
        "source-map",
        "The script points at a source map",
        Severity.INFO,
        "A source map can hand out the original source, comments and file layout if it is "
        "served. Check that the map (and the source it names) is not reachable in production.",
        target=url,
        evidence=match.group(1)[:300],
    )


def internal_address_issues(url: str, text: str) -> list[Issue]:
    found: list[Issue] = []
    for match in list(CLEARTEXT_URL.finditer(text))[:5]:
        address = match.group(1)
        found.append(
            finding(
                "jsstatic",
                "internal-address" if LOCALHOST.search(address) else "plain-http-address",
                "An internal-looking address is in the script"
                if LOCALHOST.search(address)
                else "A plain HTTP address is in the script",
                Severity.LOW,
                "A hostname meant for development or an internal network can end up shipped "
                "to every visitor."
                if LOCALHOST.search(address)
                else "A request to this address is not encrypted.",
                target=url,
                evidence=address,
            )
        )
    return found


async def jsstatic(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is the script's address."""
    url = str(values["url"])
    try:
        page = await fetcher.get(url)
    except FetchError as error:
        return result("b.jsstatic", [], warnings=[str(error)])
    text = page.text()[:MAX_SOURCE]
    issues = [
        *secret_issues(url, text),
        *call_issues(url, text),
        *internal_address_issues(url, text),
    ]
    if (issue := source_map_issue(url, text)) is not None:
        issues.append(issue)
    return result("b.jsstatic", issues)


# ---- wasm

WASM_MAGIC: Final = b"\x00asm"
SECTIONS: Final = {
    0: "custom",
    1: "type",
    2: "import",
    3: "function",
    4: "table",
    5: "memory",
    6: "global",
    7: "export",
    8: "start",
    9: "element",
    10: "code",
    11: "data",
}
RISKY_IMPORTS: Final = {
    "fd_write": "writes to a file descriptor",
    "proc_exit": "can end the process",
    "path_open": "opens a file by path",
    "sock_accept": "accepts a network connection",
    "random_get": "reads randomness from the host",
}
MAX_MEMORY_PAGES: Final = 65536  # 4 GiB, the format's own ceiling


def read_u32(data: bytes, at: int) -> int:
    return int.from_bytes(data[at : at + 4], "little")


def read_leb128(data: bytes, at: int) -> tuple[int, int]:
    """An unsigned LEB128 integer, and where the next one starts."""
    value = shift = 0
    while True:
        if at >= len(data):
            raise ValueError("A number runs past the end of the module")
        byte = data[at]
        value |= (byte & 0x7F) << shift
        at += 1
        if not byte & 0x80:
            return value, at
        shift += 7


def read_name(data: bytes, at: int) -> tuple[str, int]:
    size, at = read_leb128(data, at)
    return data[at : at + size].decode("utf-8", "replace"), at + size


def sections(data: bytes) -> list[tuple[int, bytes]]:
    """The module's sections as (id, contents). Raises `ValueError` for anything that is not a
    well-formed module."""
    if data[:4] != WASM_MAGIC:
        raise ValueError("Not a WebAssembly module (bad magic bytes)")
    if read_u32(data, 4) != 1:
        raise ValueError("Not version 1 of the WebAssembly binary format")
    found: list[tuple[int, bytes]] = []
    at = 8
    while at < len(data):
        section_id = data[at]
        size, at = read_leb128(data, at + 1)
        if at + size > len(data):
            raise ValueError("A section runs past the end of the module")
        found.append((section_id, data[at : at + size]))
        at += size
    return found


def import_names(content: bytes) -> list[tuple[str, str]]:
    """The (module, name) of every entry an import section lists."""
    count, at = read_leb128(content, 0)
    names: list[tuple[str, str]] = []
    for _ in range(count):
        module, at = read_name(content, at)
        name, at = read_name(content, at)
        names.append((module, name))
        at += 1  # the import's kind, a single byte
        kind = content[at - 1]
        if kind == 0:  # a function: one type index follows
            _, at = read_leb128(content, at)
        elif kind == 2:  # a memory: limits (a flag byte, then one or two LEB128 counts)
            flags = content[at]
            at += 1
            _, at = read_leb128(content, at)
            if flags & 1:
                _, at = read_leb128(content, at)
        else:
            raise ValueError("An import kind this reader does not expect")
    return names


def memory_limits(content: bytes) -> tuple[int, int | None]:
    """The minimum and, if the module gives one, the maximum size of the first memory, in pages."""
    _, at = read_leb128(content, 0)
    flags = content[at]
    minimum, at = read_leb128(content, at + 1)
    if not flags & 1:
        return minimum, None
    maximum, _ = read_leb128(content, at)
    return minimum, maximum


def wasm_issues(url: str, data: bytes) -> list[Issue]:
    """What a module's sections say. Anything this reader cannot make sense of is skipped rather
    than guessed at, since reading further would need the index it could not place."""
    found: list[Issue] = []
    by_id: dict[int, bytes] = {}
    for section_id, content in sections(data):
        by_id.setdefault(section_id, content)
    if (content := by_id.get(2)) is not None:
        try:
            risky: list[str] = sorted(
                {name for _, name in import_names(content) if name in RISKY_IMPORTS}
            )
        except ValueError:
            risky = []
        if risky:
            found.append(
                finding(
                    "wasm",
                    "risky-imports",
                    "The module imports host functions that touch files, processes or the network",
                    Severity.MEDIUM,
                    "Each of these calls out to the host, which is where WebAssembly's "
                    "sandbox ends: " + "; ".join(f"{n} {RISKY_IMPORTS[n]}" for n in risky),
                    target=url,
                    evidence=", ".join(risky),
                )
            )
    if 0 in by_id:
        found.append(
            finding(
                "wasm",
                "debug-names",
                "The module ships a name section",
                Severity.INFO,
                "Function and local names make the module far easier to read than compiled "
                "code normally is; strip it from a release build unless that is intended.",
                target=url,
            )
        )
    if (content := by_id.get(5)) is not None:
        try:
            minimum, maximum = memory_limits(content)
        except ValueError:
            minimum = maximum = None
        if maximum is None and minimum is not None:
            found.append(
                finding(
                    "wasm",
                    "unbounded-memory",
                    "The module's memory has no maximum size",
                    Severity.LOW,
                    "Nothing stops it from growing until the host runs out of memory. Set a "
                    "maximum.",
                    target=url,
                    evidence=f"minimum {minimum} pages",
                )
            )
    return found


async def wasm(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url` is the module's address."""
    url = str(values["url"])
    try:
        page = await fetcher.get(url)
    except FetchError as error:
        return result(TOOL_WASM, [], warnings=[str(error)])
    try:
        issues = wasm_issues(url, page.body)
    except ValueError as error:
        return result(TOOL_WASM, [], warnings=[str(error)])
    return result(TOOL_WASM, issues)
