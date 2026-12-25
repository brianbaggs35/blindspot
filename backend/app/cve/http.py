"""Asking a public service politely and safely: a timeout on every call, a few retries that wait
longer each time (with jitter, and the server's own Retry-After when it sends one), a limit on how
fast each service is asked, and a breaker that stops asking a service that keeps failing.

Everything that can vary (the clock, the sleep, the random numbers, the transport) is handed in, so
the tests run in no time and never touch the network.
"""

import asyncio
import json
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import httpx2
import structlog

log = structlog.get_logger()

TIMEOUT_S: Final = 15.0
RETRIES: Final = 3
BASE_WAIT_S: Final = 0.5
MAX_WAIT_S: Final = 30.0
MAX_QUEUE_S: Final = 10.0
MAX_BODY_BYTES: Final = 64 * 1024 * 1024
RETRY_STATUSES: Final = frozenset({408, 429, 500, 502, 503, 504})
REDIRECT_STATUSES: Final = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS: Final = 3

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class Answer:
    """What a service said: the status, the headers and the body (read up to a limit)."""

    status_code: int
    headers: Mapping[str, str]
    content: bytes

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self) -> Any:
        return json.loads(self.content)


class SourceError(Exception):
    """The service could not be asked or did not give a usable answer. The message is safe to
    show: it says which service and why, never a URL with a key in it."""


class TokenBucket:
    """Allows `limit` calls in any `window` seconds (a sliding window, which is how NVD and the
    others state their limits). `wait_time` says how long until the next call is allowed."""

    def __init__(self, limit: int, window: float, clock: Clock = time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._calls: deque[float] = deque()

    def wait_time(self) -> float:
        now = self._clock()
        while self._calls and now - self._calls[0] >= self.window:
            self._calls.popleft()
        if len(self._calls) < self.limit:
            return 0.0
        return self._calls[0] + self.window - now

    def take(self) -> None:
        self._calls.append(self._clock())


class CircuitBreaker:
    """Opens after `failures` failures in a row and stays open for `cooldown` seconds, so a service
    that is down is not asked again and again. After the cooldown one call is let through (half
    open): if it works the breaker closes, if not it opens again."""

    def __init__(self, failures: int, cooldown: float, clock: Clock = time.monotonic) -> None:
        self.failures = failures
        self.cooldown = cooldown
        self._clock = clock
        self._count = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None and self._clock() - self._opened_at < self.cooldown

    def failed(self) -> None:
        self._count += 1
        if self._count >= self.failures:
            self._opened_at = self._clock()

    def worked(self) -> None:
        self._count = 0
        self._opened_at = None


@dataclass
class Fetcher:
    """One service's way of being asked: its name, its limits and its breaker."""

    name: str
    bucket: TokenBucket
    breaker: CircuitBreaker
    transport: httpx2.AsyncBaseTransport | None = None
    sleep: Sleep = asyncio.sleep
    jitter: Callable[[], float] = field(default=random.random)
    timeout: float = TIMEOUT_S
    retries: int = RETRIES
    # A call that would wait longer than this for the rate limit is refused instead of held.
    max_wait: float = MAX_QUEUE_S

    def _redirected(self, url: str, answer: Answer, followed: int) -> str:
        """Where a redirect leads. Only to another address on the same host over HTTPS, and not
        for ever: a service cannot send Blindspot anywhere else."""
        start = httpx2.URL(url)
        target = start.join(answer.headers.get("location", ""))
        if followed >= MAX_REDIRECTS or target.scheme != "https" or target.host != start.host:
            self.breaker.failed()
            raise SourceError(f"{self.name} sent the request elsewhere, which is not followed")
        return str(target)

    def _wait_after(self, attempt: int, answer: Answer | None) -> float:
        wait = min(MAX_WAIT_S, BASE_WAIT_S * 2**attempt)
        wait += wait * self.jitter() * 0.25
        asked = answer.headers.get("retry-after", "") if answer is not None else ""
        if asked.isdigit():
            wait = max(wait, float(asked))
        return min(MAX_WAIT_S, wait)

    async def _once(
        self,
        method: str,
        url: str,
        params: Mapping[str, str] | None,
        headers: Mapping[str, str] | None,
        body: Any,
    ) -> Answer | None:
        """One call, after waiting for the rate limit; None when the call itself failed. The body
        is read in pieces and refused past the limit, so a huge answer cannot fill the memory."""
        wait = self.bucket.wait_time()
        if wait > self.max_wait:
            raise SourceError(f"{self.name} is being asked too often; try again in a moment")
        if wait > 0:
            await self.sleep(wait)
        self.bucket.take()
        try:
            async with (
                httpx2.AsyncClient(
                    transport=self.transport, timeout=self.timeout, follow_redirects=False
                ) as client,
                client.stream(method, url, params=params, headers=headers, json=body) as response,
            ):
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BODY_BYTES:
                        log.warning("cve_source_answer_too_big", source=self.name)
                        return None
                    chunks.append(chunk)
                headers_seen = {key.lower(): value for key, value in response.headers.items()}
                return Answer(response.status_code, headers_seen, b"".join(chunks))
        except httpx2.HTTPError as error:
            log.warning("cve_source_call_failed", source=self.name, error=type(error).__name__)
            return None

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        body: Any = None,
        accept: frozenset[int] = frozenset(),
        follow: bool = False,
    ) -> Answer:
        """The answer, once it is a success (or one of the statuses in `accept`, such as 304 or
        404). With `follow`, a redirect within the same host is followed; otherwise it is a
        failure. Raises `SourceError` when the breaker is open or the tries ran out."""
        if self.breaker.is_open:
            raise SourceError(f"{self.name} is not being asked for a while: it kept failing")
        attempt = followed = 0
        while True:
            answer = await self._once(method, url, params, headers, body)
            if answer is not None and (answer.is_success or answer.status_code in accept):
                self.breaker.worked()
                return answer
            if follow and answer is not None and answer.status_code in REDIRECT_STATUSES:
                url = self._redirected(url, answer, followed)
                followed += 1
                params = None  # the new address says what it wants
                continue
            retryable = answer is None or answer.status_code in RETRY_STATUSES
            if not retryable or attempt >= self.retries:
                break
            await self.sleep(self._wait_after(attempt, answer))
            attempt += 1
        self.breaker.failed()
        status = "did not answer" if answer is None else f"answered {answer.status_code}"
        raise SourceError(f"{self.name} {status}")
