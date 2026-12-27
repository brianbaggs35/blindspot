"""Schemathesis's JSON run report (`--report json --report-json-path /dev/stdout`), printed after
the human-readable summary it always shows first."""

from app.tools.parsers.base import (
    ParseError,
    as_list,
    as_object,
    clip,
    json_object_among_text,
    text_of,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

_SEVERITY = {
    "critical": Severity.CRITICAL,
    "high": Severity.HIGH,
    "medium": Severity.MEDIUM,
    "low": Severity.LOW,
    "info": Severity.INFO,
}


def _operations(failure: dict[str, object]) -> str | None:
    names = [text for item in as_list(failure.get("operations")) or [] if (text := clip(item, 150))]
    return ", ".join(names[:10]) if names else None


def parse_schemathesis_json(data: bytes) -> ToolResult:
    """One issue for each kind of check failure Schemathesis found, with the operations it hit."""
    text = text_of(data)
    report = json_object_among_text(text, "operations", "failures")
    if report is None:
        raise ParseError("The output is not a Schemathesis run report")
    issues: list[Issue] = []
    for raw in as_list(report.get("failures")) or []:
        failure = as_object(raw)
        if failure is None:
            continue
        issues.append(
            Issue(
                title=clip(failure.get("title"), 300) or "An API check failed",
                severity=_SEVERITY.get(str(failure.get("severity", "")).lower(), Severity.MEDIUM),
                confidence=Confidence.CERTAIN,
                target=_operations(failure),
                detail=clip(failure.get("type"), 200),
                reference=clip(failure.get("code"), 50),
                tags=["api"],
            )
        )
    operations = as_object(report.get("operations")) or {}
    errored = operations.get("errored")
    return ToolResult(
        tool="p.schemathesis",
        parser="schemathesis_json",
        issues=issues,
        warnings=[f"{errored} operation(s) could not be tested"] if errored else [],
    )
