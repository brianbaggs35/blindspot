"""Grype's JSON report (`-o json`): known vulnerabilities in the packages of a folder.

A match names the vulnerability (and how bad it is), the package and version that has it, the file
that lists the package, and the version that fixes it. Each match is an issue at the first line of
that file, because a package has a version, not a line.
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

_SEVERITY = {
    "CRITICAL": Severity.CRITICAL,
    "HIGH": Severity.HIGH,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
}


def _issue(match: dict[str, object]) -> Issue | None:
    vulnerability = as_object(match.get("vulnerability")) or {}
    artifact = as_object(match.get("artifact")) or {}
    ident = clip(vulnerability.get("id"), 100)
    if ident is None:
        return None
    locations = as_list(artifact.get("locations")) or []
    first = as_object(locations[0]) if locations else None
    where = code_location(first.get("path")) if first is not None else None
    name = clip(artifact.get("name"), 100) or "a package"
    version = clip(artifact.get("version"), 60)
    fix = as_object(vulnerability.get("fix")) or {}
    fixed = ", ".join(clip(v, 40) or "" for v in as_list(fix.get("versions")) or [])[:100]
    description = clip(vulnerability.get("description"), 400)
    return Issue(
        title=f"{name} {version or ''} has a known vulnerability: {ident}".replace("  ", " "),
        severity=_SEVERITY.get(str(vulnerability.get("severity", "")).upper(), Severity.MEDIUM),
        confidence=Confidence.CERTAIN,
        target=place(where),
        detail=(f"{description or ''} Fixed in {fixed}.".strip() if fixed else description),
        reference=ident,
        location=where,
        tags=["dependency"],
    )


def parse_grype_json(data: bytes) -> ToolResult:
    """Each match as an issue with the file that lists the package."""
    report = as_object(load_json(data))
    matches = as_list(report.get("matches")) if report is not None else None
    if matches is None:
        raise ParseError("The output is not a Grype report")
    found = Collector()
    issues: list[Issue] = []
    for item in matches:
        issue = _issue(as_object(item) or {})
        if issue is not None and not found.add(issues, issue):
            break
    return ToolResult(
        tool="o.grype",
        parser="grype_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_grype_json"]
