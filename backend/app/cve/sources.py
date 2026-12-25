"""The five public sources, each behind a small client that turns its answer into the plain facts
the app keeps. The answers are untrusted: every field is checked for its type and size, and what
does not fit is left out rather than guessed.

- NVD (NIST): the description, CVSS and affected products of a CVE, and which CVEs a product and
  version have. An API key, when there is one, raises the limit from 5 to 50 calls per 30 seconds.
- CISA KEV: the list of CVEs known to be exploited, one file, downloaded daily.
- FIRST EPSS: the chance a CVE is exploited in the next 30 days. The numbers come as text.
- OSV: the CVEs of a package (by ecosystem and version).
- CIRCL: a second place to ask for a CVE when NVD cannot be reached.
"""

import asyncio
import csv
import gzip
import io
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final, cast

from app.cve.http import Answer, Fetcher, SourceError

CVE_PATTERN: Final = re.compile(r"CVE-\d{4}-\d{4,19}")
MAX_DESCRIPTION: Final = 4000
MAX_CPES: Final = 50
MAX_MATCHES: Final = 25
EPSS_BATCH: Final = 100
OSV_PAGES: Final = 5

NVD_URL: Final = "https://services.nvd.nist.gov/rest/json/cves/2.0"
KEV_URL: Final = (
    "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
)
EPSS_URL: Final = "https://api.first.org/data/v1/epss"
EPSS_BULK_URL: Final = "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz"
OSV_URL: Final = "https://api.osv.dev/v1/query"
CIRCL_URL: Final = "https://vulnerability.circl.lu/api/cve/"

NOT_MODIFIED: Final = frozenset({304})
NOT_FOUND: Final = frozenset({404})


@dataclass(frozen=True)
class Facts:
    """What NVD or CIRCL said about one CVE."""

    cve_id: str
    source: str
    description: str
    cvss_score: Decimal | None
    cvss_vector: str | None
    cvss_version: str | None
    severity: str | None
    published: datetime | None
    modified: datetime | None
    cpes: tuple[str, ...]


@dataclass(frozen=True)
class KevEntry:
    cve_id: str
    vendor: str
    product: str
    name: str
    added: date | None
    due: date | None
    ransomware: bool
    action: str


@dataclass(frozen=True)
class EpssScore:
    cve_id: str
    epss: Decimal
    percentile: Decimal
    day: date | None


@dataclass(frozen=True)
class Download[T]:
    """A bulk file: what was in it (None when the server said it had not changed) and the
    validators to send with the next request."""

    rows: list[T] | None
    etag: str | None
    last_modified: str | None


# --- small, careful readers ------------------------------------------------------------------


def _text(value: object, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        found = Decimal(str(value))
    except InvalidOperation:
        return None
    return found if found.is_finite() else None


def _score(value: object, top: Decimal) -> Decimal | None:
    found = _decimal(value)
    return found if found is not None and Decimal(0) <= found <= top else None


def _when(value: object) -> datetime | None:
    """A timestamp as the sources write it (no zone means UTC)."""
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _day(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _list(value: object) -> list[Any]:
    return cast("list[Any]", value) if isinstance(value, list) else []


def _dict(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _json(answer: Answer, name: str) -> dict[str, Any]:
    try:
        return _dict(answer.json())
    except ValueError as error:
        raise SourceError(f"{name} sent an answer that is not JSON") from error


def valid_id(text: str) -> bool:
    return CVE_PATTERN.fullmatch(text) is not None


# --- NVD -------------------------------------------------------------------------------------

_NVD_METRICS: Final = ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2")


def _nvd_metric(metrics: dict[str, Any]) -> tuple[Decimal, str, str, str | None] | None:
    """The best CVSS rating: the newest version, and NVD's own ("Primary") within it."""
    for name in _NVD_METRICS:
        entries = [_dict(one) for one in _list(metrics.get(name))]
        entries.sort(key=lambda one: one.get("type") != "Primary")
        for entry in entries:
            data = _dict(entry.get("cvssData"))
            score = _score(data.get("baseScore"), Decimal(10))
            vector = _text(data.get("vectorString"), 200)
            if score is not None and vector:
                severity = data.get("baseSeverity", entry.get("baseSeverity"))
                level = severity.lower() if isinstance(severity, str) else None
                return score, vector, _text(data.get("version"), 4), level
    return None


def _nvd_cpes(configurations: list[Any]) -> tuple[str, ...]:
    found: list[str] = []
    for configuration in configurations:
        for node in _list(_dict(configuration).get("nodes")):
            for match in _list(_dict(node).get("cpeMatch")):
                one = _dict(match)
                criteria = _text(one.get("criteria"), 300)
                if one.get("vulnerable") is True and criteria and criteria not in found:
                    found.append(criteria)
    return tuple(found[:MAX_CPES])


def nvd_facts(item: object) -> Facts | None:
    cve = _dict(_dict(item).get("cve"))
    cve_id = cve.get("id")
    if not isinstance(cve_id, str) or not valid_id(cve_id):
        return None
    english = [
        _dict(one) for one in _list(cve.get("descriptions")) if _dict(one).get("lang") == "en"
    ]
    rated = _nvd_metric(_dict(cve.get("metrics")))
    return Facts(
        cve_id=cve_id,
        source="nvd",
        description=_text(english[0].get("value"), MAX_DESCRIPTION) if english else "",
        cvss_score=rated[0] if rated else None,
        cvss_vector=rated[1] if rated else None,
        cvss_version=rated[2] if rated else None,
        severity=rated[3] if rated else None,
        published=_when(cve.get("published")),
        modified=_when(cve.get("lastModified")),
        cpes=_nvd_cpes(_list(cve.get("configurations"))),
    )


class NvdSource:
    """NIST's National Vulnerability Database, API 2.0."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher
        # The API key from the settings; the service sets it before it asks.
        self.key: str | None = None

    async def _get(self, params: dict[str, str]) -> dict[str, Any]:
        key = self.key
        # The documented limits: 5 calls in a rolling 30 seconds, 50 with a key.
        self.fetcher.bucket.limit = 50 if key else 5
        headers = {"apiKey": key} if key else None
        answer = await self.fetcher.request("GET", NVD_URL, params=params, headers=headers)
        return _json(answer, "NVD")

    async def cve(self, cve_id: str) -> Facts | None:
        body = await self._get({"cveId": cve_id})
        found = [nvd_facts(one) for one in _list(body.get("vulnerabilities"))]
        return next((one for one in found if one is not None and one.cve_id == cve_id), None)

    async def matching(self, cpe: str) -> list[Facts]:
        """The CVEs that name a product and version (a CPE 2.3 name, `*` for what is unknown)."""
        body = await self._get({"virtualMatchString": cpe, "resultsPerPage": str(MAX_MATCHES)})
        found = [nvd_facts(one) for one in _list(body.get("vulnerabilities"))]
        return [one for one in found if one is not None][:MAX_MATCHES]


# --- CISA KEV --------------------------------------------------------------------------------


def _conditional(etag: str | None, last_modified: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    return headers


def kev_entries(body: dict[str, Any]) -> list[KevEntry]:
    entries: list[KevEntry] = []
    for item in _list(body.get("vulnerabilities")):
        one = _dict(item)
        cve_id = one.get("cveID")
        if isinstance(cve_id, str) and valid_id(cve_id):
            entries.append(
                KevEntry(
                    cve_id=cve_id,
                    vendor=_text(one.get("vendorProject"), 300),
                    product=_text(one.get("product"), 300),
                    name=_text(one.get("vulnerabilityName"), 500),
                    added=_day(one.get("dateAdded")),
                    due=_day(one.get("dueDate")),
                    ransomware=one.get("knownRansomwareCampaignUse") == "Known",
                    action=_text(one.get("requiredAction"), 1000),
                )
            )
    return entries


class KevSource:
    """CISA's Known Exploited Vulnerabilities catalog."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher

    async def catalog(
        self, etag: str | None = None, last_modified: str | None = None
    ) -> Download[KevEntry]:
        answer = await self.fetcher.request(
            "GET", KEV_URL, headers=_conditional(etag, last_modified), accept=NOT_MODIFIED
        )
        if answer.status_code == 304:
            return Download(None, etag, last_modified)
        return Download(
            kev_entries(_json(answer, "CISA KEV")),
            answer.headers.get("etag"),
            answer.headers.get("last-modified"),
        )


# --- FIRST EPSS ------------------------------------------------------------------------------


def _epss(cve_id: object, epss: object, percentile: object, day: object) -> EpssScore | None:
    score = _score(epss, Decimal(1))
    rank = _score(percentile, Decimal(1))
    if not isinstance(cve_id, str) or not valid_id(cve_id) or score is None or rank is None:
        return None
    return EpssScore(cve_id, score, rank, _day(day))


class EpssSource:
    """FIRST's Exploit Prediction Scoring System: the API for a few CVEs, the daily file for all."""

    def __init__(self, fetcher: Fetcher, bulk_url: str = EPSS_BULK_URL) -> None:
        self.fetcher = fetcher
        self.bulk_url = bulk_url

    async def scores(self, ids: Iterable[str]) -> list[EpssScore]:
        wanted = sorted(set(ids))
        found: list[EpssScore] = []
        for start in range(0, len(wanted), EPSS_BATCH):
            answer = await self.fetcher.request(
                "GET", EPSS_URL, params={"cve": ",".join(wanted[start : start + EPSS_BATCH])}
            )
            for item in _list(_json(answer, "EPSS").get("data")):
                one = _dict(item)
                score = _epss(
                    one.get("cve"), one.get("epss"), one.get("percentile"), one.get("date")
                )
                if score is not None:
                    found.append(score)
        return found

    async def bulk(
        self, etag: str | None = None, last_modified: str | None = None
    ) -> Download[EpssScore]:
        # The "current" file is a redirect to the file of the day.
        answer = await self.fetcher.request(
            "GET",
            self.bulk_url,
            headers=_conditional(etag, last_modified),
            accept=NOT_MODIFIED,
            follow=True,
        )
        if answer.status_code == 304:
            return Download(None, etag, last_modified)
        return Download(
            # Seconds of work for the whole file, so it is kept off the event loop.
            await asyncio.to_thread(parse_epss_file, answer.content),
            answer.headers.get("etag"),
            answer.headers.get("last-modified"),
        )


def parse_epss_file(content: bytes) -> list[EpssScore]:
    """The daily file: gzip text, a first line `#model_version:…,score_date:…Z`, then `cve,epss,
    percentile`."""
    try:
        text = gzip.decompress(content).decode()
    except (OSError, EOFError, UnicodeDecodeError) as error:
        raise SourceError("EPSS sent a file that cannot be read") from error
    lines = text.splitlines()
    day: date | None = None
    if lines and lines[0].startswith("#"):
        match = re.search(r"score_date:([0-9-]{10})", lines[0])
        day = _day(match.group(1)) if match else None
        lines = lines[1:]
    scores = [
        _epss(row.get("cve"), row.get("epss"), row.get("percentile"), None)
        for row in csv.DictReader(io.StringIO("\n".join(lines)))
    ]
    return [EpssScore(one.cve_id, one.epss, one.percentile, day) for one in scores if one]


# --- OSV -------------------------------------------------------------------------------------


class OsvSource:
    """The Open Source Vulnerabilities database, for packages."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher

    async def cves(self, name: str, ecosystem: str, version: str) -> list[str]:
        """The CVE ids that touch this version of a package (their aliases, GHSA and so on, are
        followed to the CVE)."""
        found: list[str] = []
        body: dict[str, Any] = {
            "package": {"name": name, "ecosystem": ecosystem},
            "version": version,
        }
        for _ in range(OSV_PAGES):
            answer = await self.fetcher.request("POST", OSV_URL, body=body)
            page = _json(answer, "OSV")
            for item in _list(page.get("vulns")):
                one = _dict(item)
                for candidate in [one.get("id"), *_list(one.get("aliases"))]:
                    if (
                        isinstance(candidate, str)
                        and valid_id(candidate)
                        and candidate not in found
                    ):
                        found.append(candidate)
            token = page.get("next_page_token")
            if not isinstance(token, str) or not token:
                break
            body = {**body, "page_token": token}
        return found


# --- CIRCL -----------------------------------------------------------------------------------

_CIRCL_METRICS: Final = ("cvssV4_0", "cvssV3_1", "cvssV3_0", "cvssV2_0")


def _circl_metrics(containers: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every CVSS block of a record, the newest version of CVSS first."""
    sections = [_dict(containers.get("cna")), *(_dict(one) for one in _list(containers.get("adp")))]
    for name in _CIRCL_METRICS:
        for section in sections:
            for metric in _list(section.get("metrics")):
                yield _dict(_dict(metric).get(name))


def _circl_metric(containers: dict[str, Any]) -> tuple[Decimal, str, str, str | None] | None:
    for data in _circl_metrics(containers):
        score = _score(data.get("baseScore"), Decimal(10))
        vector = _text(data.get("vectorString"), 200)
        if score is not None and vector:
            severity = data.get("baseSeverity")
            return (
                score,
                vector,
                _text(data.get("version"), 4),
                severity.lower() if isinstance(severity, str) else None,
            )
    return None


def circl_facts(body: dict[str, Any], cve_id: str) -> Facts | None:
    meta = _dict(body.get("cveMetadata"))
    if meta.get("cveId") != cve_id:
        return None
    containers = _dict(body.get("containers"))
    english = [
        _dict(one)
        for one in _list(_dict(containers.get("cna")).get("descriptions"))
        if _dict(one).get("lang", "en").startswith("en")
    ]
    rated = _circl_metric(containers)
    return Facts(
        cve_id=cve_id,
        source="circl",
        description=_text(english[0].get("value"), MAX_DESCRIPTION) if english else "",
        cvss_score=rated[0] if rated else None,
        cvss_vector=rated[1] if rated else None,
        cvss_version=rated[2] if rated else None,
        severity=rated[3] if rated else None,
        published=_when(meta.get("datePublished")),
        modified=_when(meta.get("dateUpdated")),
        cpes=(),
    )


class CirclSource:
    """CIRCL's Vulnerability-Lookup, which gives the CVE record as CVE JSON 5."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher

    async def cve(self, cve_id: str) -> Facts | None:
        answer = await self.fetcher.request("GET", f"{CIRCL_URL}{cve_id}", accept=NOT_FOUND)
        if answer.status_code == 404:
            return None
        return circl_facts(_json(answer, "CIRCL"), cve_id)
