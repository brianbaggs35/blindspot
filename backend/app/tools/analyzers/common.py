"""What the built-in analyzers share: a way to make one finding, and to ask for a client that can
send more than a GET."""

from collections.abc import Sequence

from app.tools.analyzers.fetch import Fetcher, FetchError, Requester, Wire
from app.tools.parsers.base import clip
from app.tools.parsers.schema import MAX_WARNINGS, Confidence, Issue, Severity, ToolResult


def finding(  # noqa: PLR0913
    tool: str,
    rule: str,
    title: str,
    severity: Severity,
    detail: str,
    *,
    target: str | None = None,
    evidence: str | None = None,
    confidence: Confidence = Confidence.FIRM,
    tags: Sequence[str] = (),
) -> Issue:
    """One finding. `tool` is the tool's short name (`saml`), `rule` the check (`unsigned`)."""
    return Issue(
        title=title,
        severity=severity,
        confidence=confidence,
        target=clip(target, 4000),
        detail=detail,
        evidence=clip(evidence, 4000),
        reference=f"{tool}:{rule}",
        tags=[tool, *tags],
    )


def requester(fetcher: Fetcher) -> Requester:
    """The fetcher as one that can send other methods and a body, or a `FetchError` saying that
    this tool cannot run with the client it was given."""
    if not hasattr(fetcher, "request"):
        raise FetchError("This tool needs a client that can send more than a GET request.")
    return fetcher  # type: ignore[return-value]


def result(tool: str, issues: Sequence[Issue], *, warnings: Sequence[str] = ()) -> ToolResult:
    """A `ToolResult` of findings. A built-in tool makes a few dozen at most, far below the cap."""
    return ToolResult(
        tool=tool,
        parser="builtin",
        issues=list(issues),
        warnings=[clip(w) or "" for w in warnings][:MAX_WARNINGS],
    )


def wire(fetcher: Fetcher) -> Wire:
    """The fetcher as one that can send raw bytes, or a `FetchError` saying it cannot."""
    if not hasattr(fetcher, "exchange"):
        raise FetchError("This tool needs a client that can send raw bytes.")
    return fetcher  # type: ignore[return-value]
