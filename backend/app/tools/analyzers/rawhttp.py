"""b.http: one request to a page, with the request and the answer kept as raw text.

Other tools read pages through the fetcher and report what is wrong. This one reports the page:
its status, size, title and server, and the exchange itself, so a finding can show what was sent
and what came back. Values of credentials are hidden in the text (`scoped.py`).
"""

import re
from collections.abc import Mapping
from typing import Final

from app.tools.analyzers.fetch import Fetched, Fetcher
from app.tools.analyzers.scoped import Capture, ScopedFetcher
from app.tools.parsers.base import clip
from app.tools.parsers.schema import Confidence, HttpResponse, Issue, Severity, ToolResult

EVIDENCE_LIMIT: Final = 3900
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def title_of(page: Fetched) -> str | None:
    """The page's title, tidied."""
    found = _TITLE.search(page.text())
    return clip(" ".join(found.group(1).split())) if found else None


def describe(page: Fetched) -> HttpResponse:
    text = page.text()
    return HttpResponse(
        url=page.url[:4000],
        status=page.status if 100 <= page.status <= 599 else None,
        length=len(page.body),
        words=len(text.split()),
        lines=text.count("\n") + 1 if text else 0,
        content_type=clip(page.header("content-type")),
        redirect=clip(page.header("location"), 4000),
        title=title_of(page),
        server=clip(page.header("server")),
    )


def evidence_of(page: Fetched, captures: list[Capture]) -> tuple[str, str]:
    """The exchange as text, and where it came from (`wire` or `rebuilt`). A fetcher that keeps
    raw captures gives the request that was sent; any other gives what was received."""
    if captures:
        last = captures[-1]
        return (last.request + last.response)[:EVIDENCE_LIMIT], last.http_version
    head = "\r\n".join(f"{name}: {value}" for name, value in page.headers)
    return f"HTTP {page.status}\r\n{head}\r\n\r\n{page.text()[:1000]}"[:EVIDENCE_LIMIT], "rebuilt"


async def run(values: Mapping[str, object], fetcher: Fetcher) -> ToolResult:
    """Fetch `url` and describe the answer."""
    url = str(values["url"])
    page = await fetcher.get(url)
    captures = fetcher.captures if isinstance(fetcher, ScopedFetcher) else []
    evidence, version = evidence_of(page, captures)
    return ToolResult(
        tool="b.http",
        parser="builtin",
        http=[describe(page)],
        issues=[
            Issue(
                title="The request and the answer",
                severity=Severity.INFO,
                confidence=Confidence.CERTAIN,
                target=url[:4000],
                detail=f"As {'sent and received' if captures else 'received'} ({version}).",
                reference="http:exchange",
                evidence=evidence,
                tags=["http", "raw"],
            )
        ],
    )
