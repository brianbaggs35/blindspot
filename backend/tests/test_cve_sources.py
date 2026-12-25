"""Each source against what it really answered (tests/fixtures/cve), and against answers that are
wrong in every way an outside service can be wrong."""

import gzip
import json
import threading
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from tests.cve_helpers import (
    LOG4SHELL,
    LOG4SHELL_2,
    Clock,
    Net,
    bulk_file,
    fetcher,
    recorded,
)

from app.cve import sources
from app.cve.http import SourceError
from app.cve.sources import (
    EPSS_BULK_URL,
    CirclSource,
    EpssSource,
    KevSource,
    NvdSource,
    OsvSource,
    circl_facts,
    kev_entries,
    nvd_facts,
    parse_epss_file,
    valid_id,
)


def sources_on(net: Net) -> tuple[NvdSource, KevSource, EpssSource, OsvSource, CirclSource]:
    clock = Clock()
    return (
        NvdSource(fetcher("NVD", net, clock)),
        KevSource(fetcher("CISA KEV", net, clock)),
        EpssSource(fetcher("EPSS", net, clock), "https://epss.empiricalsecurity.com/x.csv.gz"),
        OsvSource(fetcher("OSV", net, clock)),
        CirclSource(fetcher("CIRCL", net, clock)),
    )


def test_a_cve_id_is_exactly_that() -> None:
    assert valid_id("CVE-2021-44228")
    assert valid_id("CVE-2026-1234567")
    assert not valid_id("cve-2021-44228")
    assert not valid_id("CVE-2021-44228 ")
    assert not valid_id("CVE-21-44228")
    assert not valid_id("GHSA-3pxv-7cmr-fjr4")


# --- NVD -------------------------------------------------------------------------------------


async def test_nvd_gives_the_description_the_primary_cvss_and_the_affected_products() -> None:
    net = Net()
    nvd = sources_on(net)[0]
    facts = await nvd.cve(LOG4SHELL)
    assert facts is not None
    assert facts.source == "nvd"
    assert "Log4j2" in facts.description
    assert facts.cvss_score == Decimal("10.0")
    assert facts.cvss_version == "3.1"
    assert facts.cvss_vector is not None
    assert facts.cvss_vector.startswith("CVSS:3.1/")
    assert facts.severity == "critical"
    assert facts.published == datetime(2021, 12, 10, 10, 15, 9, 143000, tzinfo=UTC)
    assert facts.modified is not None
    assert facts.cpes
    assert all(one.startswith("cpe:2.3:") for one in facts.cpes)


async def test_nvd_with_no_such_cve_gives_nothing() -> None:
    net = Net()
    nvd = sources_on(net)[0]
    assert await nvd.cve("CVE-2000-0001") is None


async def test_nvd_is_asked_with_the_key_and_the_limit_that_goes_with_it() -> None:
    net = Net()
    nvd = sources_on(net)[0]
    await nvd.cve(LOG4SHELL)
    assert nvd.fetcher.bucket.limit == 5
    nvd.key = "abcd1234-abcd"
    await nvd.cve(LOG4SHELL)
    assert nvd.fetcher.bucket.limit == 50
    assert net.keys == [None, "abcd1234-abcd"]


async def test_nvd_matching_a_product_returns_its_cves() -> None:
    net = Net()
    nvd = sources_on(net)[0]
    found = await nvd.matching("cpe:2.3:a:apache:log4j:2.14.1:*:*:*:*:*:*:*")
    assert [one.cve_id for one in found] == [LOG4SHELL, LOG4SHELL_2, "CVE-2021-45105"]


async def test_nvd_that_is_not_json_is_a_source_error() -> None:
    net = Net()
    nvd = sources_on(net)[0]
    nvd.fetcher.transport = httpx2.MockTransport(lambda _r: httpx2.Response(200, content=b"<html>"))
    with pytest.raises(SourceError, match="NVD sent an answer that is not JSON"):
        await nvd.cve(LOG4SHELL)


def one(**changes: Any) -> dict[str, Any]:
    cve: dict[str, Any] = {
        "id": LOG4SHELL,
        "descriptions": [{"lang": "es", "value": "hola"}, {"lang": "en", "value": "hello"}],
        "published": "2021-12-10T10:15:09.143",
        "lastModified": "not a date",
        "metrics": {
            "cvssMetricV31": [
                {
                    "type": "Secondary",
                    "cvssData": {
                        "baseScore": 5.0,
                        "vectorString": "CVSS:3.1/AV:N",
                        "version": "3.1",
                        "baseSeverity": "MEDIUM",
                    },
                },
                {
                    "type": "Primary",
                    "cvssData": {
                        "baseScore": "9.8",
                        "vectorString": "CVSS:3.1/AV:L",
                        "version": "3.1",
                        "baseSeverity": "CRITICAL",
                    },
                },
            ]
        },
    }
    cve.update(changes)
    return {"cve": cve}


def test_the_primary_rating_wins_and_text_numbers_and_dates_without_a_zone_are_read() -> None:
    facts = nvd_facts(one())
    assert facts is not None
    assert facts.description == "hello"
    assert facts.cvss_score == Decimal("9.8")
    assert facts.cvss_vector == "CVSS:3.1/AV:L"
    assert facts.published == datetime(2021, 12, 10, 10, 15, 9, 143000, tzinfo=UTC)
    assert facts.modified is None  # a date it cannot read is left out, not guessed


def test_the_newest_cvss_version_wins() -> None:
    metrics = one()["cve"]["metrics"] | {
        "cvssMetricV40": [
            {
                "type": "Primary",
                "baseSeverity": "HIGH",
                "cvssData": {"baseScore": 7.5, "vectorString": "CVSS:4.0/AV:N", "version": "4.0"},
            }
        ]
    }
    facts = nvd_facts(one(metrics=metrics))
    assert facts is not None
    assert (facts.cvss_version, facts.severity) == ("4.0", "high")


@pytest.mark.parametrize(
    "metrics",
    [
        {},
        {"cvssMetricV31": "not a list"},
        {"cvssMetricV31": [{"cvssData": {"baseScore": 11, "vectorString": "x"}}]},  # over 10
        {"cvssMetricV31": [{"cvssData": {"baseScore": True, "vectorString": "x"}}]},
        {"cvssMetricV31": [{"cvssData": {"baseScore": "NaN", "vectorString": "x"}}]},
        {"cvssMetricV31": [{"cvssData": {"baseScore": "ten", "vectorString": "x"}}]},
        {"cvssMetricV31": [{"cvssData": {"baseScore": 5, "vectorString": ""}}]},
        {"cvssMetricV31": [{"cvssData": {"baseScore": [5], "vectorString": "x"}}]},
    ],
)
def test_a_rating_that_is_missing_or_wrong_is_no_rating(metrics: dict[str, Any]) -> None:
    facts = nvd_facts(one(metrics=metrics))
    assert facts is not None
    assert (facts.cvss_score, facts.cvss_vector, facts.cvss_version, facts.severity) == (
        None,
        None,
        None,
        None,
    )


def test_the_severity_can_sit_on_the_entry_and_may_be_absent() -> None:
    metrics = {
        "cvssMetricV2": [
            {"baseSeverity": "HIGH", "cvssData": {"baseScore": 7.0, "vectorString": "AV:N"}},
            {"cvssData": {"baseScore": 7.0, "vectorString": "AV:N"}},
        ]
    }
    facts = nvd_facts(one(metrics=metrics))
    assert facts is not None
    assert facts.severity == "high"
    metrics = {"cvssMetricV2": [{"cvssData": {"baseScore": 7.0, "vectorString": "AV:N"}}]}
    facts = nvd_facts(one(metrics=metrics))
    assert facts is not None
    assert facts.severity is None


@pytest.mark.parametrize("item", [None, 3, {}, {"cve": 4}, {"cve": {"id": 4}}, one(id="nope")])
def test_an_item_that_is_not_a_cve_is_skipped(item: object) -> None:
    assert nvd_facts(item) is None


def test_a_description_is_cut_to_its_limit_and_a_missing_one_is_empty() -> None:
    facts = nvd_facts(one(descriptions=[{"lang": "en", "value": "x" * 9000}]))
    assert facts is not None
    assert len(facts.description) == sources.MAX_DESCRIPTION
    facts = nvd_facts(one(descriptions=[{"lang": "es", "value": "hola"}]))
    assert facts is not None
    assert facts.description == ""


def test_only_vulnerable_products_are_kept_once_each_and_not_too_many() -> None:
    def match(criteria: object, vulnerable: object = True) -> dict[str, Any]:
        return {"vulnerable": vulnerable, "criteria": criteria}

    many = [match(f"cpe:2.3:a:v:p:{n}:*:*:*:*:*:*:*") for n in range(80)]
    configurations = [
        {"nodes": [{"cpeMatch": [match("cpe:2.3:a:v:p:1"), match("cpe:2.3:a:v:p:1")]}]},
        {"nodes": [{"cpeMatch": [match("cpe:2.3:o:v:os:1", False), match(5), match("")]}]},
        {"nodes": "x"},
        "x",
        {"nodes": [{"cpeMatch": many}]},
    ]
    facts = nvd_facts(one(configurations=configurations))
    assert facts is not None
    assert len(facts.cpes) == sources.MAX_CPES
    assert facts.cpes[0] == "cpe:2.3:a:v:p:1"
    assert facts.cpes.count("cpe:2.3:a:v:p:1") == 1
    assert "cpe:2.3:o:v:os:1" not in facts.cpes


# --- CISA KEV --------------------------------------------------------------------------------


async def test_the_kev_catalog_is_read_with_its_validators() -> None:
    net = Net()
    kev = sources_on(net)[1]
    download = await kev.catalog()
    assert download.rows is not None
    assert [one.cve_id for one in download.rows] == [LOG4SHELL_2, LOG4SHELL, "CVE-2024-10441"]
    first = download.rows[0]
    assert first.ransomware
    assert first.vendor == "Apache"
    assert first.added == date(2023, 5, 1)
    assert first.due == date(2023, 5, 22)
    assert download.etag == "kev-1"
    assert download.last_modified == "Sun, 29 Nov 2026 03:00:00 GMT"


async def test_a_kev_catalog_that_has_not_changed_is_one_small_request() -> None:
    net = Net()
    kev = sources_on(net)[1]
    first = await kev.catalog()
    again = await kev.catalog(first.etag, first.last_modified)
    assert again.rows is None
    assert (again.etag, again.last_modified) == (first.etag, first.last_modified)


async def test_a_kev_catalog_that_is_not_json_is_a_source_error() -> None:
    net = Net()
    kev = sources_on(net)[1]
    kev.fetcher.transport = httpx2.MockTransport(lambda _r: httpx2.Response(200, content=b"nope"))
    with pytest.raises(SourceError, match="CISA KEV sent an answer that is not JSON"):
        await kev.catalog()


def test_kev_entries_that_are_wrong_are_skipped_and_the_rest_are_cut_to_size() -> None:
    body = {
        "vulnerabilities": [
            {"cveID": "CVE-2021-1", "vendorProject": "x"},
            {"cveID": 4},
            "x",
            {
                "cveID": "CVE-2021-44228",
                "vendorProject": "v" * 900,
                "dateAdded": "yesterday",
                "dueDate": None,
                "knownRansomwareCampaignUse": "Unknown",
            },
        ]
    }
    (entry,) = kev_entries(body)
    assert len(entry.vendor) == 300
    assert (entry.added, entry.due, entry.ransomware) == (None, None, False)
    assert kev_entries({"vulnerabilities": "x"}) == []


# --- FIRST EPSS ------------------------------------------------------------------------------


async def test_epss_scores_come_as_text_and_are_numbers_here() -> None:
    net = Net()
    epss = sources_on(net)[2]
    found = await epss.scores([LOG4SHELL, LOG4SHELL_2, LOG4SHELL])
    assert {one.cve_id: one.epss for one in found} == {
        LOG4SHELL: Decimal("0.99999"),
        LOG4SHELL_2: Decimal("0.99978"),
    }
    assert found[0].day == date(2026, 11, 29)


async def test_epss_is_asked_a_hundred_at_a_time_and_nothing_at_all_for_no_ids() -> None:
    net = Net()
    epss = sources_on(net)[2]
    assert await epss.scores([]) == []
    assert net.calls == []
    ids = [f"CVE-2021-{n:05d}" for n in range(250)]
    await epss.scores(ids)
    assert len(net.calls) == 3


async def test_epss_rows_that_are_wrong_are_skipped() -> None:
    body = {
        "data": [
            {"cve": LOG4SHELL, "epss": "2", "percentile": "0.5"},
            {"cve": LOG4SHELL, "epss": "0.5", "percentile": "-1"},
            {"cve": "x", "epss": "0.5", "percentile": "0.5"},
            {"cve": LOG4SHELL, "epss": "0.5", "percentile": "0.5", "date": "2026-11-29"},
            "x",
        ]
    }
    net = Net()
    epss = sources_on(net)[2]
    epss.fetcher.transport = httpx2.MockTransport(lambda _r: httpx2.Response(200, json=body))
    found = await epss.scores([LOG4SHELL])
    assert [(one.cve_id, one.epss) for one in found] == [(LOG4SHELL, Decimal("0.5"))]


async def test_the_epss_daily_file_is_read_and_a_second_download_can_be_skipped() -> None:
    net = Net()
    epss = sources_on(net)[2]
    first = await epss.bulk()
    assert first.rows is not None
    assert {one.cve_id for one in first.rows} == {LOG4SHELL, LOG4SHELL_2, "CVE-2020-0001"}
    assert {one.day for one in first.rows} == {date(2026, 11, 29)}
    again = await epss.bulk(first.etag, first.last_modified)
    assert again.rows is None


async def test_the_current_epss_file_is_followed_to_the_file_of_the_day() -> None:
    asked: list[tuple[str, str | None]] = []

    def redirecting(request: httpx2.Request) -> httpx2.Response:
        asked.append((str(request.url), request.headers.get("if-none-match")))
        if request.url.path == "/epss_scores-current.csv.gz":
            return httpx2.Response(302, headers={"location": "/epss_scores-2026-11-29.csv.gz"})
        return httpx2.Response(200, content=bulk_file("CVE-2021-44228,0.5,0.5"))

    epss = sources_on(Net())[2]
    epss.bulk_url = EPSS_BULK_URL
    epss.fetcher.transport = httpx2.MockTransport(redirecting)
    found = await epss.bulk('"yesterday"')
    assert found.rows is not None
    assert [one.cve_id for one in found.rows] == [LOG4SHELL]
    assert asked == [
        ("https://epss.empiricalsecurity.com/epss_scores-current.csv.gz", '"yesterday"'),
        ("https://epss.empiricalsecurity.com/epss_scores-2026-11-29.csv.gz", '"yesterday"'),
    ]


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/epss.csv.gz",
        "http://epss.empiricalsecurity.com/epss.csv.gz",
        "//evil.example/epss.csv.gz",
        "/epss_scores-current.csv.gz",  # round in a circle
    ],
)
async def test_a_redirect_elsewhere_or_for_ever_is_not_followed(location: str) -> None:
    asked: list[str] = []

    def redirecting(request: httpx2.Request) -> httpx2.Response:
        asked.append(request.url.host)
        return httpx2.Response(302, headers={"location": location})

    epss = sources_on(Net())[2]
    epss.bulk_url = EPSS_BULK_URL
    epss.fetcher.transport = httpx2.MockTransport(redirecting)
    with pytest.raises(SourceError, match="EPSS sent the request elsewhere"):
        await epss.bulk()
    assert set(asked) == {"epss.empiricalsecurity.com"}
    assert len(asked) <= 4


async def test_a_redirect_is_a_failure_where_none_is_expected() -> None:
    epss = sources_on(Net())[2]
    epss.fetcher.transport = httpx2.MockTransport(
        lambda _r: httpx2.Response(302, headers={"location": "/else"})
    )
    with pytest.raises(SourceError, match="EPSS answered 302"):
        await epss.scores([LOG4SHELL])


async def test_the_daily_file_is_read_away_from_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Reading hundreds of thousands of rows takes seconds, which every other request would wait.
    readers: list[threading.Thread] = []

    def read(_content: bytes) -> list[sources.EpssScore]:
        readers.append(threading.current_thread())
        return []

    monkeypatch.setattr(sources, "parse_epss_file", read)
    net = Net()
    epss = sources_on(net)[2]
    epss.fetcher.transport = httpx2.MockTransport(lambda _r: httpx2.Response(200, content=b"x"))
    await epss.bulk()
    assert readers[0] is not threading.current_thread()


def test_the_daily_file_survives_rows_that_are_wrong_and_a_missing_first_line() -> None:
    content = bulk_file(
        "CVE-2021-44228,0.5,0.5", "garbage", "CVE-2021-45046,high,0.5", header="#model_version:v1"
    )
    (row,) = parse_epss_file(content)
    assert (row.cve_id, row.day) == (LOG4SHELL, None)
    plain = gzip.compress(b"cve,epss,percentile\nCVE-2021-44228,0.5,0.5\n")
    assert [one.cve_id for one in parse_epss_file(plain)] == [LOG4SHELL]


@pytest.mark.parametrize("content", [b"not gzip", gzip.compress(b"\xff\xfe\xfd")])
def test_a_file_that_cannot_be_read_is_a_source_error(content: bytes) -> None:
    with pytest.raises(SourceError, match="EPSS sent a file that cannot be read"):
        parse_epss_file(content)


# --- OSV -------------------------------------------------------------------------------------


async def test_osv_follows_the_aliases_of_a_package_issue_to_its_cves() -> None:
    net = Net()
    osv = sources_on(net)[3]
    found = await osv.cves("org.apache.logging.log4j:log4j-core", "Maven", "2.14.1")
    assert found == ["CVE-2026-34480", "CVE-2026-34477", LOG4SHELL_2]


async def test_osv_pages_are_followed_up_to_a_limit() -> None:
    seen: list[dict[str, Any]] = []

    def pages(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "vulns": [{"id": "CVE-2021-44228", "aliases": ["CVE-2021-44228"]}, {"id": 5}],
                "next_page_token": f"t{len(seen)}",
            },
        )

    net = Net()
    osv = sources_on(net)[3]
    osv.fetcher.transport = httpx2.MockTransport(pages)
    assert await osv.cves("x", "PyPI", "1.0") == [LOG4SHELL]
    assert len(seen) == sources.OSV_PAGES
    assert "page_token" not in seen[0]
    assert seen[1]["page_token"] == "t1"


# --- CIRCL -----------------------------------------------------------------------------------


async def test_circl_gives_the_cve_record_when_nvd_cannot() -> None:
    net = Net()
    circl = sources_on(net)[4]
    facts = await circl.cve(LOG4SHELL)
    assert facts is not None
    assert facts.source == "circl"
    assert facts.cvss_score is not None
    assert facts.description
    assert facts.published == datetime(2021, 12, 10, tzinfo=UTC)
    assert facts.cpes == ()


async def test_circl_without_the_cve_says_so_without_failing() -> None:
    net = Net()
    circl = sources_on(net)[4]
    assert await circl.cve("CVE-2000-0001") is None
    assert not circl.fetcher.breaker.is_open


def test_circl_for_another_cve_than_asked_is_not_believed() -> None:
    assert circl_facts(recorded("circl.json"), LOG4SHELL_2) is None


def test_circl_without_a_rating_or_english_text_is_still_the_cve() -> None:
    body = {
        "cveMetadata": {"cveId": LOG4SHELL},
        "containers": {
            "cna": {"descriptions": [{"lang": "fr", "value": "bonjour"}, {"value": "bare"}]}
        },
    }
    facts = circl_facts(body, LOG4SHELL)
    assert facts is not None
    assert facts.description == "bare"
    assert facts.cvss_score is None
    assert facts.published is None
    body = {"cveMetadata": {"cveId": LOG4SHELL}, "containers": {"cna": {"descriptions": 3}}}
    facts = circl_facts(body, LOG4SHELL)
    assert facts is not None
    assert facts.description == ""


def test_circl_takes_the_rating_from_an_adp_container_and_the_newest_version() -> None:
    body = {
        "cveMetadata": {"cveId": LOG4SHELL},
        "containers": {
            "cna": {
                "metrics": [{"cvssV3_0": {"baseScore": 5.0, "vectorString": "a", "version": "3.0"}}]
            },
            "adp": [
                "x",
                {
                    "metrics": [
                        {
                            "cvssV3_1": {
                                "baseScore": 9.0,
                                "vectorString": "CVSS:3.1/x",
                                "version": "3.1",
                                "baseSeverity": "CRITICAL",
                            }
                        }
                    ]
                },
            ],
        },
    }
    facts = circl_facts(body, LOG4SHELL)
    assert facts is not None
    assert (facts.cvss_score, facts.cvss_version, facts.severity) == (Decimal(9), "3.1", "critical")
    body["containers"] = {
        "cna": {"metrics": [{"cvssV3_0": {"baseScore": 5.0, "vectorString": "a"}}]}
    }
    facts = circl_facts(body, LOG4SHELL)
    assert facts is not None
    assert facts.severity is None


async def test_a_source_that_is_down_is_a_source_error() -> None:
    net = Net()
    net.down = {"vulnerability.circl.lu"}
    circl = sources_on(net)[4]
    with pytest.raises(SourceError):
        await circl.cve(LOG4SHELL)
