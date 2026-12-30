"""b.oracle and b.redos: how a server handles encrypted values, and how a pattern handles text.

`b.oracle` only detects: it changes bytes of a ciphertext and compares the answers, and never
decrypts anything. `b.redos` runs the pattern in a child process that is killed at a time limit,
so a pattern that never returns cannot hang the app.
"""

import asyncio
import base64
import re
import sys
from collections.abc import Mapping
from typing import Final
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from app.tools.analyzers.common import finding, result
from app.tools.analyzers.fetch import Fetched, Fetcher, FetchError
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

BLOCK: Final = 16
MAX_PATTERN: Final = 300
TOOL_ORACLE: Final = "b.oracle"
TOOL_REDOS: Final = "b.redos"
URL_SAFE: Final = str.maketrans("-_", "+/")
# ---- oracle


def _two_blocks(raw: bytes) -> bool:
    return len(raw) >= 2 * BLOCK and len(raw) % BLOCK == 0


def decode_ciphertext(value: str) -> tuple[bytes, str] | None:
    """The bytes of a ciphertext and the encoding they came in (`hex`, `base64` or `base64url`),
    or None if it is neither, or is too short to hold two blocks. `+` or `/` in the text means
    `base64`; `-` or `_` means `base64url`; with neither, both decode the same, so it is labelled
    `base64`."""
    if re.fullmatch(r"(?:[0-9a-fA-F]{2})+", value):
        raw = bytes.fromhex(value)
        if _two_blocks(raw):
            return raw, "hex"
    encoding = "base64url" if re.search(r"[-_]", value) else "base64"
    try:
        # One alphabet for both: Python is to stop reading `+` and `/` as URL-safe Base64.
        raw = base64.b64decode(value.translate(URL_SAFE) + "=" * (-len(value) % 4))
    except ValueError:
        return None
    return (raw, encoding) if _two_blocks(raw) else None


def encode_ciphertext(raw: bytes, encoding: str) -> str:
    if encoding == "hex":
        return raw.hex()
    if encoding == "base64url":
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return base64.b64encode(raw).decode()


def flip(raw: bytes, index: int) -> bytes:
    """`raw` with one byte changed."""
    changed = bytearray(raw)
    changed[index] ^= 0x55
    return bytes(changed)


def shape(response: Fetched) -> tuple[int, int]:
    """What distinguishes answers: the status and the body's length to the nearest few bytes."""
    return response.status, len(response.body) // 8


def oracle_issue(
    url: str, name: str, original: Fetched, early: Fetched, late: Fetched
) -> Issue | None:
    """A server that answers differently when the padding is wrong than when only the data is
    wrong tells the client which one it was. `early` has a byte changed in the first block (the
    padding stays right, the data is garbage); `late` in the next-to-last block (the padding of
    the last block is now probably wrong)."""
    if shape(early) == shape(late) or (
        shape(late) == shape(original) and shape(early) == shape(late)
    ):
        return None
    return finding(
        "oracle",
        "padding",
        f"The answers to {name} tell valid padding from invalid padding",
        Severity.HIGH,
        "Changing the data and changing the padding got different answers. That is a padding "
        "oracle: with enough requests the value can be decrypted and forged without the key. "
        "Return one error for everything, and authenticate the ciphertext (an AEAD mode).",
        target=url,
        evidence=f"original {shape(original)[0]}, data changed {shape(early)[0]}, "
        f"padding changed {shape(late)[0]}",
        confidence=Confidence.FIRM,
    )


def with_param(url: str, name: str, value: str) -> str:
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != name]
    return urlunsplit(parts._replace(query=urlencode([*pairs, (name, value)], quote_via=quote)))


async def oracle(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """The handler: `url`, `parameter` (a query parameter, or a cookie when `where` is `cookie`)
    and `value`, an encrypted value the server issued."""
    url = str(values["url"])
    name = str(values["parameter"])
    cookie = values.get("where") == "cookie"
    decoded = decode_ciphertext(str(values["value"]))
    if decoded is None:
        return result(
            TOOL_ORACLE,
            [],
            warnings=["The value is not hex or base64 of at least two 16-byte blocks"],
        )
    raw, encoding = decoded

    async def send(data: bytes) -> Fetched:
        text = encode_ciphertext(data, encoding)
        if cookie:
            return await fetcher.get(url, {"Cookie": f"{name}={text}"})
        return await fetcher.get(with_param(url, name, text))

    try:
        original = await send(raw)
        early = await send(flip(raw, 0))
        late = await send(flip(raw, len(raw) - BLOCK - 1))
    except FetchError as error:
        return result(TOOL_ORACLE, [], warnings=[str(error)])
    issue = oracle_issue(url, name, original, early, late)
    return result(TOOL_ORACLE, [issue] if issue else [])


# ---- redos

SIZES: Final = (12, 16, 20)
RUN_LIMIT_S: Final = 3.0
SLOW_S: Final = 0.5
GROWTH: Final = 6.0
# Text that makes a vulnerable pattern fail late: a run of one character, then one that ends it.
FILLERS: Final = ("a", "0", " ", "x", "-", ".", "/")
WORKER: Final = (
    "import re,sys,time\n"
    "pattern,text=sys.argv[1],sys.argv[2]\n"
    "start=time.perf_counter()\n"
    "re.compile(pattern).search(text)\n"
    "print(time.perf_counter()-start)\n"
)


async def time_match(pattern: str, text: str) -> float | None:
    """Seconds one search takes in a child process, or None if it did not finish in time."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-c",
        WORKER,
        pattern,
        text,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(), RUN_LIMIT_S)
    except TimeoutError:
        process.kill()
        await process.wait()
        return None
    try:
        return float(out.decode().strip())
    except ValueError:
        return None


async def attack(pattern: str, filler: str, sizes: tuple[int, ...]) -> str | None:
    """How the pattern behaves on `filler` runs of growing length: a description of the blowup, or
    None when time stays small and flat."""
    times: list[float] = []
    for size in sizes:
        taken = await time_match(pattern, filler * size + "!")
        if taken is None:
            return f"no answer in {RUN_LIMIT_S:.0f} s at length {size}"
        times.append(taken)
    if times[-1] >= SLOW_S or (times[-1] > 0.02 and times[-1] / max(times[-2], 1e-6) > GROWTH):
        return (
            "took "
            + ", ".join(f"{t:.2f} s" for t in times)
            + f" at lengths {', '.join(map(str, sizes))}"
        )
    return None


async def redos(values: Mapping[str, object], _fetcher: Fetcher) -> ToolResult:
    """The handler: `pattern` is a Python regular expression. Nothing is sent to any server."""
    pattern = str(values["pattern"])
    if len(pattern) > MAX_PATTERN:
        return result(
            TOOL_REDOS, [], warnings=[f"The pattern is longer than {MAX_PATTERN} characters"]
        )
    try:
        re.compile(pattern)
    except re.error as error:
        return result(
            TOOL_REDOS,
            [],
            warnings=[f"The pattern is not a valid regular expression: {error}"[:200]],
        )
    literal = [c for c in dict.fromkeys(pattern) if c.isalnum()][:2]
    for filler in (*FILLERS, *literal):
        found = await attack(pattern, filler, SIZES)
        if found:
            return result(
                TOOL_REDOS,
                [
                    finding(
                        "redos",
                        "backtracking",
                        "The pattern can take exponential time",
                        Severity.MEDIUM,
                        "A short input makes the pattern try a huge number of ways to match. "
                        "Where a visitor can supply the text it is matched against, a few "
                        "requests can keep a server busy (ReDoS). Rewrite it without nested "
                        "repeats, or use a linear-time engine.",
                        target=pattern[:200],
                        evidence=f"{filler!r} repeated: {found}",
                        confidence=Confidence.FIRM,
                    )
                ],
            )
    return result(TOOL_REDOS, [])
