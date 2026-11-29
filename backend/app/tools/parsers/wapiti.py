"""Wapiti's JSON report (`-f json`), as it comes on standard output.

Wapiti prints a banner and progress lines before the report and a sentence after it, so the report
is the JSON object that has both `vulnerabilities` and `infos`, found in the text. Findings are
grouped by category; each has a level (0 information to 4 critical), where it was found, the
request that showed it and the WSTG tests it belongs to. Wapiti also names the web server and
the technologies it recognised, which become technologies.
"""

import json

from app.tools.parsers.base import (
    Collector,
    JsonObject,
    ParseError,
    as_list,
    as_object,
    clip,
    json_object_among_text,
    text_of,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, Technology, ToolResult

_LEVELS = (Severity.INFO, Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
_FINGERPRINT = "Fingerprint"


def _severity(level: object) -> Severity:
    index = level if isinstance(level, int) and not isinstance(level, bool) else 1
    return _LEVELS[max(0, min(index, len(_LEVELS) - 1))]


def _issue(category: str, entry: JsonObject) -> Issue:
    wstg = [text for item in as_list(entry.get("wstg")) or [] if (text := clip(item, 60))]
    where = f"{clip(entry.get('method'), 10) or 'GET'} {clip(entry.get('path'), 200) or '/'}"
    parameter = clip(entry.get("parameter"), 60)
    return Issue(
        title=clip(category, 200) or "Wapiti finding",
        severity=_severity(entry.get("level")),
        confidence=Confidence.FIRM,
        target=f"{where} (parameter {parameter})" if parameter else where,
        detail=clip(entry.get("info"), 1000),
        reference=wstg[0] if wstg else None,
        evidence=clip(entry.get("http_request"), 1500),
        tags=[tag for tag in [clip(entry.get("module"), 40), *wstg] if tag][:20],
    )


def _technology(info: object, where: str | None) -> Technology | None:
    """A fingerprint's `info` is itself JSON: its name, versions and categories."""
    try:
        detail = as_object(json.loads(str(info)))
    except json.JSONDecodeError, RecursionError:
        return None
    name = clip(detail.get("name"), 100) if detail is not None else None
    if detail is None or name is None:
        return None
    versions = as_list(detail.get("versions")) or []
    categories = as_list(detail.get("categories")) or []
    return Technology(
        name=name,
        version=clip(versions[0], 100) if versions else None,
        category=clip(categories[0], 100) if categories else None,
        target=where,
    )


def _entries(group: object) -> list[JsonObject]:
    return [one for item in as_list(group) or [] if (one := as_object(item)) is not None]


def _gather(
    found: Collector, vulnerabilities: JsonObject, where: str | None
) -> tuple[list[Issue], list[Technology]]:
    """The issues and the technologies in the report's categories, up to the caps."""
    issues: list[Issue] = []
    technologies: list[Technology] = []
    for category, group in vulnerabilities.items():
        for entry in _entries(group):
            if category.startswith(_FINGERPRINT):
                technology = _technology(entry.get("info"), where)
                if technology is not None and technology not in technologies:
                    found.add(technologies, technology)
            elif not found.add(issues, _issue(category, entry)):
                break
    return issues, technologies


def parse_wapiti_json(data: bytes) -> ToolResult:
    """The findings as issues, the fingerprints as technologies, and the anomalies as a warning."""
    report = json_object_among_text(text_of(data), "vulnerabilities", "infos")
    vulnerabilities = as_object(report.get("vulnerabilities")) if report is not None else None
    if report is None or vulnerabilities is None:
        raise ParseError("The output is not a Wapiti report")
    found = Collector()
    infos = as_object(report.get("infos")) or {}
    issues, technologies = _gather(found, vulnerabilities, clip(infos.get("target")))
    anomalies = as_object(report.get("anomalies")) or {}
    count = sum(len(_entries(group)) for group in anomalies.values())
    if count:
        found.warn(f"Wapiti met {count} anomalies (errors or timeouts) while it scanned")
    return ToolResult(
        tool="o.wapiti",
        parser="wapiti_json",
        issues=issues,
        technologies=technologies,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_wapiti_json"]
