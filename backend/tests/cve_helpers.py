"""What the CVE tests share: the recorded answers of the five services (in tests/fixtures/cve,
trimmed from real responses), a fake network that serves them, and a clock that stands still until
a test moves it."""

import gzip
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2

from app.cve.http import CircuitBreaker, Fetcher, TokenBucket
from app.cve.service import Enrichment
from app.cve.sources import (
    CirclSource,
    EpssSource,
    KevSource,
    NvdSource,
    OsvSource,
)

FIXTURES = Path(__file__).parent / "fixtures" / "cve"
LOG4SHELL = "CVE-2021-44228"
LOG4SHELL_2 = "CVE-2021-45046"
LOG4SHELL_3 = "CVE-2021-45105"


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def recorded_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class Clock:
    """A clock that says the same time until `advance` moves it (both for rate limits and for the
    cache's age)."""

    def __init__(self) -> None:
        self.at = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.at

    def seconds(self) -> float:
        return self.at.timestamp()

    def advance(self, **delta: float) -> None:
        self.at += timedelta(**delta)


def json_answer(body: Any, status: int = 200, **headers: str) -> httpx2.Response:
    return httpx2.Response(status, json=body, headers=headers)


class Net:
    """The five services, as recorded. `offline` makes every call fail the way a network does;
    `calls` says what was asked."""

    def __init__(self) -> None:
        self.offline = False
        self.down: set[str] = set()  # hosts that answer 503
        self.calls: list[str] = []
        self.keys: list[str | None] = []
        self.not_modified = 0
        self.kev_etag = "kev-1"
        self.epss_etag = "epss-1"
        self.kev_body: Any = recorded("kev.json")
        self.epss_bulk = recorded_bytes("epss_bulk.csv.gz")

    def asked(self, host: str) -> int:
        return sum(1 for one in self.calls if f" {host}/" in one)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        host = request.url.host
        self.calls.append(f"{request.method} {host}{request.url.path}")
        if self.offline:
            raise httpx2.ConnectError("the network is off", request=request)
        if host in self.down:
            return httpx2.Response(503)
        services: dict[str, Callable[[httpx2.Request], httpx2.Response]] = {
            "services.nvd.nist.gov": self._nvd,
            "www.cisa.gov": self._kev,
            "api.first.org": self._epss_api,
            "epss.empiricalsecurity.com": self._epss_file,
            "api.osv.dev": lambda _r: json_answer(recorded("osv_query.json")),
            "vulnerability.circl.lu": self._circl,
        }
        return services[host](request)

    def _kev(self, request: httpx2.Request) -> httpx2.Response:
        return self._conditional(request, self.kev_etag, lambda: json_answer(self.kev_body))

    def _epss_file(self, request: httpx2.Request) -> httpx2.Response:
        return self._conditional(
            request, self.epss_etag, lambda: httpx2.Response(200, content=self.epss_bulk)
        )

    def _circl(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith(LOG4SHELL):
            return json_answer(recorded("circl.json"))
        return httpx2.Response(404)

    def _conditional(
        self, request: httpx2.Request, etag: str, full: Callable[[], httpx2.Response]
    ) -> httpx2.Response:
        if request.headers.get("If-None-Match") == etag:
            self.not_modified += 1
            return httpx2.Response(304)
        response = full()
        response.headers["ETag"] = etag
        response.headers["Last-Modified"] = "Sun, 29 Nov 2026 03:00:00 GMT"
        return response

    def _nvd(self, request: httpx2.Request) -> httpx2.Response:
        self.keys.append(request.headers.get("apiKey"))
        params = request.url.params
        search = recorded("nvd_search.json")
        if "cveId" in params:
            wanted = params["cveId"]
            if wanted == LOG4SHELL:
                return json_answer(recorded("nvd_log4shell.json"))
            found = [one for one in search["vulnerabilities"] if one["cve"]["id"] == wanted]
            return json_answer({"vulnerabilities": found})
        return json_answer(search)

    def _epss_api(self, request: httpx2.Request) -> httpx2.Response:
        wanted = request.url.params["cve"].split(",")
        body = recorded("epss.json")
        body["data"] = [one for one in body["data"] if one["cve"] in wanted]
        return json_answer(body)


def fetcher(name: str, net: Net, clock: Clock, *, limit: int = 1000) -> Fetcher:
    async def nobody_sleeps(_seconds: float) -> None:
        return None

    return Fetcher(
        name,
        TokenBucket(limit, 30, clock.seconds),
        CircuitBreaker(3, 300, clock.seconds),
        transport=httpx2.MockTransport(net.handle),
        sleep=nobody_sleeps,
        jitter=lambda: 0.0,
        retries=1,
    )


def enrichment(net: Net, clock: Clock) -> Enrichment:
    return Enrichment(
        nvd=NvdSource(fetcher("NVD", net, clock)),
        circl=CirclSource(fetcher("CIRCL", net, clock)),
        osv=OsvSource(fetcher("OSV", net, clock)),
        kev=KevSource(fetcher("CISA KEV", net, clock)),
        epss=EpssSource(fetcher("EPSS", net, clock), "https://epss.empiricalsecurity.com/x.csv.gz"),
        now=clock.now,
    )


def bulk_file(
    *rows: str, header: str = "#model_version:v1,score_date:2026-11-29T12:55:00Z"
) -> bytes:
    return gzip.compress(("\n".join([header, "cve,epss,percentile", *rows]) + "\n").encode())
