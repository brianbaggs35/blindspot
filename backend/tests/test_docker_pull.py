"""Pulling an image: progress, named failures and retries."""

import httpx2
import pytest
from tests.docker_helpers import OTHER, REF, FakeDocker, ndjson

from app.tools.docker.engine import DockerError
from app.tools.docker.pull import (
    ADVICE,
    PullFailure,
    PullProgress,
    classify,
    delay_for,
    pull_image,
)


@pytest.mark.parametrize(
    ("status", "message", "failure"),
    [
        (200, "write /var/lib/docker: no space left on device", PullFailure.DISK_SPACE),
        (200, "digest sha256:a does not match", PullFailure.DIGEST_MISMATCH),
        (200, "toomanyrequests: You have reached your pull rate limit", PullFailure.RATE_LIMITED),
        (200, "unauthorized: authentication required", PullFailure.UNAUTHORIZED),
        (200, "manifest unknown", PullFailure.NOT_FOUND),
        (200, "dial tcp: lookup ghcr.io: no such host", PullFailure.NO_NETWORK),
        (200, "net/http: TLS handshake timeout", PullFailure.REGISTRY_UNREACHABLE),
        (200, "unexpected EOF", PullFailure.REGISTRY_UNREACHABLE),
        (401, "", PullFailure.UNAUTHORIZED),
        (403, "", PullFailure.UNAUTHORIZED),
        (404, "", PullFailure.NOT_FOUND),
        (429, "", PullFailure.RATE_LIMITED),
        (502, "", PullFailure.REGISTRY_UNREACHABLE),
        (400, "weird", PullFailure.FAILED),
        (None, "weird", PullFailure.FAILED),
    ],
)
def test_a_failure_is_named(status: int | None, message: str, failure: PullFailure) -> None:
    assert classify(status, message) is failure


def test_only_what_may_pass_is_retried_and_every_failure_has_advice() -> None:
    retried = {one for one in PullFailure if one.retryable}
    assert retried == {
        PullFailure.NO_NETWORK,
        PullFailure.REGISTRY_UNREACHABLE,
        PullFailure.RATE_LIMITED,
    }
    assert set(ADVICE) == set(PullFailure)


def test_the_wait_grows_with_full_jitter_and_stops_growing() -> None:
    assert delay_for(1, lambda: 1.0) == 2.0
    assert delay_for(3, lambda: 0.5) == 4.0
    assert delay_for(10, lambda: 1.0) == 30.0
    assert delay_for(2, lambda: 0.0) == 0.0


def test_progress_counts_bytes_across_layers() -> None:
    progress = PullProgress()
    assert progress.percent == 0
    progress.update({"status": "Pulling from x"})
    progress.update(
        {"status": "Downloading", "id": "a", "progressDetail": {"current": 5, "total": 10}}
    )
    progress.update(
        {"status": "Downloading", "id": "b", "progressDetail": {"current": 99, "total": 10}}
    )
    progress.update({"status": "Waiting", "id": "c", "progressDetail": {}})
    progress.update(
        {"status": "Downloading", "id": "d", "progressDetail": {"current": "x", "total": 10}}
    )
    assert (progress.bytes_done, progress.bytes_total, progress.percent) == (15, 20, 75)
    progress.update({"status": "Pull complete", "id": "a"})
    progress.update({"status": "Already exists", "id": "z"})
    progress.update({"id": "q"})  # an event with no status and no progress changes nothing
    assert progress.percent == 100
    assert progress.snapshot()["layers"] == 3
    assert progress.status == "Already exists"


async def test_a_pull_streams_progress_and_leaves_the_image_ready() -> None:
    docker = FakeDocker()
    seen: list[int] = []

    async def report(progress: PullProgress) -> None:
        seen.append(progress.percent)

    result = await pull_image(docker.engine(), REF, report)
    assert result.ok
    assert (result.attempts, result.detail) == (1, "")
    assert seen[-1] == 100
    assert await docker.engine().has_image(REF)


async def failing(first: bytes, then: bytes | None = None) -> FakeDocker:
    docker = FakeDocker()
    docker.pull_script = [first] + ([then] if then else [])
    return docker


async def test_a_pull_that_hits_a_passing_problem_is_tried_again() -> None:
    docker = await failing(
        ndjson({"error": "dial tcp: lookup ghcr.io: no such host"}),
        ndjson({"status": "Downloaded"}),
    )
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    result = await pull_image(docker.engine(), REF, sleep=sleep, rng=lambda: 0.5)
    assert (result.ok, result.attempts, waits) == (True, 2, [1.0])


async def test_a_pull_that_keeps_failing_gives_up_with_advice() -> None:
    docker = await failing(ndjson({"error": "toomanyrequests"}))

    async def sleep(_seconds: float) -> None:
        return None

    result = await pull_image(docker.engine(), REF, attempts=3, sleep=sleep)
    assert (result.failure, result.attempts) == (PullFailure.RATE_LIMITED, 3)
    assert result.detail == ADVICE[PullFailure.RATE_LIMITED]
    assert not result.ok


async def test_a_problem_that_will_not_pass_is_not_retried() -> None:
    docker = await failing(ndjson({"error": "unauthorized: denied"}))
    result = await pull_image(docker.engine(), REF)
    assert (result.failure, result.attempts) == (PullFailure.UNAUTHORIZED, 1)


async def test_an_image_with_the_wrong_digest_is_not_called_ready() -> None:
    docker = FakeDocker()
    original = docker.pull_by_digest

    def wrong(request: httpx2.Request) -> httpx2.Response:
        answer = original(request)
        docker.images[request.url.params["fromImage"]] = [f"ghcr.io/x@{OTHER}"]
        return answer

    docker.pull_by_digest = wrong  # type: ignore[method-assign]
    result = await pull_image(docker.engine(), REF)
    assert result.failure is PullFailure.DIGEST_MISMATCH


async def test_a_refusal_from_docker_itself_is_a_failure_in_words() -> None:
    docker = FakeDocker()
    docker.pull_status = 500
    result = await pull_image(docker.engine(), REF, attempts=1)
    assert result.failure is PullFailure.REGISTRY_UNREACHABLE
    events = docker.engine().pull_events(REF)
    with pytest.raises(DockerError):
        async for _ in events:
            pass
