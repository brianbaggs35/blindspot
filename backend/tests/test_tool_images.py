"""The images that come from a tool's maker: pinned in the release, downloaded when an
administrator asks, and followed until they are there."""

import asyncio
from typing import Any

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient
from tests.conftest import add_account, another_browser, app_of
from tests.docker_helpers import REF, FakeDocker, ndjson
from tests.tools_helpers import NMAP, manifest

from app.config import get_settings
from app.db.events import connection_string
from app.db.models import ToolSetting
from app.tools.docker.downloads import FAILED, Download, ImageDownloads
from app.tools.docker.lock import ImagesLock, LockedImage, load_lock
from app.tools.docker.own import OwnImage
from app.tools.install_help import connect_steps
from app.tools.manifest import Category, Manifest
from app.tools.registry import bundled_tools
from app.tools.settings import DockerState, docker_image
from app.tools.settings_routes import get_downloads, get_lock, get_probe

IMAGE = "ghcr.io/x/nmap@sha256:" + "c" * 64


class Machine:
    def __init__(self, docker: bool = True) -> None:
        self.docker_up = docker

    def locate(self, binary: str) -> str | None:
        return None

    def docker(self) -> DockerState:
        return DockerState(self.docker_up, "" if self.docker_up else "Docker is not reachable.")

    def own_image(self) -> OwnImage:
        return OwnImage(None, "No image of its own.")


# --- the manifests and the lock that ships ----------------------------------------------------


def test_every_shipped_tool_has_a_category() -> None:
    other = [t.manifest.id for t in bundled_tools() if t.manifest.category is Category.OTHER]
    assert other == []


def test_every_image_a_shipped_tool_names_is_pinned_by_the_release_and_the_other_way() -> None:
    lock = load_lock(get_settings().docker_lock_file)
    named = {t.manifest.id: t.manifest.image for t in bundled_tools() if t.manifest.image}
    assert {image.id: image.reference for image in lock.images} == named
    assert all(image.third_party and image.size_mb for image in lock.images)


def test_a_program_named_for_an_image_is_used_only_with_that_image() -> None:
    one = Manifest.model_validate(manifest(NMAP, image=IMAGE, image_program="nmap.pl"))
    own_choice = ToolSetting(tool_id="c.nmap", image="ghcr.io/y/nmap@sha256:" + "d" * 64)
    assert docker_image(one, None, Machine()).program == "nmap.pl"
    assert docker_image(one, own_choice, Machine()).program is None


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"image_program": "nmap.pl"}, "needs the image"),
        ({"image": IMAGE, "image_program": "bash"}, "cannot be a tool"),
        (
            {"id": "x.mine", "tier": "custom", "image": IMAGE, "image_program": "python3"},
            "not an interpreter",
        ),
    ],
)
def test_a_program_named_for_an_image_is_checked_like_the_binary(
    changes: dict[str, Any], message: str
) -> None:
    document = manifest(NMAP, **changes)
    with pytest.raises(ValueError, match=message):
        Manifest.model_validate(document)


def test_the_connect_steps_give_lines_to_copy() -> None:
    texts = [command.text for step in connect_steps() for command in step.commands]
    assert "docker version" in texts
    assert any("BLINDSPOT_DOCKER_HOST: unix:///var/run/docker.sock" in one for one in texts)
    assert "docker compose up -d" in texts


# --- downloading ------------------------------------------------------------------------------


async def finished(downloads: ImageDownloads, reference: str) -> Download:
    for _ in range(1000):
        found = downloads.get(reference)
        assert found is not None
        if not found.running:
            return found
        await asyncio.sleep(0.001)
    raise AssertionError("the download did not finish")


async def test_a_download_is_followed_until_docker_has_the_image() -> None:
    docker = FakeDocker()
    downloads = ImageDownloads(docker.engine)
    assert await downloads.present([REF]) == set()
    first = downloads.start(REF)
    assert downloads.start(REF) is first  # one download of an image at a time
    done = await finished(downloads, REF)
    assert (done.problem, done.percent) == ("", 100)
    assert await downloads.present([REF]) == {REF}
    assert [call for call in docker.calls if call == ("POST", "/images/create")] == [
        ("POST", "/images/create")
    ]
    await downloads.aclose()


async def test_a_download_that_fails_says_why_and_can_be_tried_again() -> None:
    docker = FakeDocker()
    docker.pull_script = [
        ndjson({"error": "no space left on device"}),
        ndjson({"status": "Pull complete", "id": "l1"}),
    ]
    downloads = ImageDownloads(docker.engine)
    downloads.start(REF)
    assert "disk space" in (await finished(downloads, REF)).problem
    downloads.start(REF)
    assert (await finished(downloads, REF)).problem == ""


async def test_a_surprise_in_a_download_is_said_and_not_lost() -> None:
    def broken() -> Any:
        engine = FakeDocker().engine()

        def pull_events(reference: str) -> Any:
            raise RuntimeError("surprise")

        engine.pull_events = pull_events
        return engine

    downloads = ImageDownloads(broken)
    downloads.start(REF)
    assert (await finished(downloads, REF)).problem == FAILED


async def test_docker_that_cannot_say_has_nothing() -> None:
    docker = FakeDocker()
    docker.fail = {"/json": (500, "broken")}
    assert await ImageDownloads(docker.engine).present([REF]) == set()


async def test_closing_stops_what_is_still_downloading() -> None:
    docker = FakeDocker()
    waiting = asyncio.Event()

    async def never(request: httpx2.Request) -> httpx2.Response:
        waiting.set()
        await asyncio.Event().wait()
        raise AssertionError("not reached")

    docker.handle = never
    downloads = ImageDownloads(docker.engine)
    downloads.start(REF)
    await waiting.wait()
    await downloads.aclose()
    found = downloads.get(REF)
    assert found is not None
    assert not found.running


# --- the page's routes ------------------------------------------------------------------------


class Downloads:
    """What the routes use of `ImageDownloads`, without a Docker."""

    def __init__(self) -> None:
        self.have: set[str] = set()
        self.going: dict[str, Download] = {}
        self.approved: dict[str, bool] = {}

    def get(self, reference: str) -> Download | None:
        return self.going.get(reference)

    def start(self, reference: str, *, approved: bool = False) -> Download:
        self.approved[reference] = approved
        return self.going.setdefault(reference, Download(percent=3))

    async def present(self, references: list[str]) -> set[str]:
        return self.have & set(references)


def pinned_lock() -> ImagesLock:
    zap = next(t.manifest.image for t in bundled_tools() if t.manifest.id == "o.zap")
    assert zap is not None
    registry, rest = zap.split("/", 1)
    repository, digest = rest.split("@")
    return ImagesLock(
        version="test",
        registries=frozenset({registry}),
        images=(LockedImage("o.zap", registry, repository, digest, third_party=True, size_mb=9),),
    )


def wire(admin: TestClient, downloads: Downloads | None, *, docker: bool = True) -> None:
    overrides = app_of(admin).dependency_overrides
    overrides[get_probe] = lambda: Machine(docker)
    overrides[get_lock] = pinned_lock
    overrides[get_downloads] = lambda: downloads


def test_the_images_say_what_is_there_and_how_far_a_download_is(admin: TestClient) -> None:
    downloads = Downloads()
    wire(admin, downloads)
    (zap,) = admin.get("/api/tools/settings/images").json()
    assert zap == {
        "tool_id": "o.zap",
        "size_mb": 9,
        "present": False,
        "running": False,
        "percent": 0,
        "problem": "",
    }
    started = admin.post("/api/tools/settings/o.zap/image")
    assert started.status_code == 202
    assert (started.json()["running"], started.json()["percent"]) == (True, 3)
    reference = pinned_lock().images[0].reference
    downloads.going[reference] = Download(running=False, problem="No room.")
    assert admin.get("/api/tools/settings/images").json()[0]["problem"] == "No room."
    downloads.have = {reference}
    there = admin.get("/api/tools/settings/images").json()[0]
    assert (there["present"], there["problem"]) == (True, "")


def test_without_docker_there_are_no_images_and_the_page_says_how_to_connect(
    admin: TestClient,
) -> None:
    wire(admin, None, docker=False)
    assert admin.get("/api/tools/settings/images").json() == []
    refused = admin.post("/api/tools/settings/o.zap/image")
    assert (refused.status_code, refused.json()["code"]) == (409, "docker_not_connected")
    docker = admin.get("/api/tools/settings").json()["docker"]
    assert [step["title"] for step in docker["steps"]] == [step.title for step in connect_steps()]
    wire(admin, Downloads())
    assert admin.get("/api/tools/settings").json()["docker"]["steps"] == []


def test_an_app_with_no_docker_address_has_nothing_to_download_with(admin: TestClient) -> None:
    app_of(admin).dependency_overrides[get_probe] = lambda: Machine(False)
    assert admin.get("/api/tools/settings/images").json() == []


def test_only_a_tool_with_a_pinned_image_can_be_downloaded_and_only_by_an_administrator(
    admin: TestClient, database_url: str
) -> None:
    wire(admin, Downloads())
    none = admin.post("/api/tools/settings/c.nmap/image")
    assert (none.status_code, none.json()["code"]) == (409, "no_pinned_image")
    assert admin.post("/api/tools/settings/x.nothing/image").status_code == 404
    add_account(admin, "vera", "viewer")
    viewer = another_browser(admin, "vera")
    wire(admin, Downloads())
    assert viewer.post("/api/tools/settings/o.zap/image").status_code == 403
    assert admin.post("/api/tools/settings/o.zap/image").status_code == 202
    with psycopg.connect(connection_string(database_url)) as connection:
        found = connection.execute(
            "SELECT detail FROM audit_event WHERE action = 'tool.image.download'"
        ).fetchall()
    assert [row[0]["image"] for row in found] == [pinned_lock().images[0].reference]


def test_a_lock_file_that_cannot_be_read_offers_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    broken = tmp_path / "images.lock.json"
    broken.write_text("not json", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "docker_lock_file", broken)
    assert get_lock().images == ()
    monkeypatch.setattr(get_settings(), "docker_lock_file", tmp_path / "missing.json")
    assert get_lock().images == ()
