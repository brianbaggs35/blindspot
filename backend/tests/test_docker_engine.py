"""The Engine client: every call goes through the allow-list, and Docker's answers are read."""

from typing import Any, cast

import httpx2
import pytest
from tests.docker_helpers import DIGEST, LOCK, REF, FakeDocker, frames, ndjson

from app.tools.docker.engine import Demux, DockerEngine, DockerError, message_of
from app.tools.docker.policy import Refused

SPEC = {
    "Image": REF,
    "User": "65532:65532",
    "HostConfig": {
        "ReadonlyRootfs": True,
        "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges:true"],
        "NetworkMode": "none",
        "Memory": 1,
        "PidsLimit": 1,
        "NanoCpus": 1,
    },
}


async def test_docker_answers_to_a_ping_and_says_its_version() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    assert await engine.ping()
    assert (await engine.version())["Version"] == "27.0.0"
    assert docker.calls == [("GET", "/_ping"), ("GET", "/version")]
    await engine.aclose()


async def test_a_ping_that_gets_no_answer_is_false() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    engine = DockerEngine(httpx2.AsyncClient(transport=httpx2.MockTransport(down)), LOCK)
    assert not await engine.ping()
    with pytest.raises(DockerError) as raised:
        await engine.version()
    assert (raised.value.status, raised.value.message) == (0, "Docker could not be reached.")


async def test_images_are_looked_up_by_reference() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    assert not await engine.has_image(REF)
    assert await engine.repo_digests(REF) == []
    docker.images[REF] = [f"ghcr.io/blindspot/tools-recon@{DIGEST}", 4]  # type: ignore[list-item]
    assert await engine.has_image(REF)
    assert await engine.repo_digests(REF) == [f"ghcr.io/blindspot/tools-recon@{DIGEST}"]


async def test_another_error_while_looking_up_an_image_is_raised() -> None:
    docker = FakeDocker()
    docker.fail["/json"] = (500, "boom")
    engine = docker.engine()
    with pytest.raises(DockerError, match="boom"):
        await engine.has_image(REF)


def privileged() -> dict[str, Any]:
    host = cast("dict[str, Any]", SPEC["HostConfig"])
    return {**SPEC, "HostConfig": {**host, "Privileged": True}}


async def test_a_call_that_is_not_allowed_is_never_sent() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    with pytest.raises(Refused):
        await engine.send("POST", "/containers/abc/exec")
    spec = privileged()
    with pytest.raises(Refused):
        await engine.create(spec, "n")
    with pytest.raises(Refused):
        async for _ in engine.pull_events("ghcr.io/blindspot/else:latest"):
            pass
    assert docker.calls == []


async def test_a_container_is_made_started_waited_for_killed_and_removed() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    container = await engine.create(SPEC, "blindspot-1")
    assert container == "c0ffee"
    await engine.start(container)
    assert await engine.wait(container) == 0
    await engine.kill(container)
    await engine.remove(container)
    assert (docker.started, docker.killed, docker.removed) == (["c0ffee"], ["c0ffee"], ["c0ffee"])


async def test_a_container_that_is_gone_or_stopped_is_not_an_error_to_kill_or_remove() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    docker.fail["/kill"] = (409, "not running")
    await engine.kill("c1")
    docker.fail["/kill"] = (404, "gone")
    await engine.kill("c1")
    docker.fail["c1"] = (404, "gone")
    await engine.remove("c1")
    docker.fail["/kill"] = (500, "boom")
    with pytest.raises(DockerError):
        await engine.kill("c1")
    docker.fail["c1"] = (500, "boom")
    with pytest.raises(DockerError):
        await engine.remove("c1")


async def test_odd_answers_from_docker_are_errors() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    docker.create_body = {"Id": 5}
    with pytest.raises(DockerError, match="which container"):
        await engine.create(SPEC, "n")
    docker.wait_body = {"StatusCode": "zero"}
    with pytest.raises(DockerError, match="how the container ended"):
        await engine.wait("c1")
    docker.wait_body = {"StatusCode": True}
    with pytest.raises(DockerError):
        await engine.wait("c1")


async def test_an_archive_is_loaded() -> None:
    docker = FakeDocker()
    await docker.engine().load_image(b"tar bytes")
    assert docker.loaded == [b"tar bytes"]


def test_what_docker_says_is_read_from_its_message() -> None:
    assert message_of(b'{"message": "No such image"}') == "No such image"
    assert message_of(b'{"other": 1}') == "Docker gave no reason."
    assert message_of(b"[1]") == "Docker gave no reason."
    assert message_of(b"plain text") == "plain text"


async def test_the_pull_stream_is_read_and_its_errors_are_raised() -> None:
    docker = FakeDocker()
    engine = docker.engine()
    events = [one async for one in engine.pull_events(REF)]
    assert events[0]["status"] == "Pulling from x"
    docker.pull_script = [b'\n{"status": "x"}\n[1]\n{"error": "no space left"}\n']
    with pytest.raises(DockerError, match="no space left"):
        async for _ in engine.pull_events(REF):
            pass
    docker.pull_script = [b"not json\n"]
    with pytest.raises(DockerError, match="not readable"):
        async for _ in engine.pull_events(REF):
            pass
    docker.pull_status = 500
    with pytest.raises(DockerError) as raised:
        async for _ in engine.pull_events(REF):
            pass
    assert raised.value.status == 500


async def test_a_pull_over_a_broken_connection_is_an_error() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    engine = DockerEngine(httpx2.AsyncClient(transport=httpx2.MockTransport(down)), LOCK)
    with pytest.raises(DockerError, match="could not be reached"):
        async for _ in engine.pull_events(REF):
            pass
    with pytest.raises(DockerError, match="could not be reached"):
        await engine.follow_logs("c1", lambda _o, _e: None)


class Dropping(httpx2.AsyncByteStream):
    async def __aiter__(self):
        yield b'{"status": "Downloading"}\n'
        raise httpx2.ReadError("reset")


async def test_a_connection_that_drops_mid_stream_is_an_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, stream=Dropping())

    engine = DockerEngine(httpx2.AsyncClient(transport=httpx2.MockTransport(handler)), LOCK)
    with pytest.raises(DockerError, match="broke during the pull"):
        async for _ in engine.pull_events(REF):
            pass
    with pytest.raises(DockerError, match="broke while reading"):
        await engine.follow_logs("c1", lambda _o, _e: None)


async def test_the_output_is_split_into_standard_output_and_error() -> None:
    docker = FakeDocker()
    docker.output = frames((1, b"one"), (2, b"two"), (3, b"other"))
    seen: list[tuple[bytes, bytes]] = []

    async def take(out: bytes, err: bytes) -> None:
        seen.append((out, err))

    await docker.engine().follow_logs("c1", take)
    assert seen == [(b"one", b""), (b"", b"two"), (b"other", b"")]
    docker.fail["/logs"] = (404, "no such container")
    engine = docker.engine()
    with pytest.raises(DockerError, match="no such container"):
        await engine.follow_logs("c1", take)


def test_a_frame_that_arrives_in_pieces_is_put_together() -> None:
    whole = frames((1, b"hello"), (2, b"!"))
    demux = Demux()
    assert demux.feed(whole[:3]) == []
    assert demux.feed(whole[3:10]) == []
    assert demux.feed(whole[10:]) == [(b"hello", b""), (b"", b"!")]


async def test_pull_events_end_cleanly() -> None:
    docker = FakeDocker()
    docker.pull_script = [ndjson({"status": "done"})]
    assert [one async for one in docker.engine().pull_events(REF)] == [{"status": "done"}]
