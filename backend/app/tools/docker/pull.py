"""Pulling an image: progress for the page, failures in words, retries that wait longer each time.

Only a problem that may go away by itself is retried (the network, the registry, a rate limit).
A half-pulled image is never reported as ready: the pull counts only when Docker has the image and
says it has the digest that was asked for.
"""

import asyncio
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, cast

from app.tools.docker.engine import DockerEngine, DockerError
from app.tools.docker.lock import split_reference

ATTEMPTS = 4
BASE_DELAY_S = 1.0
MAX_DELAY_S = 30.0


class PullFailure(StrEnum):
    """Why a pull failed, in terms that tell the person what to do."""

    NO_NETWORK = "no_network"
    REGISTRY_UNREACHABLE = "registry_unreachable"
    RATE_LIMITED = "rate_limited"
    UNAUTHORIZED = "unauthorized"
    DISK_SPACE = "disk_space"
    DIGEST_MISMATCH = "digest_mismatch"
    NOT_FOUND = "not_found"
    NOT_ALLOWED = "not_allowed"
    FAILED = "failed"

    @property
    def retryable(self) -> bool:
        return self in (
            PullFailure.NO_NETWORK,
            PullFailure.REGISTRY_UNREACHABLE,
            PullFailure.RATE_LIMITED,
        )


ADVICE = {
    PullFailure.NO_NETWORK: "Docker could not reach the network. Check the connection and DNS.",
    PullFailure.REGISTRY_UNREACHABLE: "The image registry did not answer. Try again in a moment.",
    PullFailure.RATE_LIMITED: "The registry is limiting pulls. Wait a few minutes and try again.",
    PullFailure.UNAUTHORIZED: "The registry refused the pull: credentials are missing or wrong.",
    PullFailure.DISK_SPACE: "Docker has no room for the image. Free some disk space and try again.",
    PullFailure.DIGEST_MISMATCH: "The image does not have the digest the lock file asks for.",
    PullFailure.NOT_FOUND: "The registry does not have this image.",
    PullFailure.NOT_ALLOWED: "That image is not in the lock file or the allow-list.",
    PullFailure.FAILED: "The pull failed for a reason Docker did not make clear.",
}

# Phrases Docker and registries use, checked in order: the first group that matches decides.
_PATTERNS: tuple[tuple[PullFailure, re.Pattern[str]], ...] = (
    (PullFailure.DISK_SPACE, re.compile(r"no space left|disk quota", re.I)),
    (PullFailure.DIGEST_MISMATCH, re.compile(r"digest.*(mismatch|invalid|does not match)", re.I)),
    (PullFailure.RATE_LIMITED, re.compile(r"toomanyrequests|rate limit|too many requests", re.I)),
    (
        PullFailure.UNAUTHORIZED,
        re.compile(r"unauthorized|denied|authentication required|forbidden", re.I),
    ),
    (PullFailure.NOT_FOUND, re.compile(r"not found|manifest unknown|name unknown", re.I)),
    (
        PullFailure.NO_NETWORK,
        re.compile(r"no such host|network is unreachable|no route to host|temporary failure", re.I),
    ),
    (
        PullFailure.REGISTRY_UNREACHABLE,
        re.compile(
            r"timeout|timed out|connection (refused|reset)|\beof\b|tls|handshake|bad gateway",
            re.I,
        ),
    ),
)
_STATUSES = {
    401: PullFailure.UNAUTHORIZED,
    403: PullFailure.UNAUTHORIZED,
    404: PullFailure.NOT_FOUND,
    429: PullFailure.RATE_LIMITED,
}


def classify(status: int | None, message: str) -> PullFailure:
    """What a failed pull means. The words of the message are read first because Docker answers
    200 and puts the error in the stream; a status says more when the words say nothing."""
    for failure, pattern in _PATTERNS:
        if pattern.search(message):
            return failure
    if status in _STATUSES:
        return _STATUSES[status]
    if status is not None and status >= 500:
        return PullFailure.REGISTRY_UNREACHABLE
    return PullFailure.FAILED


def delay_for(attempt: int, rng: Callable[[], float]) -> float:
    """Full jitter: a random time up to a ceiling that doubles each attempt (the first is 0)."""
    return rng() * min(MAX_DELAY_S, BASE_DELAY_S * 2**attempt)


@dataclass
class PullProgress:
    """How far a pull is, from the events Docker streams: each layer has its own count of bytes."""

    layers: dict[str, tuple[int, int]] = field(default_factory=dict[str, tuple[int, int]])
    status: str = ""

    def update(self, event: dict[str, Any]) -> None:
        """Take one event of the stream."""
        status = event.get("status")
        if isinstance(status, str):
            self.status = status
        layer = event.get("id")
        detail = cast("dict[str, Any]", event.get("progressDetail"))
        if isinstance(layer, str) and isinstance(event.get("progressDetail"), dict):
            current = detail.get("current")
            total = detail.get("total")
            if isinstance(current, int) and isinstance(total, int) and total > 0:
                self.layers[layer] = (min(current, total), total)
        elif isinstance(layer, str) and status in ("Pull complete", "Already exists"):
            done = self.layers.get(layer, (1, 1))[1]
            self.layers[layer] = (done, done)

    @property
    def bytes_done(self) -> int:
        return sum(done for done, _ in self.layers.values())

    @property
    def bytes_total(self) -> int:
        return sum(total for _, total in self.layers.values())

    @property
    def percent(self) -> int:
        """Whole percent of the bytes known so far (layers appear as Docker finds them)."""
        total = self.bytes_total
        return 0 if total == 0 else min(100, self.bytes_done * 100 // total)

    def snapshot(self) -> dict[str, str | int]:
        """What the page shows."""
        return {
            "status": self.status,
            "layers": len(self.layers),
            "bytes_done": self.bytes_done,
            "bytes_total": self.bytes_total,
            "percent": self.percent,
        }


@dataclass(frozen=True)
class PullResult:
    """How a pull ended. `failure` is None when the image is ready."""

    reference: str
    failure: PullFailure | None
    detail: str
    attempts: int

    @property
    def ok(self) -> bool:
        return self.failure is None


Report = Callable[[PullProgress], Awaitable[None]]


async def _once(
    engine: DockerEngine, reference: str, progress: PullProgress, report: Report | None
) -> None:
    async for event in engine.pull_events(reference):
        progress.update(event)
        if report is not None:
            await report(progress)
    digest = (split_reference(reference) or ("", "", ""))[2]
    if not any(one.endswith(f"@{digest}") for one in await engine.repo_digests(reference)):
        raise DockerError(0, "the digest of the pulled image does not match the one asked for")


async def pull_image(
    engine: DockerEngine,
    reference: str,
    report: Report | None = None,
    *,
    attempts: int = ATTEMPTS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: Callable[[], float] = random.random,
) -> PullResult:
    """Pull `reference`, telling `report` how far it is. Retries a problem that may pass."""
    progress = PullProgress()
    failure = PullFailure.FAILED
    for attempt in range(attempts):
        if attempt:
            await sleep(delay_for(attempt, rng))
            progress = PullProgress()
        try:
            await _once(engine, reference, progress, report)
        except DockerError as error:
            failure = classify(error.status, error.message)
            if not failure.retryable:
                return PullResult(reference, failure, ADVICE[failure], attempt + 1)
        else:
            return PullResult(reference, None, "", attempt + 1)
    return PullResult(reference, failure, ADVICE[failure], attempts)
