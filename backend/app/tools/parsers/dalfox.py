"""Dalfox's JSON report (`--format json`): confirmed and reflected cross-site scripting."""

from app.tools.parsers.base import Collector, ParseError, as_list, as_object, clip, load_json
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

_SEVERITY = {"high": Severity.HIGH, "medium": Severity.MEDIUM, "low": Severity.LOW}
# Dalfox's own `type`: V(ulnerable, exploitable), R(eflected, not confirmed), A(ST), I(nfo).
_CONFIDENCE = {"V": Confidence.CERTAIN, "R": Confidence.FIRM}


def parse_dalfox_json(data: bytes) -> ToolResult:
    """One issue for each finding Dalfox reports, confirmed ones first."""
    document = as_object(load_json(data))
    if document is None:
        raise ParseError("The output is not a Dalfox report")
    findings = as_list(document.get("findings"))
    if findings is None:
        raise ParseError("The output is not a Dalfox report")
    found = Collector()
    issues: list[Issue] = []
    for raw in findings:
        finding = as_object(raw)
        if finding is None:
            continue
        kind = clip(finding.get("type"), 4) or "I"
        found.add(
            issues,
            Issue(
                title=clip(finding.get("message_str"), 300) or "Cross-site scripting",
                severity=_SEVERITY.get(str(finding.get("severity", "")).lower(), Severity.MEDIUM),
                confidence=_CONFIDENCE.get(kind, Confidence.TENTATIVE),
                target=clip(finding.get("data"), 2000),
                detail=clip(finding.get("evidence"), 2000),
                reference=clip(finding.get("cwe"), 100),
                tags=["xss"],
            ),
        )
    return ToolResult(
        tool="p.dalfox",
        parser="dalfox_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )
