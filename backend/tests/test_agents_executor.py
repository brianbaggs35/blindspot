"""The executor: built-in tools through a scoped fetcher, programs through the launcher or
Docker, the tool's limits, and what counts as a run that failed."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.agents_helpers import SHOP, URL, lookup

from app.agents.executor import (
    NO_FILES_IN_DOCKER,
    NO_RUNNER,
    NO_SOURCE_IN_DOCKER,
    ToolExecutor,
    run_request,
)
from app.config import get_settings
from app.db.models import ToolSetting
from app.pentests.scope import CompiledScope
from app.tools import analyzers
from app.tools.analyzers.fetch import Fetcher, FetchError
from app.tools.analyzers.scoped import ScopedFetcher
from app.tools.argv import Call, build_call
from app.tools.docker.own import OwnImage
from app.tools.manifest import Manifest
from app.tools.parsers.schema import ToolResult
from app.tools.parsers.summary import NOT_READ, summarize
from app.tools.registry import Tool, bundled_tools
from app.tools.runner.model import RunLimits, RunnerError, RunRequest, RunResult
from app.tools.settings import DockerState, limits_of

Sessions = async_sessionmaker[AsyncSession]

TOOLS = {tool.manifest.id: tool for tool in bundled_tools()}
SCOPE = CompiledScope.compile([URL])
PINNED = "example.org/tools/nmap@sha256:" + "a" * 64
NMAP_XML = b'<?xml version="1.0"?><nmaprun><host><status state="up"/>' + (
    b'<address addr="93.184.216.34" addrtype="ipv4"/></host></nmaprun>'
)


@pytest.fixture
async def sessions(admin: TestClient, database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@dataclass
class Probe:
    """A machine that has every program, and Docker when asked to."""

    found: bool = True
    reachable: bool = True
    own: str | None = None

    def locate(self, binary: str) -> str | None:
        return f"/opt/{binary.rsplit('/', 1)[-1]}" if self.found else None

    def docker(self) -> DockerState:
        return DockerState(self.reachable, "" if self.reachable else "Docker is not reachable.")

    def own_image(self) -> OwnImage:
        return OwnImage(self.own, "" if self.own else "No image of its own.")


def ran(
    stdout: bytes = NMAP_XML,
    stderr: bytes = b"",
    exit_code: int | None = 0,
    **changes: Any,
) -> RunResult:
    values: dict[str, Any] = {
        "argv": ("nmap",),
        "executable": "/opt/nmap",
        "exit_code": exit_code,
        "signal": None,
        "timed_out": False,
        "truncated": False,
        "duration_s": 1.5,
        "stdout": stdout,
        "stderr": stderr,
        "runner": "local",
    }
    return RunResult(**values | changes)


@dataclass
class FakeRunner:
    answer: RunResult | Exception = field(default_factory=ran)
    asked: list[RunRequest] = field(default_factory=list[RunRequest])
    name: str = "fake"

    async def run(self, request: RunRequest) -> RunResult:
        self.asked.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def web(handler: Callable[[httpx2.Request], httpx2.Response]) -> Callable[..., ScopedFetcher]:
    def make(scope: CompiledScope) -> ScopedFetcher:
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
        return ScopedFetcher(scope, client=client, resolver=lookup)

    return make


def nmap_call() -> Call:
    return build_call(TOOLS["c.nmap"].manifest, {"targets": [SHOP], "ports": "443"})


def headers_call(url: str = URL) -> Call:
    return build_call(TOOLS["b.headers"].manifest, {"url": url})


def executor(sessions: Sessions, **changes: Any) -> ToolExecutor:
    values: dict[str, Any] = {"local": FakeRunner(), "docker": None, "probe": Probe()}
    return ToolExecutor(sessions, **values | changes)


async def choose(sessions: Sessions, tool: str, **values: Any) -> None:
    async with sessions.begin() as session:
        session.add(ToolSetting(tool_id=tool, **values))


def custom(**changes: Any) -> Tool:
    manifest = Manifest.model_validate(
        {
            "id": "x.demo",
            "name": "Demo",
            "tier": "custom",
            "binary": "demo",
            "risk": "passive",
            "explain": "Demo.",
            "could_go_wrong": "Nothing.",
        }
        | changes
    )
    return Tool(manifest, "custom", "0" * 16)


# ---------------------------------------------------------------- built-in tools


async def test_a_built_in_tool_reads_the_target_and_keeps_what_it_saw(
    sessions: Sessions,
) -> None:
    fetchers = web(lambda _: httpx2.Response(200, headers={"server": "nginx"}, content=b"hi"))
    done = await executor(sessions, fetchers=fetchers).run(
        TOOLS["b.headers"], headers_call(), SCOPE
    )
    assert done.error is None
    assert done.result is not None
    assert done.result.tool == "b.headers"
    assert done.result.issues
    assert done.raw is not None
    assert URL in done.raw
    assert done.exit_code is None


async def test_a_built_in_tool_is_held_to_the_scope(sessions: Sessions) -> None:
    sent: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(str(request.url))
        return httpx2.Response(200)

    done = await executor(sessions, fetchers=web(answer)).run(
        TOOLS["b.headers"], headers_call("https://elsewhere.example.net/"), SCOPE
    )
    assert sent == []
    assert done.result is None
    assert done.error is not None
    assert done.raw is None


@pytest.mark.parametrize(
    ("raised", "said"),
    [(FetchError("Not sent: no."), "Not sent: no."), (TimeoutError(), "ran for longer than")],
)
async def test_a_built_in_tool_that_cannot_finish_says_why(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch, raised: Exception, said: str
) -> None:
    async def broken(_values: object, _fetcher: Fetcher) -> ToolResult:
        raise raised

    monkeypatch.setitem(analyzers.HANDLERS, "headers", broken)
    done = await executor(sessions).run(TOOLS["b.headers"], headers_call(), SCOPE)
    assert done.result is None
    assert done.error is not None
    assert said in done.error


async def test_a_built_in_tool_is_stopped_at_its_time_limit(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(_values: object, _fetcher: Fetcher) -> ToolResult:
        await asyncio.sleep(30)
        raise AssertionError("unreachable")  # pragma: no cover

    monkeypatch.setitem(analyzers.HANDLERS, "headers", slow)
    await choose(sessions, "b.headers", timeout_s=1)
    done = await executor(sessions).run(TOOLS["b.headers"], headers_call(), SCOPE)
    assert done.error == "It ran for longer than 1 seconds and was stopped."


async def test_a_built_in_tool_with_no_handler_is_an_error(sessions: Sessions) -> None:
    manifest = TOOLS["b.headers"].manifest.model_copy(update={"handler": "nothing"})
    done = await executor(sessions).run(Tool(manifest, "bundled", "0" * 16), headers_call(), SCOPE)
    assert done.error == "There is no built-in tool called nothing."


# ---------------------------------------------------------------- programs


async def test_a_program_runs_through_the_launcher_with_its_full_path_and_limits(
    sessions: Sessions,
) -> None:
    await choose(
        sessions, "c.nmap", memory_mb=512, timeout_s=90, max_output_mb=2, cpus=Decimal("2.5")
    )
    local = FakeRunner()
    done = await executor(sessions, local=local).run(TOOLS["c.nmap"], nmap_call(), SCOPE)
    assert done.error is None
    assert done.result is not None
    assert done.result.parser == "nmap_xml"
    assert (done.exit_code, done.duration_ms) == (0, 1500)
    assert done.raw == NMAP_XML.decode()
    [request] = local.asked
    assert request.argv[0] == "/opt/nmap"
    assert request.argv[1:] == nmap_call().argv[1:]
    assert request.image is None
    assert request.limits.timeout_s == 90
    assert request.limits.memory_bytes == 512 * 1024**2
    assert request.limits.max_output_bytes == 2 * 1024**2
    assert request.limits.cpu_s == 600
    assert request.cpus == 2.5


def test_a_run_gets_the_memory_and_variables_its_manifest_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trivy = TOOLS["o.trivy"].manifest
    limits = limits_of(trivy, None)
    monkeypatch.setattr(get_settings(), "tool_cache_dir", "/data/tool-cache")
    local = run_request(trivy, ("trivy",), limits, None)
    assert local.env == {"TRIVY_CACHE_DIR": "/data/tool-cache/trivy"}
    assert local.limits.memory_bytes == 8 * 1024**3
    assert local.limits.file_bytes == 4 * 1024**3  # its database is bigger than a tool's output
    elsewhere = run_request(trivy, ("trivy",), limits, PINNED)
    assert elsewhere.env == {}  # another image has folders of its own
    assert elsewhere.limits.file_bytes == RunLimits().file_bytes


def test_without_a_cache_folder_only_the_other_variables_are_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grype = TOOLS["o.grype"].manifest
    monkeypatch.setattr(get_settings(), "tool_cache_dir", "")
    request = run_request(grype, ("grype",), limits_of(grype, None), None)
    assert request.env == {"GRYPE_CHECK_FOR_APP_UPDATE": "false"}
    assert request.limits.file_bytes == RunLimits().file_bytes


def test_an_administrators_memory_limit_wins_over_the_manifests() -> None:
    trivy = TOOLS["o.trivy"].manifest
    chosen = ToolSetting(tool_id="o.trivy", memory_mb=1024)
    assert limits_of(trivy, chosen).memory_mb == 1024
    assert limits_of(trivy, ToolSetting(tool_id="o.trivy")).memory_mb == 8192


async def test_a_program_set_to_docker_runs_in_its_image_by_name(sessions: Sessions) -> None:
    await choose(sessions, "c.nmap", mode="docker", image=PINNED)
    docker = FakeRunner()
    done = await executor(sessions, docker=docker).run(TOOLS["c.nmap"], nmap_call(), SCOPE)
    assert done.error is None
    [request] = docker.asked
    assert request.argv == nmap_call().argv
    assert request.image == PINNED


async def test_a_shipped_program_in_docker_runs_from_blindspots_own_image(
    sessions: Sessions,
) -> None:
    await choose(sessions, "c.nmap", mode="docker")
    docker = FakeRunner()
    image = "sha256:" + "d" * 64
    done = await executor(sessions, docker=docker, probe=Probe(own=image)).run(
        TOOLS["c.nmap"], nmap_call(), SCOPE
    )
    assert done.error is None
    [request] = docker.asked
    # The program's path in this container is its path in a new one of the same image.
    assert request.argv == ("/opt/nmap", *nmap_call().argv[1:])
    assert request.image == image


async def test_a_word_list_tool_is_not_run_in_a_container(sessions: Sessions) -> None:
    await choose(sessions, "p.ffuf", mode="docker", image=PINNED)
    docker = FakeRunner()
    values: dict[str, object] = {"url": f"{URL}/FUZZ", "wordlist": "words.txt"}
    call = build_call(TOOLS["p.ffuf"].manifest, values)
    done = await executor(sessions, docker=docker).run(TOOLS["p.ffuf"], call, SCOPE)
    assert done.error == NO_FILES_IN_DOCKER
    assert docker.asked == []


async def test_a_tool_that_cannot_run_says_what_is_wrong(sessions: Sessions) -> None:
    local = FakeRunner()
    done = await executor(sessions, local=local, probe=Probe(found=False)).run(
        TOOLS["c.nmap"], nmap_call(), SCOPE
    )
    assert done.error == "The program nmap was not found."
    assert local.asked == []


async def test_a_switched_off_tool_does_not_run(sessions: Sessions) -> None:
    await choose(sessions, "c.nmap", enabled=False)
    done = await executor(sessions).run(TOOLS["c.nmap"], nmap_call(), SCOPE)
    assert done.error == "This tool is switched off."


async def test_a_tool_with_no_runner_for_its_place_says_so(sessions: Sessions) -> None:
    done = await executor(sessions, local=None).run(TOOLS["c.nmap"], nmap_call(), SCOPE)
    assert done.error == NO_RUNNER


async def test_a_source_tool_is_not_run_in_a_container(sessions: Sessions) -> None:
    await choose(sessions, "o.semgrep", mode="docker", image=PINNED)
    docker = FakeRunner()
    call = build_call(TOOLS["o.semgrep"].manifest, {}, "/data/source/one")
    done = await executor(sessions, docker=docker).run(TOOLS["o.semgrep"], call, SCOPE)
    assert done.error == NO_SOURCE_IN_DOCKER
    assert docker.asked == []


@pytest.mark.parametrize(
    ("result", "said"),
    [
        (ran(timed_out=True, exit_code=None, signal=9), "ran for longer than"),
        (ran(truncated=True, exit_code=None, signal=9), "printed more than it is allowed"),
        (ran(exit_code=None, signal=11), "stopped by signal 11"),
        (ran(exit_code=2, stderr=b"boom\nbad flag\n"), "exit code 2: bad flag"),
        (ran(exit_code=2, stdout=b""), "exit code 2."),
        (ran(stdout=b"not xml"), "output could not be read"),
    ],
)
async def test_a_run_that_did_not_succeed_is_a_failure_that_keeps_the_output(
    sessions: Sessions, result: RunResult, said: str
) -> None:
    done = await executor(sessions, local=FakeRunner(result)).run(
        TOOLS["c.nmap"], nmap_call(), SCOPE
    )
    assert done.result is None
    assert done.error is not None
    assert said in done.error
    assert done.raw == ((result.stdout + result.stderr).decode() or None)


async def test_a_runner_that_refuses_is_reported_in_its_words(sessions: Sessions) -> None:
    done = await executor(
        sessions, local=FakeRunner(RunnerError("the tool launcher did not answer"))
    ).run(TOOLS["c.nmap"], nmap_call(), SCOPE)
    assert done.error == "the tool launcher did not answer"


async def test_output_that_was_cut_but_read_is_marked_as_cut(sessions: Sessions) -> None:
    done = await executor(sessions, local=FakeRunner(ran(truncated=True))).run(
        TOOLS["c.nmap"], nmap_call(), SCOPE
    )
    assert done.result is not None
    assert done.result.truncated


async def test_a_tool_with_no_parser_is_not_reported_as_finding_nothing(
    sessions: Sessions,
) -> None:
    done = await executor(sessions, local=FakeRunner(ran(stdout=b"words"))).run(
        custom(), build_call(custom().manifest, {}), SCOPE
    )
    assert done.result is None or done.result.parser == "none"
    assert done.raw == "words"
    assert done.result is not None
    assert summarize(done.result) == [NOT_READ]


async def test_the_tools_that_cannot_run_here_are_named_with_the_reason(
    sessions: Sessions,
) -> None:
    tools = [TOOLS["c.nmap"], TOOLS["b.headers"]]
    assert await executor(sessions).unavailable(tools) == {}
    missing = await executor(sessions, probe=Probe(found=False)).unavailable(tools)
    assert list(missing) == ["c.nmap"]  # what is built in always runs
    assert "not found" in missing["c.nmap"]
    nowhere = await executor(sessions, local=None).unavailable(tools)
    assert nowhere == {"c.nmap": NO_RUNNER}
