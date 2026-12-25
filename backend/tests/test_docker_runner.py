"""The Docker runner: one call, one container, removed whatever happens."""

import asyncio

import pytest
from tests.docker_helpers import REF, FakeDocker, frames, ndjson

from app.tools.docker.pull import PullProgress
from app.tools.docker.runner import (
    Collector,
    DockerRunner,
    build_docker_runner,
    client_for,
    drain,
)
from app.tools.runner.model import BadRequestError, RunLimits, RunnerError, RunRequest


def request(**changes: object) -> RunRequest:
    fields: dict[str, object] = {
        "argv": ("subfinder", "-d", "example.com"),
        "image": REF,
        "limits": RunLimits(timeout_s=5),
    }
    return RunRequest(**(fields | changes))  # type: ignore[arg-type]


async def ready(docker: FakeDocker, *, pull_missing: bool = True) -> DockerRunner:
    docker.images[REF] = [REF]
    return DockerRunner(docker.engine(), pull_missing=pull_missing)


async def test_a_call_runs_in_a_container_that_is_removed_after() -> None:
    docker = FakeDocker()
    result = await (await ready(docker)).run(request())
    assert (result.exit_code, result.signal, result.timed_out, result.truncated) == (
        0,
        None,
        False,
        False,
    )
    assert (result.stdout, result.stderr, result.runner, result.executable) == (
        b"hello\n",
        b"warn\n",
        "docker",
        REF,
    )
    assert result.succeeded
    assert docker.removed == ["c0ffee"]
    spec = docker.created[0]
    assert (spec["Entrypoint"], spec["Cmd"]) == (["subfinder"], ["-d", "example.com"])
    assert spec["Env"] == ["HOME=/tmp"]
    assert spec["Healthcheck"] == {"Test": ["NONE"]}
    host = spec["HostConfig"]
    assert host["ReadonlyRootfs"] is True
    assert host["CapDrop"] == ["ALL"]
    assert host["NetworkMode"] == "bridge"
    assert "Binds" not in host
    assert {mount["Target"] for mount in host["Mounts"]} == {"/work", "/tmp"}  # noqa: S108
    assert host["NanoCpus"] == 1_000_000_000
    assert {one["Name"] for one in host["Ulimits"]} == {"nofile", "fsize", "cpu"}


async def test_a_failing_tool_reports_its_exit_code() -> None:
    docker = FakeDocker()
    docker.exit_code = 3
    result = await (await ready(docker)).run(request(env={"API_TOKEN": "abc"}, network="none"))
    assert (result.exit_code, result.succeeded) == (3, False)
    assert docker.created[0]["Env"] == ["HOME=/tmp", "API_TOKEN=abc"]
    assert docker.created[0]["HostConfig"]["NetworkMode"] == "none"


async def test_a_tool_that_runs_too_long_is_killed() -> None:
    docker = FakeDocker()
    docker.hang = True
    result = await (await ready(docker)).run(request(limits=RunLimits(timeout_s=0.1)))
    assert (result.timed_out, result.exit_code, result.signal) == (True, None, 9)
    assert docker.killed == ["c0ffee"]
    assert docker.removed == ["c0ffee"]


async def test_a_tool_that_writes_too_much_is_killed_and_its_output_cut() -> None:
    docker = FakeDocker()
    docker.hang = True
    docker.output = frames((1, b"x" * 100))
    result = await (await ready(docker)).run(request(limits=RunLimits(max_output_bytes=10)))
    assert (result.truncated, result.timed_out, result.signal) == (True, False, 9)
    assert result.stdout == b"x" * 10
    assert docker.killed == ["c0ffee"]


def test_the_collector_keeps_to_its_cap_across_both_streams() -> None:
    collector = Collector(6)
    collector.take(b"abcd", b"")
    assert not collector.full.is_set()
    collector.take(b"", b"efgh")
    assert (bytes(collector.stdout), bytes(collector.stderr)) == (b"abcd", b"ef")
    assert collector.truncated
    assert collector.full.is_set()
    exact = Collector(3)
    exact.take(b"abc", b"")
    assert (exact.full.is_set(), exact.truncated) == (True, False)


async def test_a_missing_image_is_pulled_first_with_progress() -> None:
    docker = FakeDocker()
    runner = DockerRunner(docker.engine())
    seen: list[PullProgress] = []

    async def report(progress: PullProgress) -> None:
        seen.append(progress)

    await runner.ensure_image(REF, report)
    assert seen
    assert REF in docker.images
    result = await runner.run(request())
    assert result.succeeded
    assert docker.calls.count(("POST", "/images/create")) == 1  # the second call found it


async def test_a_missing_image_is_not_pulled_when_pulling_is_off() -> None:
    docker = FakeDocker()
    runner = DockerRunner(docker.engine(), pull_missing=False)
    call = request()
    with pytest.raises(RunnerError, match="pulling is off"):
        await runner.run(call)
    assert docker.created == []


async def test_a_failed_pull_says_what_to_do() -> None:
    docker = FakeDocker()
    docker.pull_script = [ndjson({"error": "unauthorized: denied"})]
    runner = DockerRunner(docker.engine())
    call = request()
    with pytest.raises(RunnerError, match="credentials"):
        await runner.run(call)


async def test_a_call_that_cannot_run_in_docker_is_refused_before_anything_starts() -> None:
    docker = FakeDocker()
    runner = await ready(docker)
    without_image = request(image=None)
    with_input = request(stdin=b"x")
    with pytest.raises(RunnerError, match="no image"):
        await runner.run(without_image)
    with pytest.raises(RunnerError, match="not given input"):
        await runner.run(with_input)
    other = "ghcr.io/blindspot/else@sha256:" + "d" * 64
    docker.images[other] = [other]
    unlisted = request(image=other)
    with pytest.raises(RunnerError, match="lock file"):
        await runner.run(unlisted)
    assert docker.created == []


async def test_a_docker_failure_is_a_runner_error_and_the_container_is_still_removed() -> None:
    docker = FakeDocker()
    runner = await ready(docker)
    docker.fail["/start"] = (500, "cannot start")
    ordinary = request()
    with pytest.raises(RunnerError, match="cannot start"):
        await runner.run(ordinary)
    assert docker.removed == ["c0ffee"]


async def test_a_reader_of_output_that_will_not_end_is_cancelled() -> None:
    async def never() -> None:
        await asyncio.sleep(3600)

    task = asyncio.create_task(never())
    await drain(task, 0.05)
    await asyncio.sleep(0)
    assert task.cancelled()


def test_unsafe_requests_are_refused_up_front() -> None:
    with pytest.raises(BadRequestError, match="by digest"):
        RunRequest(argv=("x",), image="ghcr.io/blindspot/tools:latest")
    with pytest.raises(BadRequestError, match="cpus"):
        RunRequest(argv=("x",), cpus=0)
    with pytest.raises(BadRequestError, match="bridge or none"):
        RunRequest(argv=("x",), network="host")


async def test_the_runner_is_built_from_the_address_and_closed() -> None:
    assert build_docker_runner("", "x") is None
    runner = build_docker_runner(
        "tcp://socket-proxy:2375", "/no/lock/file.json", pull_missing=False
    )
    assert isinstance(runner, DockerRunner)
    await runner.aclose()
    assert str(client_for("unix:///var/run/docker.sock").base_url) == "http://docker"
    assert str(client_for("tcp://proxy:2375").base_url) == "http://proxy:2375"
    with pytest.raises(RunnerError, match="unix:// or tcp://"):
        client_for("http://x")
