"""Custom tools: pinning an image named as people write it, downloading it, and running the tool
where its definition says."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.conftest import add_account, another_browser, app_of
from tests.docker_helpers import DIGEST, OTHER, FakeDocker
from tests.test_tool_images import Downloads, Machine, finished, pinned_lock, wire
from tests.tools_helpers import CUSTOM, manifest

from app.config import get_settings
from app.db.models import ToolSetting
from app.tools.docker.downloads import ImageDownloads
from app.tools.docker.engine import DockerError
from app.tools.docker.named import ImageName, ImageNameError, NamedImage, find_image, parse_name
from app.tools.install_help import install_steps
from app.tools.manifest import Manifest
from app.tools.parsers import PARSERS
from app.tools.routes import get_engine
from app.tools.settings import RunMode, Where, resolve

ID = "sha256:" + "e" * 64
NUCLEI = "docker.io/projectdiscovery/nuclei"


def own(**changes: Any) -> dict[str, Any]:
    """A custom tool's manifest as it is stored, with the tier the server adds."""
    return manifest(CUSTOM, tier="custom", **changes)


# --- names ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("alpine", ImageName("docker.io", "library/alpine", "latest")),
        (" projectdiscovery/nuclei:v3 ", ImageName("docker.io", "projectdiscovery/nuclei", "v3")),
        ("docker.io/nginx", ImageName("docker.io", "library/nginx", "latest")),
        ("index.docker.io/a/b:1", ImageName("docker.io", "a/b", "1")),
        ("ghcr.io/owner/tool:1.2", ImageName("ghcr.io", "owner/tool", "1.2")),
        ("localhost:5000/tool", ImageName("localhost:5000", "tool", "latest")),
        (f"ghcr.io/o/t:9@{DIGEST}", ImageName("ghcr.io", "o/t", "9", DIGEST)),
    ],
)
def test_a_name_is_read_the_way_docker_reads_it(text: str, name: ImageName) -> None:
    assert parse_name(text) == name


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "a" * 301,
        "a b",
        "Owner/Tool",
        "tool:",
        "tool:bad tag",
        "tool@sha256:12",
        "localhost/tool",
        "ghcr.io/o/t?x=1",
        "owner//tool",
    ],
)
def test_what_is_not_an_image_name_is_refused(text: str) -> None:
    with pytest.raises(ImageNameError):
        parse_name(text)


# --- finding ----------------------------------------------------------------------------------


async def look_up(docker: FakeDocker, text: str) -> NamedImage:
    return await find_image(docker.engine(), parse_name(text))


async def test_a_tag_on_no_machine_is_asked_of_the_registry() -> None:
    docker = FakeDocker()
    docker.registry[f"{NUCLEI}:latest"] = DIGEST
    found = await look_up(docker, "projectdiscovery/nuclei")
    assert found == NamedImage(f"{NUCLEI}@{DIGEST}", False)
    assert ("POST", "/images/create") not in docker.calls  # nothing is downloaded


async def test_a_local_image_is_pinned_to_the_digest_its_repository_knows_it_by() -> None:
    docker = FakeDocker()
    docker.images[f"{NUCLEI}:latest"] = [
        "not a name",
        f"ghcr.io/other/nuclei@{OTHER}",
        f"projectdiscovery/nuclei@{DIGEST}",
    ]
    docker.info[f"{NUCLEI}:latest"] = {"Id": ID, "Size": 52_400_000}
    found = await look_up(docker, "projectdiscovery/nuclei:latest")
    assert found == NamedImage(f"{NUCLEI}@{DIGEST}", True, 52)


async def test_an_image_built_on_this_machine_is_named_by_its_id() -> None:
    docker = FakeDocker()
    docker.images["docker.io/library/mytool:dev"] = [None, "mytool@sha256:short"]
    docker.info["docker.io/library/mytool:dev"] = {"Id": ID}
    assert await look_up(docker, "mytool:dev") == NamedImage(ID, True)


async def test_an_image_docker_does_not_identify_is_refused() -> None:
    docker = FakeDocker()
    docker.images["docker.io/library/mytool:latest"] = []
    with pytest.raises(DockerError, match="which image"):
        await look_up(docker, "mytool")


async def test_a_digest_that_was_given_is_kept_and_only_presence_is_asked() -> None:
    docker = FakeDocker()
    reference = f"ghcr.io/o/t@{DIGEST}"
    assert await look_up(docker, reference) == NamedImage(reference, False)
    docker.images[reference] = [reference]
    docker.info[reference] = {"Size": 3_000_000}
    assert await look_up(docker, reference) == NamedImage(reference, True, 3)


@pytest.mark.parametrize("answer", ["not-a-digest", None])
async def test_a_registry_that_gives_no_digest_is_refused(answer: str | None) -> None:
    docker = FakeDocker()
    docker.registry["docker.io/library/tool:latest"] = answer
    with pytest.raises(DockerError, match="did not give a digest"):
        await look_up(docker, "tool")


# --- the routes -------------------------------------------------------------------------------


def with_docker(admin: TestClient, docker: FakeDocker | None) -> None:
    app_of(admin).dependency_overrides[get_engine] = lambda: docker.engine() if docker else None


def ask(admin: TestClient, name: str) -> Any:
    return admin.post("/api/tools/custom/image", json={"name": name})


def test_an_administrator_can_pin_an_image_by_its_name(admin: TestClient) -> None:
    docker = FakeDocker()
    docker.registry[f"{NUCLEI}:latest"] = DIGEST
    with_docker(admin, docker)
    assert ask(admin, "projectdiscovery/nuclei").json() == {
        "image": f"{NUCLEI}@{DIGEST}",
        "present": False,
        "size_mb": None,
    }


def test_what_cannot_be_pinned_says_why(admin: TestClient) -> None:
    docker = FakeDocker()
    with_docker(admin, docker)
    bad = ask(admin, "Not An Image")
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_image_name")
    missing = ask(admin, "owner/missing")
    assert (missing.status_code, missing.json()["code"]) == (502, "image_not_found")
    assert missing.json()["detail"] == "manifest unknown"
    docker.fail = {"/json": (403, "Forbidden.")}
    assert "DISTRIBUTION=1" in ask(admin, "owner/missing").json()["detail"]


def test_without_docker_only_a_digest_can_be_saved(admin: TestClient) -> None:
    with_docker(admin, None)
    refused = ask(admin, "owner/tool")
    assert (refused.status_code, refused.json()["code"]) == (409, "docker_not_connected")
    assert ask(admin, f"owner/tool@{DIGEST}").json() == {
        "image": f"docker.io/owner/tool@{DIGEST}",
        "present": False,
        "size_mb": None,
    }


def test_the_output_readers_are_listed(admin: TestClient) -> None:
    assert admin.get("/api/tools/custom/parsers").json() == sorted(PARSERS)


def test_only_an_administrator_can_look_up_an_image(admin: TestClient) -> None:
    add_account(admin, "vera", "viewer")
    viewer = another_browser(admin, "vera")
    assert viewer.post("/api/tools/custom/image", json={"name": "alpine"}).status_code == 403


@pytest.mark.parametrize(
    ("host", "expected"),
    [("", False), ("unix:///nowhere/docker.sock", True), ("ftp://nowhere", False)],
)
async def test_the_connection_follows_the_docker_address(
    host: str, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "docker_host", host)
    async for engine in get_engine():
        assert (engine is not None) is expected


# --- downloading ------------------------------------------------------------------------------


async def test_a_named_image_is_downloaded_only_when_it_was_approved() -> None:
    docker = FakeDocker()
    reference = f"docker.io/library/tool@{DIGEST}"
    downloads = ImageDownloads(docker.engine)
    downloads.start(reference)
    assert (await finished(downloads, reference)).problem != ""
    assert await downloads.present([reference]) == set()
    downloads.start(reference, approved=True)
    assert (await finished(downloads, reference)).problem == ""
    assert await downloads.present([reference]) == {reference}
    await downloads.aclose()


def custom(admin: TestClient, tool_id: str, image: str) -> None:
    body = manifest(CUSTOM, id=tool_id, image=image)
    assert admin.post("/api/tools/custom", json=body).status_code == 201


def test_a_custom_tools_image_can_be_downloaded_from_the_tools_page(admin: TestClient) -> None:
    downloads = Downloads()
    wire(admin, downloads)
    reference = f"docker.io/library/tool@{DIGEST}"
    custom(admin, "x.named", reference)
    custom(admin, "x.built", ID)  # an image id is on no registry
    listed = {one["tool_id"]: one for one in admin.get("/api/tools/settings/images").json()}
    assert set(listed) == {"o.zap", "x.named"}
    assert listed["x.named"]["size_mb"] is None
    assert admin.post("/api/tools/settings/x.named/image").status_code == 202
    assert downloads.approved == {reference: True}
    assert admin.post("/api/tools/settings/o.zap/image").status_code == 202
    assert downloads.approved[pinned_lock().images[0].reference] is False
    refused = admin.post("/api/tools/settings/x.built/image")
    assert (refused.status_code, refused.json()["code"]) == (409, "no_pinned_image")


# --- where a custom tool runs -----------------------------------------------------------------


class Everything(Machine):
    """A machine that has every program."""

    def locate(self, binary: str) -> str | None:
        return f"/usr/bin/{binary.rsplit('/', 1)[-1]}"


@pytest.mark.parametrize("default", [RunMode.AUTO, RunMode.PREFER_LOCAL, RunMode.PREFER_DOCKER])
@pytest.mark.parametrize(("image", "where"), [(None, Where.LOCAL), (ID, Where.DOCKER)])
def test_a_custom_tool_runs_where_its_definition_says(
    default: RunMode, image: str | None, where: Where
) -> None:
    tool = Manifest.model_validate(own(image=image))
    assert resolve(tool, None, default, Everything()).mode is where


def test_docker_only_and_a_tools_own_choice_overrule_the_definition() -> None:
    local = Manifest.model_validate(own())
    refused = resolve(local, None, RunMode.DOCKER_ONLY, Everything())
    assert (refused.mode, refused.offer) == (None, Where.LOCAL)
    docker = Manifest.model_validate(own(image=ID))
    chosen = ToolSetting(tool_id="x.headers", enabled=True, mode="local")
    assert resolve(docker, chosen, RunMode.AUTO, Everything()).mode is Where.LOCAL


def test_a_missing_custom_program_is_said_to_need_mounting() -> None:
    tool = Manifest.model_validate(own(binary="/opt/custom-tools/mine"))
    found = resolve(tool, None, RunMode.AUTO, Machine())
    (step,) = install_steps(tool, None, found)
    assert "/opt/custom-tools/mine" in step.detail
    assert any("/opt/custom-tools:ro" in command.text for command in step.commands)


@pytest.mark.parametrize(
    "image",
    [ID, f"localhost:5000/tool@{DIGEST}", f"docker.io/library/tool@{DIGEST}"],
)
def test_an_image_is_named_by_a_digest_or_by_its_id(image: str) -> None:
    assert Manifest.model_validate(own(image=image)).image == image


@pytest.mark.parametrize("image", ["tool:latest", "sha256:12", "host:port/tool@" + DIGEST])
def test_a_tag_is_never_saved(image: str) -> None:
    document = own(image=image)
    with pytest.raises(ValueError, match="image"):
        Manifest.model_validate(document)
