"""sqlmap: the injection points it confirmed, read from what it prints.

sqlmap has no report format, so its console output is read. It prints each confirmed parameter as a
block between two `---` lines, and names the database it recognised. It exits with 0 whether or not
it found anything, and also when it could not test at all, which is why a run that found nothing and
never said the parameters are not injectable is an error rather than a clean result.
"""

import re

from app.tools.parsers.base import Collector, ParseError, clip, text_of
from app.tools.parsers.schema import Confidence, Issue, Severity, Technology, ToolResult

_POINT = re.compile(r"^Parameter: (?P<name>.{1,100}?) \((?P<place>.{1,40})\)\s*$")
_FIELD = re.compile(r"^\s+(?P<key>Type|Title|Payload): (?P<value>.*)$")
_DBMS = re.compile(r"^back-end DBMS: (?P<name>.+)$", re.MULTILINE)
_CRITICAL = re.compile(r"\[CRITICAL\] (?P<what>.+)$", re.MULTILINE)
# What sqlmap says when it did test the parameters and none of them was injectable.
_CLEAN = ("do not appear to be injectable", "does not seem to be injectable")


def _points(text: str) -> list[tuple[str, str, list[str]]]:
    """Each injectable parameter as (name, place, the lines that describe how)."""
    found: list[tuple[str, str, list[str]]] = []
    for line in text.splitlines():
        if point := _POINT.match(line):
            found.append((point["name"], point["place"], []))
        elif found and (field := _FIELD.match(line)):
            found[-1][2].append(f"{field['key']}: {field['value']}")
    return found


def _issue(name: str, place: str, lines: list[str]) -> Issue:
    return Issue(
        title=f"SQL injection in the {place} parameter {name}"[:300],
        severity=Severity.HIGH,
        confidence=Confidence.CERTAIN,
        detail="sqlmap changed this parameter and the database answered to it.",
        evidence=clip("\n".join(lines), 4000),
        tags=["sqli"],
    )


def parse_sqlmap_text(data: bytes) -> ToolResult:
    """The result of a sqlmap run, from its standard output."""
    text = text_of(data)
    points = _points(text)
    if not points and not any(said in text for said in _CLEAN):
        failure = _CRITICAL.search(text)
        raise ParseError(
            f"sqlmap could not test: {failure['what']}"[:300]
            if failure
            else "The output is not a sqlmap report"
        )
    found = Collector()
    issues: list[Issue] = []
    for name, place, lines in points:
        found.add(issues, _issue(name, place, lines))
    dbms = _DBMS.search(text) if points else None
    return ToolResult(
        tool="c.sqlmap",
        parser="sqlmap_text",
        issues=issues,
        technologies=[Technology(name=dbms["name"].strip()[:300], category="database")]
        if dbms
        else [],
        truncated=found.truncated,
        warnings=found.warnings,
    )
