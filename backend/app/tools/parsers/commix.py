"""commix's console output: the parameters it confirmed are injectable.

Like sqlmap, commix has no report format, so its text is read. It prints a block for each
injectable parameter between the line it is found on and the next, and says plainly when nothing
was injectable, which is why a run that found nothing and never said so is an error rather than a
clean result."""

import re

from app.tools.parsers.base import Collector, ParseError, text_of
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

_POINT = re.compile(r"^Parameter: (?P<name>.{1,100}?) \((?P<place>.{1,40})\)\s*$")
_FIELD = re.compile(r"^\s*\*\s*(?P<key>Technique|Type|Payload): (?P<value>.*)$")
_CLEAN = ("does not seem to be injectable", "do not appear to be injectable")


def _points(text: str) -> list[tuple[str, str, list[str]]]:
    found: list[tuple[str, str, list[str]]] = []
    for line in text.splitlines():
        if point := _POINT.match(line):
            found.append((point["name"], point["place"], []))
        elif found and (field := _FIELD.match(line)):
            found[-1][2].append(f"{field['key']}: {field['value']}")
    return found


def _issue(name: str, place: str, lines: list[str]) -> Issue:
    return Issue(
        title=f"Command injection in the {place} parameter {name}"[:300],
        severity=Severity.CRITICAL,
        confidence=Confidence.CERTAIN,
        detail="commix changed this parameter and the server ran what it sent.",
        evidence="\n".join(lines)[:4000],
        tags=["command-injection"],
    )


def parse_commix_text(data: bytes) -> ToolResult:
    """The result of a commix run, from its standard output."""
    text = text_of(data)
    points = _points(text)
    if not points and not any(said in text for said in _CLEAN):
        raise ParseError("The output is not a commix report")
    found = Collector()
    issues: list[Issue] = []
    for name, place, lines in points:
        found.add(issues, _issue(name, place, lines))
    return ToolResult(
        tool="p.commix",
        parser="commix_text",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )
