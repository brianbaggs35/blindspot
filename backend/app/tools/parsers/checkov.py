"""Checkov's JSON report (`-o json`): infrastructure files (Terraform, Dockerfiles, Kubernetes,
CloudFormation...) checked against rules.

Checkov prints one report when it found one kind of file and a list of reports when it found
several. Only the checks that failed are issues, at the lines of the resource that failed.
Checkov has no severity of its own unless it is signed in to its service, so a check without one is
medium.
"""

from app.tools.parsers.base import (
    Collector,
    JsonObject,
    ParseError,
    as_list,
    as_object,
    clip,
    code_location,
    load_json,
    place,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

_SEVERITY = {
    "CRITICAL": Severity.CRITICAL,
    "HIGH": Severity.HIGH,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
    "INFO": Severity.INFO,
}


def _issue(kind: str, check: JsonObject) -> Issue | None:
    ident = clip(check.get("check_id"), 60)
    lines = as_list(check.get("file_line_range")) or []
    where = code_location(
        check.get("file_path"), lines[0] if lines else None, lines[1] if len(lines) > 1 else None
    )
    if ident is None:
        return None
    resource = clip(check.get("resource"), 200)
    return Issue(
        title=clip(check.get("check_name"), 200) or ident,
        severity=_SEVERITY.get(str(check.get("severity", "")).upper(), Severity.MEDIUM),
        confidence=Confidence.FIRM,
        target=place(where),
        detail=f"In {resource}." if resource else None,
        reference=ident,
        location=where,
        tags=["iac", kind],
    )


def _reports(document: object) -> list[JsonObject]:
    listed = as_list(document)
    reports = (
        [as_object(one) or {} for one in listed]
        if listed is not None
        else [as_object(document) or {}]
    )
    return [one for one in reports if "check_type" in one]


def parse_checkov_json(data: bytes) -> ToolResult:
    """The failed checks of every kind of file as issues with a code location."""
    reports = _reports(load_json(data))
    if not reports:
        raise ParseError("The output is not a Checkov report")
    found = Collector()
    issues: list[Issue] = []
    for report in reports:
        kind = clip(report.get("check_type"), 40) or "iac"
        checks = as_list((as_object(report.get("results")) or {}).get("failed_checks")) or []
        for item in checks:
            issue = _issue(kind, as_object(item) or {})
            if issue is not None and not found.add(issues, issue):
                break
    return ToolResult(
        tool="o.checkov",
        parser="checkov_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_checkov_json"]
