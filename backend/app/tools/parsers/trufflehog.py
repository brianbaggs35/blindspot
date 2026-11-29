"""TruffleHog's JSON Lines output (`--json`): one object for each secret it found.

TruffleHog is run with `--no-verification`, so no secret is ever tried against the service it
belongs to, and every result is "not checked". An object holds the secret itself (`Raw`) and a
partly hidden copy (`Redacted`); neither is kept, only the detector, the place and whether the
secret was shown to be live. Other lines (its log) are told apart because they have no detector.
"""

from app.tools.parsers.base import (
    Collector,
    ParseError,
    as_object,
    clip,
    code_location,
    json_lines,
    place,
)
from app.tools.parsers.schema import Confidence, Issue, Severity, ToolResult


def _file_of(entry: dict[str, object]) -> tuple[object, object]:
    """The file and line of a finding, from whichever source TruffleHog read it from."""
    metadata = as_object(entry.get("SourceMetadata")) or {}
    for source in (as_object(metadata.get("Data")) or {}).values():
        found = as_object(source)
        if found is not None and "file" in found:
            return found.get("file"), found.get("line")
    return None, None


def _issue(entry: dict[str, object]) -> Issue | None:
    detector = clip(entry.get("DetectorName"), 80)
    if detector is None:
        return None
    path, line = _file_of(entry)
    where = code_location(path, line)
    live = entry.get("Verified") is True
    return Issue(
        title=f"Secret in the code: {detector}",
        severity=Severity.CRITICAL if live else Severity.HIGH,
        confidence=Confidence.CERTAIN if live else Confidence.FIRM,
        target=place(where),
        detail="TruffleHog showed this secret to be live." if live else None,
        reference=detector,
        location=where,
        tags=["secret", detector, *(["verified"] if live else [])],
    )


def parse_trufflehog_jsonl(data: bytes) -> ToolResult:
    """The secrets found, as issues with a code location when the file is known."""
    objects, _bad = json_lines(data)
    entries = [one for one in objects if "DetectorName" in one]
    if not entries and not objects and data.strip():
        raise ParseError("The output is not TruffleHog's")
    found = Collector()
    issues: list[Issue] = []
    for entry in entries:
        issue = _issue(entry)
        if issue is not None and not found.add(issues, issue):
            break
    return ToolResult(
        tool="o.trufflehog",
        parser="trufflehog_jsonl",
        issues=issues,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_trufflehog_jsonl"]
