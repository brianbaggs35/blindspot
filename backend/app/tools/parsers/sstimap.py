"""SSTImap's console output: the injection point it confirmed, read from what it prints.

SSTImap has no report format read here (`--save-vuln` writes its own file, which the runner never
sees), so its text is read instead. It says plainly when nothing was injectable, which is why a run
that found nothing and never said so is an error rather than a clean result."""

import re

from app.tools.parsers.base import ParseError, clip, text_of
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

_POINT = re.compile(
    r"SSTImap identified the following injection point:\s*\n\n"
    r"\s*(?P<place>.+?) parameter: (?P<name>.+?)\s*\n"
    r"\s*Engine: (?P<engine>.+?)\s*\n",
)
_CLEAN = "appear to be not injectable"


def parse_sstimap_text(data: bytes) -> ToolResult:
    """The result of an SSTImap run, from its standard output."""
    text = text_of(data)
    point = _POINT.search(text)
    if point is None and _CLEAN not in text:
        raise ParseError("The output is not an SSTImap report")
    if point is None:
        return ToolResult(tool="p.sstimap", parser="sstimap_text")
    name, place, engine = point["name"], point["place"], point["engine"]
    issue = Issue(
        title=f"Server-side template injection in the {place.lower()} parameter {name}"[:300],
        severity=Severity.CRITICAL,
        confidence=Confidence.CERTAIN,
        detail=f"SSTImap rendered template code through this parameter using {engine}."[:4000],
        evidence=clip(text[point.start() : point.start() + 4000], 4000),
        tags=["ssti"],
    )
    return ToolResult(tool="p.sstimap", parser="sstimap_text", issues=[issue])
