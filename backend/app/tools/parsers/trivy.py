"""Trivy's JSON report (`--format json`) for a folder: known vulnerabilities in dependencies,
secrets, and mistakes in infrastructure files, each under the file it was found in.

The secrets' matched text is not kept (Trivy masks it, and it is not copied anyway). A
vulnerability is at the first line of the file that lists the package; a secret and a
misconfiguration have the lines Trivy gives. A misconfiguration check that passed is not an issue.
The check's own description is kept, not the message Trivy writes for the file, which can quote
the code.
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
}


def _severity(entry: JsonObject) -> Severity:
    return _SEVERITY.get(str(entry.get("Severity", "")).upper(), Severity.INFO)


def _vulnerability(target: str, entry: JsonObject) -> Issue | None:
    ident = clip(entry.get("VulnerabilityID"), 100)
    if ident is None:
        return None
    where = code_location(target)
    name = clip(entry.get("PkgName"), 100) or "a package"
    version = clip(entry.get("InstalledVersion"), 60)
    fixed = clip(entry.get("FixedVersion"), 100)
    detail = clip(entry.get("Title"), 300) or clip(entry.get("Description"), 300)
    return Issue(
        title=f"{name} {version or ''} has a known vulnerability: {ident}".replace("  ", " "),
        severity=_severity(entry),
        confidence=Confidence.CERTAIN,
        target=place(where),
        detail=f"{detail or ''} Fixed in {fixed}.".strip() if fixed else detail,
        reference=ident,
        location=where,
        tags=["dependency"],
    )


def _secret(target: str, entry: JsonObject) -> Issue | None:
    rule = clip(entry.get("RuleID"), 100)
    where = code_location(target, entry.get("StartLine"), entry.get("EndLine"))
    if rule is None:
        return None
    return Issue(
        title=f"Secret in the code: {clip(entry.get('Title'), 150) or rule}",
        severity=_severity(entry) if entry.get("Severity") else Severity.HIGH,
        confidence=Confidence.FIRM,
        target=place(where),
        reference=rule,
        location=where,
        tags=["secret", rule],
    )


def _misconfiguration(target: str, entry: JsonObject) -> Issue | None:
    ident = clip(entry.get("ID"), 60) or clip(entry.get("AVDID"), 60)
    cause = as_object(entry.get("CauseMetadata")) or {}
    where = code_location(target, cause.get("StartLine"), cause.get("EndLine"))
    if ident is None or str(entry.get("Status", "FAIL")).upper() != "FAIL":
        return None
    return Issue(
        title=clip(entry.get("Title"), 200) or f"Misconfiguration {ident}",
        severity=_severity(entry),
        confidence=Confidence.FIRM,
        target=place(where),
        detail=clip(entry.get("Description"), 400),
        reference=ident,
        location=where,
        tags=["iac", clip(entry.get("Type"), 60) or "misconfiguration"],
    )


def _group_issues(group: JsonObject) -> list[Issue]:
    target = clip(group.get("Target"), 500) or ""
    made = [
        *(
            _vulnerability(target, as_object(e) or {})
            for e in as_list(group.get("Vulnerabilities")) or []
        ),
        *(_secret(target, as_object(e) or {}) for e in as_list(group.get("Secrets")) or []),
        *(
            _misconfiguration(target, as_object(e) or {})
            for e in as_list(group.get("Misconfigurations")) or []
        ),
    ]
    return [issue for issue in made if issue is not None]


def parse_trivy_json(data: bytes) -> ToolResult:
    """The vulnerabilities, secrets and misconfigurations as issues with a code location."""
    report = as_object(load_json(data))
    if report is None or "SchemaVersion" not in report:
        raise ParseError("The output is not a Trivy report")
    found = Collector()
    issues: list[Issue] = []
    for item in as_list(report.get("Results")) or []:
        for issue in _group_issues(as_object(item) or {}):
            if not found.add(issues, issue):
                break
    return ToolResult(
        tool="o.trivy",
        parser="trivy_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_trivy_json"]
