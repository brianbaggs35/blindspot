"""Blindspot's own image: which container this is, what Docker says it runs, and which images may
run because of it or because an administrator named them."""

import json
import socket
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.conftest import app_of
from tests.docker_helpers import OTHER, REF, FakeDocker
from tests.tools_helpers import CUSTOM, manifest

from app.db.models import CustomTool, ToolSetting
from app.tools import approved
from app.tools.docker import own, policy
from app.tools.docker.lock import is_image_id
from app.tools.docker.runner import NO_LOCAL_IMAGE, DockerRunner
from app.tools.runner.model import RunnerError, RunRequest
from app.tools.settings import DockerState, SystemProbe
from app.tools.settings_routes import get_probe

OWN = "sha256:" + "d" * 64
CONTAINER = "f" * 64
MOUNT_LINE = (
    "736 620 259:1 /var/lib/docker/containers/{}/hostname /etc/hostname rw - ext4 /dev/sda rw\n"
)


@pytest.fixture(autouse=True)
def fresh() -> Iterator[None]:
    own.forget()
    yield
    own.forget()


def files(root: Path, mounts: str | None, *, marker: bool = False) -> Path:
    if mounts is not None:
        (root / "proc/self").mkdir(parents=True)
        (root / "proc/self/mountinfo").write_text(mounts)
    if marker:
        (root / ".dockerenv").touch()
    return root


def test_the_container_is_read_from_the_files_docker_mounts_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "blindspot")
    assert own.container_id(files(tmp_path, MOUNT_LINE.format(CONTAINER))) == CONTAINER


def test_a_computer_that_runs_containers_does_not_take_one_for_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The host of a container has its folders mounted too, but not as its own /etc/hostname.
    other = (
        "812 30 0:52 / /var/lib/docker/containers/" + CONTAINER + "/mounts/shm rw - tmpfs x rw\n"
    )
    monkeypatch.setattr(socket, "gethostname", lambda: "0123456789ab")
    assert own.container_id(files(tmp_path, other)) is None


@pytest.mark.parametrize(
    ("name", "marker", "found"),
    [
        ("0123456789ab", True, "0123456789ab"),
        ("0123456789ab", False, None),
        ("my-server", True, None),
    ],
)
def test_the_host_name_is_only_believed_inside_a_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, marker: bool, found: str | None
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: name)
    assert own.container_id(files(tmp_path, None, marker=marker)) == found


def answering(
    listener: socket.socket, status: str, body: str, asked: list[bytes]
) -> threading.Thread:
    def once() -> None:
        connection, _ = listener.accept()
        with connection:
            asked.append(connection.recv(4096))
            connection.sendall(
                f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n{body}".encode()
            )

    thread = threading.Thread(target=once, daemon=True)
    thread.start()
    return thread


@pytest.fixture
def inside(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(own, "container_id", lambda: CONTAINER)


@pytest.fixture(params=["unix", "tcp"])
def listening(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[socket.socket, str]]:
    if request.param == "unix":
        path = tmp_path_factory.mktemp("d") / "s"
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(path))
        host = f"unix://{path}"
    else:
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        host = f"tcp://127.0.0.1:{listener.getsockname()[1]}"
    listener.listen(1)
    yield listener, host
    listener.close()


@pytest.mark.usefixtures("inside")
def test_docker_is_asked_once_which_image_this_container_runs(
    listening: tuple[socket.socket, str],
) -> None:
    listener, host = listening
    asked: list[bytes] = []
    body = json.dumps({"Image": OWN, "Config": {"Env": ["SECRET=1"]}})
    thread = answering(listener, "200 OK", body, asked)
    assert own.find(host) == own.OwnImage(OWN)
    thread.join(2)
    assert asked[0].startswith(f"GET /v1.45/containers/{CONTAINER}/json ".encode())
    listener.close()
    assert own.find(host) == own.OwnImage(OWN)  # remembered


@pytest.mark.usefixtures("inside")
@pytest.mark.parametrize(
    ("status", "body", "note"),
    [
        ("404 Not Found", '{"message": "No such container"}', own.NOT_KNOWN),
        ("403 Forbidden", "Forbidden", own.NOT_ALLOWED),
        ("200 OK", "not json", own.NO_IMAGE_NAMED),
        ("200 OK", "[]", own.NO_IMAGE_NAMED),
        ("200 OK", "{}", own.NO_IMAGE_NAMED),
        ("200 OK", '{"Image": "blindspot:latest"}', own.NO_IMAGE_NAMED),
    ],
)
def test_an_answer_that_names_no_image_says_why(
    listening: tuple[socket.socket, str], status: str, body: str, note: str
) -> None:
    listener, host = listening
    thread = answering(listener, status, body, [])
    assert own.find(host) == own.OwnImage(None, note)
    thread.join(2)


@pytest.mark.usefixtures("inside")
@pytest.mark.parametrize("host", ["unix:///no/such.sock", "tcp://127.0.0.1:1", "http://docker"])
def test_no_answer_is_said_and_asked_again(host: str) -> None:
    assert own.find(host) == own.OwnImage(None, own.UNREACHABLE)


def test_without_docker_or_outside_a_container_there_is_no_own_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert own.find("") == own.OwnImage(None, own.NOT_CONNECTED)
    monkeypatch.setattr(own, "container_id", lambda: None)
    assert own.find("unix:///x") == own.OwnImage(None, own.NOT_IN_A_CONTAINER)


def request(image: str) -> RunRequest:
    return RunRequest(("/usr/local/bin/ffuf", "-V"), image=image)


def runner(docker: FakeDocker, *approve: str) -> DockerRunner:
    async def approved_now() -> frozenset[str]:
        return frozenset(approve)

    return DockerRunner(docker.engine(), approved=approved_now)


async def test_the_own_image_runs_by_its_id_once_it_is_approved() -> None:
    docker = FakeDocker()
    docker.images[OWN] = []  # an image built here has no name in a registry
    result = await runner(docker, OWN).run(request(OWN))
    assert result.succeeded
    assert docker.created[0]["Image"] == OWN
    assert docker.created[0]["Entrypoint"] == ["/usr/local/bin/ffuf"]


@pytest.mark.parametrize("image", [OWN, REF.replace("a" * 64, "e" * 64)])
async def test_an_image_nobody_approved_is_refused(image: str) -> None:
    docker = FakeDocker()
    docker.images[image] = [image]
    refusing, wanted = runner(docker), request(image)
    with pytest.raises(RunnerError, match="not in the lock file"):
        await refusing.run(wanted)
    assert docker.created == []


async def test_an_image_an_administrator_named_is_pulled_and_run() -> None:
    image = f"registry.example.com/tools/nuclei@{OTHER}"
    docker = FakeDocker()
    result = await runner(docker, image).run(request(image))
    assert result.succeeded
    assert ("POST", "/images/create") in docker.calls


async def test_an_own_image_the_docker_does_not_have_is_never_pulled() -> None:
    docker = FakeDocker()
    without, wanted = runner(docker, OWN), request(OWN)
    with pytest.raises(RunnerError, match=NO_LOCAL_IMAGE):
        await without.run(wanted)
    assert ("POST", "/images/create") not in docker.calls


def test_an_image_id_is_only_allowed_through_the_allow_list() -> None:
    lock = FakeDocker().engine().lock
    assert is_image_id(OWN)
    assert not is_image_id(REF)
    assert not lock.allows(OWN)
    assert lock.allows(OWN, frozenset({OWN}))
    with pytest.raises(policy.Refused):
        policy.check_pull({"fromImage": OWN}, lock, frozenset())


@pytest.fixture
async def sessions(
    admin: TestClient, database_url: str
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def finds(monkeypatch: pytest.MonkeyPatch, image: own.OwnImage) -> None:
    def find(_host: str) -> own.OwnImage:
        return image

    monkeypatch.setattr(own, "find", find)


async def test_the_approved_images_are_the_settings_custom_tools_and_blindspots_own(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = f"ghcr.io/x/nuclei@{OTHER}"
    custom_image = f"ghcr.io/x/demo@{OWN}"
    echo = manifest(CUSTOM, id="x.demo", tier="custom", image=custom_image)
    finds(monkeypatch, own.OwnImage(None, "none here"))
    assert await approved.approved_images(sessions, "unix:///x") == frozenset()
    async with sessions.begin() as session:
        session.add(ToolSetting(tool_id="c.nuclei", image=chosen))
        session.add(ToolSetting(tool_id="c.nmap"))
        session.add(CustomTool(tool_id="x.demo", manifest=echo))
    finds(monkeypatch, own.OwnImage(OWN))
    assert await approved.approved_images(sessions, "unix:///x") == {chosen, custom_image, OWN}


class Machine:
    """A container of Blindspot's image with Docker connected: some of its programs, and the
    image when Docker lets Blindspot find it."""

    programs: ClassVar = {
        "ffuf": "/usr/local/bin/ffuf",
        "nmap": "/usr/bin/nmap",
        "semgrep": "/usr/bin/semgrep",
    }

    def __init__(self, image: str | None) -> None:
        self.image = image

    def locate(self, binary: str) -> str | None:
        return self.programs.get(binary)

    def docker(self) -> DockerState:
        return DockerState(True, "")

    def own_image(self) -> own.OwnImage:
        return own.OwnImage(self.image, "" if self.image else "No image of its own.")


def choose(admin: TestClient, tool_id: str, own_image: str | None = OWN, **values: Any) -> Any:
    """Set a tool to Docker on that machine, and what the settings page then says of it."""
    found = Machine(own_image)
    app_of(admin).dependency_overrides[get_probe] = lambda: found
    answer = admin.put(f"/api/tools/settings/{tool_id}", json={"mode": "docker", **values})
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_shipped_tool_with_no_image_runs_from_blindspots_own(admin: TestClient) -> None:
    nmap = choose(admin, "c.nmap")
    assert (nmap["image"], nmap["default_image"]) == (OWN, OWN)
    assert nmap["effective"]["status"] == "ready"
    assert nmap["effective"]["path"] == "/usr/bin/nmap"
    assert nmap["overrides"]["image"] is None


def test_an_image_an_administrator_names_comes_before_blindspots_own(admin: TestClient) -> None:
    chosen = f"ghcr.io/x/nmap@{OTHER}"
    nmap = choose(admin, "c.nmap", image=chosen)
    assert (nmap["image"], nmap["default_image"]) == (chosen, OWN)
    assert nmap["effective"]["path"] is None


# Not in the image (Nuclei), given the source code (Semgrep), given a word list (ffuf): none of
# these can run from a new container of Blindspot's image.
@pytest.mark.parametrize("tool_id", ["c.nuclei", "o.semgrep", "p.ffuf"])
def test_a_tool_that_cannot_work_from_it_is_not_given_the_own_image(
    admin: TestClient, tool_id: str
) -> None:
    found = choose(admin, tool_id)
    assert found["image"] is None
    assert found["effective"]["status"] == "image_missing"


def test_a_missing_own_image_is_said_in_words(admin: TestClient) -> None:
    nmap = choose(admin, "c.nmap", own_image=None)
    assert nmap["effective"]["status"] == "image_missing"
    assert nmap["effective"]["problem"] == "No image of its own."
    assert nmap["install"][0]["title"] == "Give this tool an image"


def test_the_system_probe_asks_about_its_own_image_at_the_docker_address() -> None:
    assert SystemProbe().own_image() == own.OwnImage(None, own.NOT_CONNECTED)
