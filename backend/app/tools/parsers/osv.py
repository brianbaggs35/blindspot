"""OSV-Scanner's JSON report (`--format json`): known vulnerabilities in the packages a project
depends on.

Results are grouped by the file the packages were read from (a lock file or a requirements file),
then by package. Several advisories that are the same weakness are one group, with the highest
score any of them has, and that is what becomes an issue: one for each package and group. The
issue is at the first line of the file, because a package has a version, not a line.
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
    severity_of_score,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult

_CVE = "CVE-"


def _texts(value: object) -> list[str]:
    return [text for item in as_list(value) or [] if (text := clip(item, 100))]


def _summary(group_ids: list[str], package: JsonObject) -> str | None:
    """What the first advisory of the group says, for the detail of the issue."""
    for advisory in as_list(package.get("vulnerabilities")) or []:
        found = as_object(advisory) or {}
        if clip(found.get("id")) in group_ids:
            text = clip(found.get("summary"), 400) or clip(found.get("details"), 400)
            if text:
                return text.splitlines()[0]
    return None


def _issues(source: str | None, package: JsonObject) -> list[Issue]:
    described = as_object(package.get("package")) or {}
    name = clip(described.get("name"), 100) or "a package"
    version = clip(described.get("version"), 60)
    where = code_location(source)
    issues: list[Issue] = []
    for item in as_list(package.get("groups")) or []:
        group = as_object(item) or {}
        ids = _texts(group.get("ids"))
        aliases = _texts(group.get("aliases"))
        known = next((a for a in aliases if a.startswith(_CVE)), None) or (ids[0] if ids else None)
        if known is None:
            continue
        issues.append(
            Issue(
                title=f"{name} {version or ''} has a known vulnerability: {known}".replace(
                    "  ", " "
                ),
                severity=severity_of_score(group.get("max_severity")) or Severity.MEDIUM,
                confidence=Confidence.CERTAIN,
                target=place(where),
                detail=_summary(ids, package),
                reference=known,
                location=where,
                tags=["dependency", *aliases[:5]],
            )
        )
    return issues


def _collect(
    found: Collector, issues: list[Issue], source: str | None, packages: list[object]
) -> bool:
    """Add the issues of a file's packages; False once a cap stops the list."""
    return all(
        found.add(issues, issue)
        for package in packages
        for issue in _issues(source, as_object(package) or {})
    )


def parse_osv_json(data: bytes) -> ToolResult:
    """One issue for each group of advisories that affects a package."""
    report = as_object(load_json(data))
    results = as_list(report.get("results")) if report is not None else None
    if results is None:
        raise ParseError("The output is not an OSV-Scanner report")
    found = Collector()
    issues: list[Issue] = []
    for item in results:
        entry = as_object(item) or {}
        source = clip((as_object(entry.get("source")) or {}).get("path"), 500)
        if not _collect(found, issues, source, as_list(entry.get("packages")) or []):
            return ToolResult(
                tool="o.osv",
                parser="osv_json",
                issues=issues,
                truncated=True,
                warnings=found.warnings,
            )
    return ToolResult(tool="o.osv", parser="osv_json", issues=issues, warnings=found.warnings)


__all__ = ["parse_osv_json"]
