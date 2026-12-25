"""The status page: each part says whether it works, and the versions that run."""

import asyncio
import shutil
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from tests.conftest import add_account, another_browser, app_of
from tests.pentest_helpers import make
from tests.test_ai_api import add_provider
from tests.test_dashboard import Everything, Machine, mission, sql, use

from app.config import get_settings
from app.setup.acme import Installed
from app.status import service
from app.status.schemas import Component, State
from app.status.service import (
    RememberedProbe,
    certificate_component,
    docker_component,
    duration_words,
    launcher_component,
    overall_of,
    size_words,
    storage_component,
    versions,
)
from app.tools.docker.own import OwnImage
from app.tools.settings import DockerState


def status(client: TestClient) -> dict[str, Any]:
    answer = client.get("/api/status")
    assert answer.status_code == 200, answer.text
    return answer.json()


def part(found: dict[str, Any], component: str) -> dict[str, Any]:
    return next(one for one in found["components"] if one["id"] == component)


def fact(found: dict[str, Any], component: str, label: str) -> str:
    return next(one["value"] for one in part(found, component)["facts"] if one["label"] == label)


def test_it_needs_a_sign_in(api: TestClient) -> None:
    assert api.get("/api/status").status_code == 401


def test_a_viewer_may_read_it(admin: TestClient) -> None:
    add_account(admin, "looker")
    viewer = another_browser(admin, "looker")
    assert viewer.get("/api/status").status_code == 200


def test_a_new_install(admin: TestClient) -> None:
    use(admin, Machine())
    found = status(admin)
    assert found["release"] == "1.2.3"
    assert part(found, "api")["state"] == "ok"
    assert part(found, "database")["summary"] == "Connected and up to date."
    assert part(found, "ai")["state"] == "off"
    assert part(found, "agents")["state"] == "down"
    assert part(found, "launcher")["state"] == "off"
    assert part(found, "docker")["state"] == "off"
    assert part(found, "tools")["state"] == "warning"
    assert part(found, "cve")["state"] == "off"
    assert part(found, "certificate")["state"] == "off"
    assert found["overall"] == "down"
    names = [one["name"] for one in found["versions"]]
    assert names[:4] == ["Blindspot", "Python", "PostgreSQL", "Tool image lock"]
    assert "Pydantic AI" in names


class Idle:
    """A supervisor with nothing to do, which the server can stop."""

    async def stop(self) -> None:
        return None


def test_agents_ready_and_their_work_counted(
    admin: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(admin, Everything())
    monkeypatch.setattr(app_of(admin).state, "missions", Idle())
    mission(database_url, make(admin)["id"], "running")
    found = status(admin)
    assert part(found, "agents")["state"] == "ok"
    assert fact(found, "agents", "Missions going") == "1"
    assert part(found, "tools")["state"] == "ok"
    assert fact(found, "tools", "Cannot run") == "0"


def test_ai_with_and_without_a_model(admin: TestClient) -> None:
    provider = add_provider(admin)
    assert part(status(admin), "ai")["state"] == "warning"
    added = admin.post(
        f"/api/providers/{provider['id']}/models",
        json={"model_id": "claude-x", "display_name": "Claude X"},
    )
    assert added.status_code == 201, added.text
    assert part(status(admin), "ai")["state"] == "ok"


def test_cve_feeds(admin: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLINDSPOT_CVE_REFRESH_HOURS", "24")
    get_settings.cache_clear()
    assert part(status(admin), "cve")["summary"] == "The lists have not been downloaded yet."
    sql(database_url, "INSERT INTO cve_feed (name, row_count) VALUES ('kev', 0)")
    assert fact(status(admin), "cve", "KEV") == "not downloaded yet"
    sql(database_url, "UPDATE cve_feed SET refreshed_at = now(), row_count = 1200")
    found = status(admin)
    assert part(found, "cve")["state"] == "ok"
    assert fact(found, "cve", "KEV").startswith("1,200 entries")
    sql(database_url, "UPDATE cve_feed SET error = 'no network'")
    assert part(status(admin), "cve")["summary"] == "The last download failed for KEV."


def test_a_migration_that_has_not_run(admin: TestClient, database_url: str) -> None:
    sql(database_url, "UPDATE alembic_version SET version_num = 'older'")
    assert part(status(admin), "database")["state"] == "warning"


class Unreachable:
    def locate(self, binary: str) -> str | None:
        return None

    def docker(self) -> DockerState:
        return DockerState(False, "Docker did not answer.")

    def own_image(self) -> OwnImage:
        return OwnImage(None, "No image of its own.")


class Counted(Everything):
    asked = 0
    looked = 0

    def own_image(self) -> OwnImage:
        self.looked += 1
        return super().own_image()

    def docker(self) -> DockerState:
        self.asked += 1
        return super().docker()


def test_docker_states() -> None:
    assert docker_component("", Unreachable()).state is State.OFF
    assert docker_component("unix:///x", Everything()).state is State.OK
    broken = docker_component("unix:///x", Unreachable())
    assert broken.state is State.DOWN
    assert broken.summary == "Docker did not answer."


def test_docker_is_asked_once() -> None:
    counted = Counted()
    remembered = RememberedProbe(counted)
    remembered.docker()
    remembered.docker()
    assert counted.asked == 1
    first = remembered.own_image()
    again = remembered.own_image()
    assert again == first
    assert counted.looked == 1
    assert remembered.locate("nmap") == "/usr/bin/nmap"


@pytest.fixture
def short_folder() -> Iterator[Path]:
    """A folder with a path short enough for a unix socket."""
    folder = Path(tempfile.mkdtemp(prefix="bs-"))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


async def test_the_launcher_answers_or_not(short_folder: Path) -> None:
    async def close(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()

    path = str(short_folder / "launcher.sock")
    assert (await launcher_component(path)).state is State.DOWN
    server = await asyncio.start_unix_server(close, path=path)
    async with server:
        assert (await launcher_component(path)).state is State.OK


async def test_no_launcher_is_off() -> None:
    assert (await launcher_component("")).state is State.OFF


def test_storage(short_folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert storage_component(short_folder / "missing").state is State.WARNING
    usage = shutil.disk_usage(short_folder)
    full = usage._replace(total=100, used=95, free=5)
    fake = Mock(return_value=full)
    monkeypatch.setattr(shutil, "disk_usage", fake)
    assert storage_component(short_folder).summary == "The disk is almost full."
    fake.return_value = usage._replace(total=0, free=0)
    assert storage_component(short_folder).state is State.OK


@pytest.mark.parametrize(("days", "state"), [(60, State.OK), (3, State.WARNING)])
def test_an_installed_certificate(days: int, state: State, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    found = Installed(
        "box.example", "acme", "a@b.example", now, now + timedelta(days=days, hours=1)
    )
    monkeypatch.setattr(service, "installed", Mock(return_value=found))
    component = certificate_component(get_settings())
    assert component.state is state
    assert component.facts[0].value == "box.example"


@pytest.mark.parametrize(
    ("seconds", "words"),
    [(59, "0 min"), (3660, "1 h 1 min"), (90_000, "1 d 1 h")],
)
def test_durations_in_words(seconds: int, words: str) -> None:
    assert duration_words(seconds) == words


@pytest.mark.parametrize(
    ("size", "words"),
    [(10, "10 bytes"), (2048, "2.0 KB"), (5 * 1024**3, "5.0 GB"), (3 * 1024**4, "3.0 TB")],
)
def test_sizes_in_words(size: float, words: str) -> None:
    assert size_words(size) == words


@pytest.mark.parametrize(
    ("states", "overall"),
    [
        ([State.OK, State.OFF], State.OK),
        ([State.OK, State.WARNING], State.WARNING),
        ([State.WARNING, State.DOWN], State.DOWN),
    ],
)
def test_overall(states: list[State], overall: State) -> None:
    parts = [Component(id="x", name="X", state=one, summary="") for one in states]
    assert overall_of(parts) is overall


def test_what_is_not_installed_or_readable_is_left_out(
    short_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = short_folder / "images.lock.json"
    lock.write_text("not json")
    monkeypatch.setattr(service, "PACKAGES", (("Nothing", "blindspot-no-such-package"),))
    settings = get_settings().model_copy(update={"docker_lock_file": lock})
    assert [one.name for one in versions(settings, "18.0")] == [
        "Blindspot",
        "Python",
        "PostgreSQL",
    ]
