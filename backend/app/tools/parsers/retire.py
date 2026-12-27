"""Retire.js's JSON report (`--outputformat json`): known-vulnerable JavaScript libraries found in
the imported source code."""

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
    "critical": Severity.CRITICAL,
    "high": Severity.HIGH,
    "medium": Severity.MEDIUM,
    "low": Severity.LOW,
}


def _known(vuln: JsonObject) -> str | None:
    ids = as_object(vuln.get("identifiers")) or {}
    cve = as_list(ids.get("CVE")) or []
    if cve:
        return clip(cve[0])
    return clip(ids.get("githubID")) or clip(ids.get("retid"))


def _issues(path: str, result: JsonObject) -> list[Issue]:
    component = clip(result.get("component"), 100) or "a library"
    version = clip(result.get("version"), 60)
    where = code_location(path)
    issues: list[Issue] = []
    for raw in as_list(result.get("vulnerabilities")) or []:
        vuln = as_object(raw)
        if vuln is None:
            continue
        known = _known(vuln)
        title = f"{component} {version or ''} has a known vulnerability".replace("  ", " ")
        issues.append(
            Issue(
                title=f"{title}: {known}" if known else title,
                severity=_SEVERITY.get(str(vuln.get("severity", "")).lower(), Severity.MEDIUM),
                confidence=Confidence.CERTAIN,
                target=place(where),
                detail=clip((as_object(vuln.get("identifiers")) or {}).get("summary"), 400),
                reference=known,
                location=where,
                tags=["dependency", "javascript"],
            )
        )
    return issues


def parse_retire_json(data: bytes) -> ToolResult:
    """One issue for each known-vulnerable library version Retire.js recognised in a file."""
    document = as_object(load_json(data))
    files = as_list(document.get("data")) if document is not None else None
    if files is None:
        raise ParseError("The output is not a Retire.js report")
    found = Collector()
    issues: list[Issue] = []
    for raw in files:
        entry = as_object(raw) or {}
        path = clip(entry.get("file"), 500) or "?"
        for result in as_list(entry.get("results")) or []:
            parsed = as_object(result)
            if parsed is None:
                continue
            for issue in _issues(path, parsed):
                found.add(issues, issue)
    return ToolResult(
        tool="p.retire",
        parser="retire_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )
