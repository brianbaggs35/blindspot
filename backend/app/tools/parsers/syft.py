"""Syft's JSON report (`-o json`): the software bill of materials of a folder, every package it
found and the file that lists it.

Nothing in a bill of materials is a problem by itself, so there are no issues: each package is a
technology (its kind as the category and the file it came from as the target), which is what
Grype and the agents then look the known vulnerabilities up for.
"""

from app.tools.parsers.base import (
    Collector,
    ParseError,
    as_list,
    as_object,
    clip,
    code_location,
    load_json,
)
from app.tools.parsers.schema import Technology, ToolResult


def _technology(entry: dict[str, object]) -> Technology | None:
    name = clip(entry.get("name"), 100)
    if name is None:
        return None
    locations = as_list(entry.get("locations")) or []
    first = as_object(locations[0]) if locations else None
    where = code_location(first.get("path")) if first is not None else None
    return Technology(
        name=name,
        version=clip(entry.get("version"), 100),
        category=clip(entry.get("type"), 100),
        target=where.path if where is not None else None,
    )


def parse_syft_json(data: bytes) -> ToolResult:
    """Every package as a technology."""
    report = as_object(load_json(data))
    artifacts = as_list(report.get("artifacts")) if report is not None else None
    if artifacts is None:
        raise ParseError("The output is not a Syft report")
    found = Collector()
    technologies: list[Technology] = []
    for item in artifacts:
        technology = _technology(as_object(item) or {})
        if technology is not None and not found.add(technologies, technology):
            break
    return ToolResult(
        tool="o.syft",
        parser="syft_json",
        technologies=technologies,
        truncated=found.truncated,
        warnings=found.warnings,
    )


__all__ = ["parse_syft_json"]
