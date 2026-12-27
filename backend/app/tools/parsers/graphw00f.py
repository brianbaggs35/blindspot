"""graphw00f's CSV report (`-o /dev/stdout`): the GraphQL engine behind an endpoint, when one
was found."""

import csv
import io

from app.tools.parsers.base import ParseError, clip, text_of
from app.tools.parsers.schema import Technology, ToolResult

_NOT_FOUND = "Could not find GraphQL"
_UNDETERMINED = "Could not determine the existence of GraphQL"


def parse_graphw00f_csv(data: bytes) -> ToolResult:
    """One technology for the engine graphw00f fingerprinted, or none when it found no GraphQL
    endpoint to check."""
    text = text_of(data)
    if _NOT_FOUND in text or _UNDETERMINED in text:
        return ToolResult(tool="p.graphql", parser="graphw00f_csv")
    rows = list(csv.reader(io.StringIO(text.strip())))
    body = [row for row in rows if row and row != ["url", "detected_engine", "timestamp"]]
    if not body or len(body[0]) < 2:
        raise ParseError("The output is not a graphw00f report")
    url, engine = clip(body[0][0], 300), clip(body[0][1], 100)
    technologies = (
        [Technology(name=engine, category="GraphQL engine", target=url)] if engine else []
    )
    return ToolResult(tool="p.graphql", parser="graphw00f_csv", technologies=technologies)
