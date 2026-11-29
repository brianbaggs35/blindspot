"""Asking a public service politely: limits, retries with a growing wait, a breaker, and answers
that are never trusted to be small."""

import httpx2
import pytest

from app.cve import http
from app.cve.http import Answer, CircuitBreaker, Fetcher, SourceError, TokenBucket


class Time:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_bucket_lets_a_limit_of_calls_through_in_a_window_and_says_how_long_to_wait() -> None:
    clock = Time()
    bucket = TokenBucket(2, 30, clock)
    assert bucket.wait_time() == 0
    bucket.take()
    clock.now += 10
    bucket.take()
    assert bucket.wait_time() == pytest.approx(20)
    clock.now += 20  # the first call is out of the window
    assert bucket.wait_time() == 0
    bucket.take()
    assert bucket.wait_time() == pytest.approx(10)


def test_the_breaker_opens_after_failures_in_a_row_and_closes_after_a_good_call() -> None:
    clock = Time()
    breaker = CircuitBreaker(2, 60, clock)
    breaker.failed()
    assert not breaker.is_open
    breaker.worked()  # a good call starts the count again
    breaker.failed()
    assert not breaker.is_open
    breaker.failed()
    assert breaker.is_open
    clock.now += 61  # the cooldown is over: one call may go
    assert not breaker.is_open
    breaker.failed()  # and if it fails the breaker opens again
    assert breaker.is_open
    breaker.worked()
    assert not breaker.is_open


def make(
    handler: httpx2.MockTransport,
    *,
    sleeps: list[float] | None = None,
    clock: Time | None = None,
    **changes: object,
) -> Fetcher:
    seen = [] if sleeps is None else sleeps
    clock = clock or Time()

    async def sleep(seconds: float) -> None:
        seen.append(seconds)

    fetcher = Fetcher(
        "Test",
        TokenBucket(100, 30, clock),
        CircuitBreaker(2, 60, clock),
        transport=handler,
        sleep=sleep,
        jitter=lambda: 0.0,
    )
    for key, value in changes.items():
        setattr(fetcher, key, value)
    return fetcher


async def test_a_good_answer_is_returned_with_its_headers_in_lower_case() -> None:
    fetcher = make(
        httpx2.MockTransport(lambda _r: httpx2.Response(200, json={"a": 1}, headers={"ETag": "x"}))
    )
    answer = await fetcher.request("GET", "https://example.test/x")
    assert answer.status_code == 200
    assert answer.headers["etag"] == "x"
    assert answer.json() == {"a": 1}


async def test_a_busy_service_is_asked_again_after_a_longer_wait_each_time() -> None:
    answers = [503, 429, 200]
    sleeps: list[float] = []
    fetcher = make(httpx2.MockTransport(lambda _r: httpx2.Response(answers.pop(0))), sleeps=sleeps)
    answer = await fetcher.request("GET", "https://example.test/x")
    assert answer.status_code == 200
    assert sleeps == [0.5, 1.0]


async def test_the_wait_follows_what_the_service_asks_for_but_never_more_than_the_limit() -> None:
    sleeps: list[float] = []
    asked = ["7", "999"]
    fetcher = make(
        httpx2.MockTransport(
            lambda _r: (
                httpx2.Response(429, headers={"Retry-After": asked.pop(0)})
                if asked
                else httpx2.Response(200)
            )
        ),
        sleeps=sleeps,
    )
    await fetcher.request("GET", "https://example.test/x")
    assert sleeps == [7.0, http.MAX_WAIT_S]


async def test_the_wait_has_jitter() -> None:
    sleeps: list[float] = []
    answers = [500, 200]
    fetcher = make(
        httpx2.MockTransport(lambda _r: httpx2.Response(answers.pop(0))),
        sleeps=sleeps,
        jitter=lambda: 1.0,
    )
    await fetcher.request("GET", "https://example.test/x")
    assert sleeps == [pytest.approx(0.625)]


async def test_it_gives_up_after_the_retries_and_counts_one_failure() -> None:
    fetcher = make(httpx2.MockTransport(lambda _r: httpx2.Response(503)))
    with pytest.raises(SourceError, match="Test answered 503"):
        await fetcher.request("GET", "https://example.test/x")
    assert not fetcher.breaker.is_open
    with pytest.raises(SourceError, match="Test answered 503"):
        await fetcher.request("GET", "https://example.test/x")
    assert fetcher.breaker.is_open
    with pytest.raises(SourceError, match="not being asked for a while"):
        await fetcher.request("GET", "https://example.test/x")


async def test_a_refusal_is_not_retried() -> None:
    calls: list[httpx2.Request] = []

    def refuse(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(403)

    fetcher = make(httpx2.MockTransport(refuse))
    with pytest.raises(SourceError, match="answered 403"):
        await fetcher.request("GET", "https://example.test/x")
    assert len(calls) == 1


async def test_a_status_the_caller_expects_is_an_answer_and_keeps_the_breaker_closed() -> None:
    fetcher = make(httpx2.MockTransport(lambda _r: httpx2.Response(404)))
    for _ in range(5):
        answer = await fetcher.request("GET", "https://example.test/x", accept=frozenset({404}))
        assert answer.status_code == 404
    assert not fetcher.breaker.is_open


async def test_a_network_that_is_off_is_a_source_error() -> None:
    def off(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route", request=request)

    fetcher = make(httpx2.MockTransport(off))
    with pytest.raises(SourceError, match="Test did not answer"):
        await fetcher.request("GET", "https://example.test/x")


async def test_an_answer_that_is_too_big_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "MAX_BODY_BYTES", 10)
    fetcher = make(
        httpx2.MockTransport(lambda _r: httpx2.Response(200, content=b"x" * 11)), retries=0
    )
    with pytest.raises(SourceError, match="did not answer"):
        await fetcher.request("GET", "https://example.test/x")


async def test_a_call_that_would_wait_too_long_for_the_rate_limit_is_refused() -> None:
    clock = Time()
    fetcher = make(httpx2.MockTransport(lambda _r: httpx2.Response(200)), clock=clock)
    fetcher.bucket = TokenBucket(1, 30, clock)
    await fetcher.request("GET", "https://example.test/x")
    with pytest.raises(SourceError, match="asked too often"):
        await fetcher.request("GET", "https://example.test/x")
    assert not fetcher.breaker.is_open  # it was not the service's fault


async def test_a_short_wait_for_the_rate_limit_is_waited_out() -> None:
    clock = Time()
    sleeps: list[float] = []
    fetcher = make(
        httpx2.MockTransport(lambda _r: httpx2.Response(200)), sleeps=sleeps, clock=clock
    )
    fetcher.bucket = TokenBucket(1, 5, clock)
    await fetcher.request("GET", "https://example.test/x")
    await fetcher.request("GET", "https://example.test/x")
    assert sleeps == [5.0]


def test_an_answer_reads_as_json_and_knows_whether_it_worked() -> None:
    assert Answer(200, {}, b'{"a": 2}').json() == {"a": 2}
    assert Answer(204, {}, b"").is_success
    assert not Answer(304, {}, b"").is_success
