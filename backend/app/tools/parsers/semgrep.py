"""Semgrep's JSON report (`--json`): one result for each place a rule matched.

A result names the rule, where it matched (a file and the lines), a message, and in its metadata
the weakness it is (CWE, OWASP) and how sure the rule is. Semgrep also puts the matched code in the
report; it is left out here on purpose, so a stored result holds places and never code (the lines
are read back from the imported code when a person asks, see `app/source/excerpt.py`).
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

_SEVERITY = {"ERROR": Severity.HIGH, "WARNING": Severity.MEDIUM, "INFO": Severity.LOW}


def _words(rule: str) -> str:
    """A readable name from a rule id such as `python.django.security.sql-injection`."""
    return (rule.rsplit(".", 1)[-1] or rule).replace("-", " ").replace("_", " ")


def _labels(metadata: JsonObject, key: str) -> list[str]:
    """The first part of each entry (`CWE-89` of `CWE-89: Improper ...`), or the whole entry."""
    raw = metadata.get(key)
    listed = as_list(raw)
    values: list[object] = listed if listed is not None else [raw]
    return [text.split(":", 1)[0] for item in values if (text := clip(item, 80))]


def _issue(result: JsonObject) -> Issue | None:
    extra = as_object(result.get("extra")) or {}
    metadata = as_object(extra.get("metadata")) or {}
    start = as_object(result.get("start")) or {}
    end = as_object(result.get("end")) or {}
    where = code_location(result.get("path"), start.get("line"), end.get("line"))
    rule = clip(result.get("check_id"), 200)
    if where is None or rule is None:
        return None
    confidence = str(metadata.get("confidence", "")).upper()
    return Issue(
        title=clip(extra.get("message"), 200) or _words(rule),
        severity=_SEVERITY.get(str(extra.get("severity", "")).upper(), Severity.MEDIUM),
        confidence=Confidence.FIRM if confidence == "HIGH" else Confidence.TENTATIVE,
        target=place(where),
        reference=rule[:300],
        location=where,
        tags=["code", *_labels(metadata, "cwe"), *_labels(metadata, "owasp")][:20],
    )


def parse_semgrep_json(data: bytes) -> ToolResult:
    """The matches as issues with a code location, and a warning for the files Semgrep could not
    read."""
    report = as_object(load_json(data))
    results = as_list(report.get("results")) if report is not None else None
    if report is None or results is None:
        raise ParseError("The output is not a Semgrep report")
    found = Collector()
    issues: list[Issue] = []
    for item in results:
        issue = _issue(as_object(item) or {})
        if issue is not None and not found.add(issues, issue):
            break
    errors = as_list(report.get("errors")) or []
    if errors:
        found.warn(f"Semgrep could not fully read {len(errors)} files or rules")
    return ToolResult(
        tool="o.semgrep",
        parser="semgrep_json",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_semgrep_json"]
