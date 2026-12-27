"""theHarvester's plain-text report, printed to standard output: the names, addresses and hosts
it collected from public sources.

theHarvester has no machine-readable report on standard output (`-f` writes one to a file the
runner never sees), so its text is read instead: a header line for each kind of thing it looked
for, "[*] <Kind> found: <n>", a dashed rule, then one item a line until the next header or a blank
line."""

import re

from app.tools.parsers.base import Collector, ParseError, clip, text_of
from app.tools.parsers.schema import Issue, Severity, ToolResult

_HEADER = re.compile(r"^\[\*\] (?P<kind>Hosts|IPs|Emails|People|ASNS) found: (?P<count>\d+)\s*$")
_RULE = re.compile(r"^-+$")
_TAGS = {"Hosts": "subdomain", "IPs": "ip", "Emails": "email", "People": "person", "ASNS": "asn"}


def _sections(text: str) -> dict[str, list[str]]:
    """Every section theHarvester printed, by kind, in the order it listed them."""
    lines = text.splitlines()
    sections: dict[str, list[str]] = {}
    kind: str | None = None
    for line in lines:
        header = _HEADER.match(line)
        if header is not None:
            kind = str(header["kind"])
            sections[kind] = []
            continue
        if kind is None or _RULE.match(line):
            continue
        if not line.strip():
            kind = None
            continue
        sections[kind].append(line.strip())
    return sections


def parse_theharvester_text(data: bytes) -> ToolResult:
    """One issue for each kind of thing theHarvester found, listing what it found as evidence."""
    text = text_of(data)
    if "found" not in text and "No " not in text:
        raise ParseError("The output is not a theHarvester report")
    sections = _sections(text)
    found = Collector()
    issues: list[Issue] = []
    for kind, items in sections.items():
        if not items:
            continue
        found.add(
            issues,
            Issue(
                title=f"{len(items)} {kind.lower()} found",
                severity=Severity.INFO,
                target=clip(", ".join(items[:20]), 2000),
                evidence=clip("\n".join(items), 4000),
                tags=["osint", _TAGS[kind]],
            ),
        )
    return ToolResult(
        tool="p.osint",
        parser="theharvester_text",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )
