"""The CVE routes and the cache behind them, with the five public services replaced by what they
really answered (tests/fixtures/cve) and a clock the test moves."""

import asyncio
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from tests.conftest import add_account, another_browser, app_of
from tests.cve_helpers import (
    LOG4SHELL,
    LOG4SHELL_2,
    LOG4SHELL_3,
    Clock,
    Net,
    bulk_file,
    enrichment,
)
from tests.pentest_helpers import make
from tests.test_findings_api import url, write

from app.cve import refresh
from app.cve.service import Enrichment
from app.db.events import connection_string


@pytest.fixture
def net() -> Net:
    return Net()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def cve(admin: TestClient, net: Net, clock: Clock) -> TestClient:
    """The signed-in administrator, on an app whose CVE services are the recorded ones."""
    app_of(admin).state.cve = enrichment(net, clock)
    return admin


def get(client: TestClient, cve_id: str) -> dict[str, Any]:
    answer = client.get(f"/api/cve/{cve_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def rows(database_url: str, query: str, *args: object) -> list[tuple[Any, ...]]:
    with psycopg.connect(connection_string(database_url)) as connection:
        return connection.execute(query, args).fetchall()  # pyright: ignore[reportArgumentType]


# --- one CVE ---------------------------------------------------------------------------------


def test_a_cve_comes_with_its_cvss_its_epss_and_says_the_kev_list_is_not_here_yet(
    cve: TestClient,
) -> None:
    found = get(cve, LOG4SHELL)
    assert found["known"] is True
    assert found["stale"] is False
    assert found["source"] == "nvd"
    assert found["cvss"]["score"] == 10.0
    assert found["cvss"]["severity"] == "critical"
    assert found["epss"]["score"] == pytest.approx(0.99999)
    assert found["kev"] is None
    assert found["cpes"]
    assert any("CISA KEV list has not been downloaded" in one for one in found["notes"])


def test_a_cve_is_asked_for_once_a_day_not_each_time(
    cve: TestClient, net: Net, clock: Clock
) -> None:
    get(cve, LOG4SHELL)
    get(cve, LOG4SHELL)
    clock.advance(hours=23)
    get(cve, LOG4SHELL)
    assert net.asked("services.nvd.nist.gov") == 1
    assert net.asked("api.first.org") == 1
    clock.advance(hours=2)
    found = get(cve, LOG4SHELL)
    assert net.asked("services.nvd.nist.gov") == 2
    assert net.asked("api.first.org") == 2
    assert found["stale"] is False


def test_with_the_network_off_the_kept_answer_is_shown_and_marked_stale(
    cve: TestClient, net: Net, clock: Clock
) -> None:
    get(cve, LOG4SHELL)
    net.offline = True
    clock.advance(days=3)
    found = get(cve, LOG4SHELL)
    assert found["known"] is True
    assert found["stale"] is True
    assert found["cvss"]["score"] == 10.0
    assert found["epss"] is not None
    assert "The description and CVSS score are from 3 days ago." in found["notes"]
    assert "The EPSS score is from 3 days ago." in found["notes"]


def test_one_day_old_data_says_day_not_days(cve: TestClient, net: Net, clock: Clock) -> None:
    get(cve, LOG4SHELL)
    net.offline = True
    clock.advance(hours=25)
    assert "The description and CVSS score are from 1 day ago." in get(cve, LOG4SHELL)["notes"]


def test_a_cve_never_seen_while_offline_is_unknown_with_the_reason(
    cve: TestClient, net: Net
) -> None:
    net.offline = True
    found = get(cve, LOG4SHELL)
    assert found["known"] is False
    assert found["cvss"] is None
    assert found["description"] == ""
    assert any("NVD did not answer" in one for one in found["notes"])
    assert any("No EPSS score yet" in one for one in found["notes"])


def test_circl_answers_when_nvd_is_down(cve: TestClient, net: Net) -> None:
    net.down = {"services.nvd.nist.gov"}
    found = get(cve, LOG4SHELL)
    assert found["known"] is True
    assert found["source"] == "circl"
    assert found["cvss"] is not None


def test_a_cve_no_source_describes_is_unknown_not_an_error(cve: TestClient) -> None:
    found = get(cve, "CVE-2000-0001")
    assert found["known"] is False
    assert "No source has described this CVE." in found["notes"]


def test_a_cve_id_that_is_not_one_is_refused(cve: TestClient) -> None:
    for bad in ("cve-2021-44228", "CVE-2021-1", "CVE-2021-44228x"):
        assert cve.get(f"/api/cve/{bad}").status_code == 422


def test_the_epss_service_being_down_costs_only_the_epss_score(cve: TestClient, net: Net) -> None:
    net.down = {"api.first.org"}
    found = get(cve, LOG4SHELL)
    assert found["known"] is True
    assert found["epss"] is None
    assert any("No EPSS score yet" in one for one in found["notes"])


def test_a_service_that_keeps_failing_is_paused_and_the_page_says_so(
    cve: TestClient, net: Net
) -> None:
    # With a key NVD may be asked 50 times in 30 seconds, so it is the failures that pause it.
    cve.put("/api/cve/settings", json={"nvd_api_key": "11111111-2222-3333-4444-555555555555"})
    net.down = {"services.nvd.nist.gov", "vulnerability.circl.lu"}
    for one in (LOG4SHELL, LOG4SHELL_2, LOG4SHELL_3):
        get(cve, one)
    status = cve.get("/api/cve/status").json()
    paused = {one["name"]: one["paused"] for one in status["sources"]}
    assert paused["NVD"] is True
    assert paused["CIRCL"] is True
    assert paused["OSV"] is False
    before = net.asked("services.nvd.nist.gov")
    found = get(cve, "CVE-2021-1000")
    assert net.asked("services.nvd.nist.gov") == before  # not asked while paused
    assert any("not being asked for a while" in one for one in found["notes"])


def test_only_a_few_unknown_cves_are_asked_for_at_one_time(cve: TestClient, net: Net) -> None:
    made = make(cve)
    ids = [f"CVE-2021-{n:05d}" for n in range(1, 8)]
    finding = write(cve, made)
    answer = cve.put(url(made, f"/{finding['id']}/cves"), json={"ids": ids})
    assert answer.status_code == 200, answer.text
    notes = [" ".join(one["notes"]) for one in answer.json()["cves"]]
    assert sum("only a few CVEs are asked for at a time" in one for one in notes) == 2
    assert net.asked("services.nvd.nist.gov") == 5


# --- the downloaded lists --------------------------------------------------------------------


def test_the_kev_and_epss_lists_are_downloaded_and_the_kev_status_shows(
    cve: TestClient, net: Net
) -> None:
    feeds = cve.post("/api/cve/refresh")
    assert feeds.status_code == 200, feeds.text
    by_name = {one["name"]: one for one in feeds.json()}
    assert by_name["kev"]["rows"] == 3
    assert by_name["epss"]["rows"] == 3
    assert not by_name["kev"]["stale"]
    assert by_name["kev"]["error"] == ""
    found = get(cve, LOG4SHELL)
    assert found["kev"]["vendor"] == "Apache"
    assert found["kev"]["ransomware"] is True
    assert found["kev"]["due"] == "2021-12-24"
    assert not any("KEV" in one for one in found["notes"])


def test_the_epss_file_only_keeps_the_cves_the_app_cares_about(
    cve: TestClient, net: Net, database_url: str
) -> None:
    get(cve, LOG4SHELL_3)  # cached, so followed
    net.epss_bulk = bulk_file(
        f"{LOG4SHELL_3},0.5,0.5", f"{LOG4SHELL_2},0.25,0.25", "CVE-2020-0001,0.1,0.1"
    )
    cve.post("/api/cve/refresh")
    kept = {one[0] for one in rows(database_url, "SELECT cve_id FROM cve_epss")}
    # Followed: the cached one and the KEV-listed one. Nobody follows CVE-2020-0001.
    assert kept == {LOG4SHELL_3, LOG4SHELL_2}


def test_a_day_with_no_change_costs_a_small_request_and_changes_nothing(
    cve: TestClient, net: Net, clock: Clock
) -> None:
    cve.post("/api/cve/refresh")
    clock.advance(days=1)
    again = cve.post("/api/cve/refresh").json()
    assert net.not_modified == 2
    by_name = {one["name"]: one for one in again}
    assert by_name["kev"]["rows"] == 3
    assert by_name["kev"]["refreshed_at"] == by_name["kev"]["checked_at"]
    clock.advance(days=1)
    net.kev_etag = "kev-2"
    net.kev_body = {"vulnerabilities": []}
    changed = {one["name"]: one for one in cve.post("/api/cve/refresh").json()}
    assert changed["kev"]["rows"] == 0
    assert get(cve, LOG4SHELL)["kev"] is None


def test_a_list_that_cannot_be_downloaded_keeps_its_old_data_and_says_why(
    cve: TestClient, net: Net, clock: Clock
) -> None:
    cve.post("/api/cve/refresh")
    clock.advance(days=2)
    net.offline = True
    feeds = {one["name"]: one for one in cve.post("/api/cve/refresh").json()}
    assert feeds["kev"]["rows"] == 3
    assert feeds["kev"]["stale"] is True
    assert "did not answer" in feeds["kev"]["error"]
    found = get(cve, LOG4SHELL)
    assert found["kev"] is not None  # still known, but its age is said
    assert found["stale"] is True
    assert any(one == "The CISA KEV list is from 2 days ago." for one in found["notes"])


def test_an_epss_file_that_is_wrong_is_an_error_on_that_feed_only(
    cve: TestClient, net: Net
) -> None:
    net.epss_bulk = b"not gzip"
    feeds = {one["name"]: one for one in cve.post("/api/cve/refresh").json()}
    assert feeds["kev"]["error"] == ""
    assert "cannot be read" in feeds["epss"]["error"]
    assert feeds["epss"]["stale"] is True


def test_a_big_epss_file_is_written_in_batches(
    cve: TestClient, net: Net, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.cve.service.BULK_ROWS", 1)
    net.epss_bulk = bulk_file(
        f"{LOG4SHELL},0.5,0.5", f"{LOG4SHELL_2},0.25,0.25", "CVE-2024-10441,0.125,0.125"
    )
    cve.post("/api/cve/refresh")
    kept = dict(rows(database_url, "SELECT cve_id, epss FROM cve_epss"))
    assert {key: float(value) for key, value in kept.items()} == {
        LOG4SHELL: 0.5,
        LOG4SHELL_2: 0.25,
        "CVE-2024-10441": 0.125,
    }


def test_the_status_says_how_fresh_each_list_is_and_that_nothing_is_downloaded_yet(
    cve: TestClient, clock: Clock
) -> None:
    status = cve.get("/api/cve/status").json()
    assert [one["name"] for one in status["feeds"]] == ["kev", "epss"]
    assert all(one["stale"] and one["refreshed_at"] is None for one in status["feeds"])
    assert status["nvd_key"] is False
    assert [one["name"] for one in status["sources"]] == [
        "NVD",
        "CIRCL",
        "OSV",
        "CISA KEV",
        "EPSS",
    ]
    cve.post("/api/cve/refresh")
    fresh = cve.get("/api/cve/status").json()
    assert not any(one["stale"] for one in fresh["feeds"])
    clock.advance(hours=37)
    assert all(one["stale"] for one in cve.get("/api/cve/status").json()["feeds"])


# --- a product and a version -----------------------------------------------------------------


def test_the_cves_of_a_product_come_the_most_worrying_first(cve: TestClient, net: Net) -> None:
    cve.post("/api/cve/refresh")
    answer = cve.post(
        "/api/cve/match",
        json={"vendor": "apache", "product": "log4j", "version": "2.14.1", "ecosystem": "Maven"},
    )
    assert answer.status_code == 200, answer.text
    found = answer.json()["cves"]
    ids = [one["id"] for one in found]
    assert ids[:2] == [LOG4SHELL, LOG4SHELL_2]
    assert LOG4SHELL_3 in ids
    assert "CVE-2026-34480" in ids  # from OSV, followed from its GHSA alias
    unknown = next(one for one in found if one["id"] == "CVE-2026-34480")
    assert unknown["known"] is False
    assert found[0]["kev"] is not None
    assert net.asked("api.osv.dev") == 1


def test_a_product_without_a_vendor_or_an_ecosystem_asks_nvd_only(
    cve: TestClient, net: Net
) -> None:
    answer = cve.post("/api/cve/match", json={"product": "log4j", "version": "2.14.1"})
    assert answer.status_code == 200, answer.text
    assert net.asked("api.osv.dev") == 0
    assert len(answer.json()["cves"]) == 3


def test_a_product_lookup_with_one_source_down_uses_the_other(cve: TestClient, net: Net) -> None:
    net.down = {"services.nvd.nist.gov"}
    answer = cve.post(
        "/api/cve/match", json={"product": "log4j", "version": "2.14.1", "ecosystem": "Maven"}
    )
    assert answer.status_code == 200, answer.text
    assert {one["id"] for one in answer.json()["cves"]} == {
        "CVE-2026-34480",
        "CVE-2026-34477",
        LOG4SHELL_2,
    }


def test_a_product_lookup_with_every_source_down_is_a_clear_503(cve: TestClient, net: Net) -> None:
    net.offline = True
    for body in (
        {"product": "log4j", "version": "2.14.1"},
        {"product": "log4j", "version": "2.14.1", "ecosystem": "Maven"},
    ):
        answer = cve.post("/api/cve/match", json=body)
        assert answer.status_code == 503
        assert answer.json()["code"] == "cve_sources_unreachable"
        assert "Nothing is cached for this yet" in answer.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {"product": "log4j;rm", "version": "1"},
        {"product": "log4j", "version": "1 2"},
        {"product": "", "version": "1"},
        {"product": "log4j", "version": "1", "vendor": "a b"},
        {"product": "log4j", "version": "1", "ecosystem": "a b"},
        {"product": "log4j", "version": "1", "extra": 1},
        {"version": "1"},
    ],
)
def test_a_product_and_version_that_could_be_an_attack_are_refused(
    cve: TestClient, body: dict[str, Any]
) -> None:
    assert cve.post("/api/cve/match", json=body).status_code == 422


# --- the NVD key -----------------------------------------------------------------------------


def test_the_nvd_key_is_sealed_used_and_only_its_last_four_shown(
    cve: TestClient, net: Net, database_url: str
) -> None:
    key = "11111111-2222-3333-4444-555555555555"
    answer = cve.put("/api/cve/settings", json={"nvd_api_key": key})
    assert answer.status_code == 200, answer.text
    assert answer.json()["nvd_key"] is True
    assert answer.json()["nvd_key_last4"] == "5555"
    assert key not in answer.text
    (stored,) = rows(database_url, "SELECT nvd_api_key FROM cve_setting")[0]
    assert key not in stored
    get(cve, LOG4SHELL)
    assert net.keys == [key]
    removed = cve.put("/api/cve/settings", json={"nvd_api_key": None})
    assert removed.json()["nvd_key"] is False
    assert removed.json()["nvd_key_last4"] is None
    get(cve, LOG4SHELL_2)
    assert net.keys == [key, None]
    assert [
        one[0]
        for one in rows(
            database_url, "SELECT detail FROM audit_event WHERE action = 'cve.settings' ORDER BY id"
        )
    ] == [
        {"nvd_key": "set"},
        {"nvd_key": "removed"},
    ]
    assert key not in str(rows(database_url, "SELECT detail FROM audit_event"))


@pytest.mark.parametrize("key", ["short", "has spaces in it!", "x" * 101, 5, ""])
def test_a_key_that_cannot_be_one_is_refused(cve: TestClient, key: object) -> None:
    assert cve.put("/api/cve/settings", json={"nvd_api_key": key}).status_code == 422


# --- who may do what -------------------------------------------------------------------------


def test_a_viewer_can_look_but_not_change_anything(cve: TestClient) -> None:
    add_account(cve, "reader")
    reader = another_browser(cve, "reader")
    assert reader.get(f"/api/cve/{LOG4SHELL}").status_code == 200
    assert reader.get("/api/cve/status").status_code == 200
    assert (
        reader.post("/api/cve/match", json={"product": "log4j", "version": "2"}).status_code == 200
    )
    assert reader.post("/api/cve/refresh").status_code == 403
    assert reader.put("/api/cve/settings", json={"nvd_api_key": None}).status_code == 403


def test_nobody_signed_out_can_ask(api: TestClient) -> None:
    assert api.get(f"/api/cve/{LOG4SHELL}").status_code == 401
    assert api.get("/api/cve/status").status_code == 401


def test_a_refresh_is_recorded_in_the_audit_trail(cve: TestClient, database_url: str) -> None:
    cve.post("/api/cve/refresh")
    (detail,) = rows(database_url, "SELECT detail FROM audit_event WHERE action = 'cve.refresh'")[0]
    assert detail == {"kev": "ok", "epss": "ok"}


# --- a finding's CVEs ------------------------------------------------------------------------


def test_a_finding_keeps_its_cves_and_shows_each_one_with_what_is_known(
    cve: TestClient, database_url: str
) -> None:
    cve.post("/api/cve/refresh")
    made = make(cve)
    finding = write(cve, made)
    path = url(made, f"/{finding['id']}/cves")
    assert cve.get(path).json() == {"cves": []}
    put = cve.put(path, json={"ids": [LOG4SHELL, LOG4SHELL_2, LOG4SHELL]})
    assert put.status_code == 200, put.text
    assert [one["id"] for one in put.json()["cves"]] == [LOG4SHELL, LOG4SHELL_2]
    shown = cve.get(path).json()["cves"]
    assert [one["id"] for one in shown] == [LOG4SHELL, LOG4SHELL_2]
    assert shown[0]["kev"] is not None
    events = rows(
        database_url,
        "SELECT data FROM finding_event WHERE kind = 'cves' AND finding_id = %s",
        finding["id"],
    )
    assert events == [({"added": [LOG4SHELL, LOG4SHELL_2], "removed": []},)]
    assert rows(database_url, "SELECT detail FROM audit_event WHERE action = 'finding.cves'") == [
        ({"count": 2},)
    ]


def test_changing_a_findings_cves_says_what_was_added_and_removed_and_no_change_says_nothing(
    cve: TestClient, database_url: str
) -> None:
    made = make(cve)
    finding = write(cve, made)
    path = url(made, f"/{finding['id']}/cves")
    cve.put(path, json={"ids": [LOG4SHELL, LOG4SHELL_2]})
    cve.put(path, json={"ids": [LOG4SHELL_2, LOG4SHELL]})  # the same, reordered
    cve.put(path, json={"ids": [LOG4SHELL_2, LOG4SHELL_3]})
    events = rows(
        database_url,
        "SELECT data FROM finding_event WHERE kind = 'cves' ORDER BY created_at",
    )
    assert [one[0] for one in events] == [
        {"added": [LOG4SHELL, LOG4SHELL_2], "removed": []},
        {"added": [LOG4SHELL_3], "removed": [LOG4SHELL]},
    ]
    assert cve.put(path, json={"ids": []}).json() == {"cves": []}
    assert cve.get(path).json() == {"cves": []}


def test_the_cves_of_a_finding_cannot_be_changed_by_a_viewer_or_in_the_wrong_place(
    cve: TestClient,
) -> None:
    made = make(cve)
    other = make(cve, name="Other")
    finding = write(cve, made)
    path = url(made, f"/{finding['id']}/cves")
    add_account(cve, "reader")
    reader = another_browser(cve, "reader")
    assert reader.get(path).status_code == 200
    assert reader.put(path, json={"ids": [LOG4SHELL]}).status_code == 403
    ghost = "00000000-0000-0000-0000-000000000000"
    assert cve.get(url(other, f"/{finding['id']}/cves")).status_code == 404
    assert cve.put(url(other, f"/{finding['id']}/cves"), json={"ids": []}).status_code == 404
    assert cve.get(url(made, f"/{ghost}/cves")).status_code == 404
    assert cve.get(f"/api/pentests/{ghost}/findings/{finding['id']}/cves").status_code == 404


def test_the_cves_of_a_finding_in_the_trash_or_an_archived_pentest_are_read_only(
    cve: TestClient,
) -> None:
    made = make(cve)
    finding = write(cve, made)
    path = url(made, f"/{finding['id']}/cves")
    assert cve.put(path, json={"ids": [LOG4SHELL]}).status_code == 200
    assert cve.delete(url(made, f"/{finding['id']}")).status_code in (200, 204)
    trashed = cve.put(path, json={"ids": []})
    assert (trashed.status_code, trashed.json()["code"]) == (409, "in_trash")
    assert cve.get(path).status_code == 200
    restored = cve.post(url(made, f"/{finding['id']}/restore"))
    assert restored.status_code == 200, restored.text
    assert cve.post(f"/api/pentests/{made['id']}/archive").status_code == 200
    archived = cve.put(path, json={"ids": []})
    assert (archived.status_code, archived.json()["code"]) == (409, "archived")


@pytest.mark.parametrize(
    "ids",
    [["nope"], ["CVE-2021-1"], [5], "CVE-2021-44228", [f"CVE-2021-{n:05d}" for n in range(51)]],
)
def test_a_findings_cves_must_be_cve_ids_and_not_too_many(cve: TestClient, ids: object) -> None:
    made = make(cve)
    finding = write(cve, made)
    answer = cve.put(url(made, f"/{finding['id']}/cves"), json={"ids": ids})
    assert answer.status_code == 422


# --- the daily download loop -----------------------------------------------------------------


class FakeSession:
    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class FakeDatabase:
    class sessions:  # noqa: N801 - the shape of the real database object
        @staticmethod
        def begin() -> FakeSession:
            return FakeSession()


class FakeEnrichment:
    def __init__(self) -> None:
        self.runs = 0

    async def refresh(self, _session: object) -> list[object]:
        self.runs += 1
        if self.runs == 1:
            raise RuntimeError("the network blinked")
        return []


async def test_with_zero_hours_nothing_is_downloaded_in_the_background() -> None:
    fake = FakeEnrichment()
    await refresh.refresh_loop(fake, FakeDatabase(), 0)  # pyright: ignore[reportArgumentType]
    assert fake.runs == 0


async def test_the_loop_waits_downloads_survives_a_failure_and_goes_on_until_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 4:
            raise asyncio.CancelledError

    monkeypatch.setattr(refresh.asyncio, "sleep", sleep)
    fake = FakeEnrichment()
    database = FakeDatabase()
    with pytest.raises(asyncio.CancelledError):
        await refresh.refresh_loop(fake, database, 6, first_delay=7)  # pyright: ignore[reportArgumentType]
    assert waits == [7, 6 * 3600, 6 * 3600, 6 * 3600]
    assert fake.runs == 3  # the first one failed, and the loop did not stop


def test_the_real_enrichment_states_each_services_limits() -> None:
    real = Enrichment.build()
    assert (real.nvd.fetcher.bucket.limit, real.nvd.fetcher.bucket.window) == (5, 30)
    assert real.nvd.key is None
    assert real.nvd.fetcher.breaker.failures == 5
    assert real.kev.fetcher.name == "CISA KEV"


def test_the_app_starts_with_the_services_and_no_background_download_in_tests(
    admin: TestClient,
) -> None:
    assert isinstance(app_of(admin).state.cve, Enrichment)
