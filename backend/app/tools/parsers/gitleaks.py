"""Gitleaks' JSON report (`--report-format json`): one entry for each secret it found in a file.

Gitleaks is run with `--redact`, and the parser would not copy a secret if it were not: only the
rule, the place and the rule's description are kept. The author, e-mail and message it copies from
a commit are not kept either, because the code is scanned as files, not as a history.
"""

from app.tools.parsers.base import (
    Collector,
    ParseError,
    as_list,
    as_object,
    clip,
    code_location,
    load_json,
    place,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult


def _issue(entry: dict[str, object]) -> Issue | None:
    where = code_location(entry.get("File"), entry.get("StartLine"), entry.get("EndLine"))
    rule = clip(entry.get("RuleID"), 100)
    if where is None or rule is None:
        return None
    description = clip(entry.get("Description"), 400) or rule
    return Issue(
        title=f"Secret in the code: {rule.replace('-', ' ')}",
        severity=Severity.HIGH,
        confidence=Confidence.FIRM,
        target=place(where),
        detail=description,
        reference=rule,
        location=where,
        tags=["secret", rule],
    )


def parse_gitleaks_json(data: bytes) -> ToolResult:
    """The secrets found, as high issues with a code location."""
    entries = as_list(load_json(data))
    if entries is None:
        raise ParseError("The output is not a Gitleaks report")
    found = Collector()
    issues: list[Issue] = []
    for item in entries:
        issue = _issue(as_object(item) or {})
        if issue is not None and not found.add(issues, issue):
            break
    return ToolResult(
        tool="o.gitleaks",
        parser="gitleaks_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_gitleaks_json"]
