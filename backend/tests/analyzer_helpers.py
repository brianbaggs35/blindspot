"""A scripted client for the built-in analyzers: it answers from a function and records what was
sent, so a test can check both."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from app.tools.analyzers.fetch import Exchange, Fetched, FetchError


@dataclass(frozen=True)
class Sent:
    method: str
    url: str
    headers: Mapping[str, str]
    body: bytes | None


Answer = Fetched | FetchError
Script = Callable[[Sent], Answer]
WireScript = Callable[[bytes], Exchange | FetchError]


def spoken(data: bytes, elapsed: float = 0.01, *, timed_out: bool = False) -> Exchange:
    """What a raw connection brought back."""
    return Exchange(data, elapsed, timed_out)


def reply(
    url: str = "https://app.example.com/",
    status: int = 200,
    body: str | bytes = b"",
    headers: list[tuple[str, str]] | None = None,
) -> Fetched:
    return Fetched(
        url, status, tuple(headers or ()), body.encode() if isinstance(body, str) else body
    )


class Scripted:
    """Answers each request with `script(sent)` and keeps them in `requests`."""

    def __init__(
        self, script: Script | Answer | None = None, wire_script: WireScript | None = None
    ) -> None:
        self.script = script
        self.wire_script = wire_script
        self.requests: list[Sent] = []
        self.payloads: list[bytes] = []

    async def exchange(
        self, url: str, payload: bytes, *, wait: float = 5.0, limit: int = 65536
    ) -> Exchange:
        assert self.wire_script is not None, (url, wait, limit)
        self.payloads.append(payload)
        answer = self.wire_script(payload)
        if isinstance(answer, FetchError):
            raise answer
        return answer

    async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
        return await self.request("GET", url, headers)

    async def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
    ) -> Fetched:
        sent = Sent(method, url, dict(headers or {}), body)
        self.requests.append(sent)
        answer = self.script(sent) if callable(self.script) else self.script
        answer = answer if answer is not None else reply(url, 404)
        if isinstance(answer, FetchError):
            raise answer
        return answer


class GetOnly:
    """A client that can only GET: the tools that need more must refuse it."""

    async def get(self, url: str, headers: Mapping[str, str] | None = None) -> Fetched:
        raise AssertionError((url, headers))
