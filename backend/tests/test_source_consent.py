"""No code leaves the machine without consent: what an agent is told about the imported code, what
it may read back, and which pentests may run a tool that reads code at all."""

import io
import uuid
import zipfile
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.agents_helpers import Runner, ScriptedBrain, done, make_engine, start_mission, steps_of
from tests.test_pentest_gate import authorized, move

from app.agents.engine import MissionEngine
from app.agents.ports import Execution, ReadRequest, ToolRequest
from app.agents.settings import save_techniques
from app.agents.techniques import Techniques
from app.config import get_settings
from app.pentests.scope import CompiledScope
from app.source.ai import MAX_PLACES, code_notes, consent_given
from app.tools.argv import Call
from app.tools.parsers.schema import CodeLocation, Issue, Severity, ToolResult
from app.tools.registry import Tool

Sessions = async_sessionmaker[AsyncSession]
STATIC_TEST = "WSTG-INFO-05"  # its playbook names the secret and code scanners
# Put together here so that no scanner mistakes this file for a leak.
KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
CODE = "    os.system('ls')"
SEMGREP = ToolRequest(tool="o.semgrep", values={}, why="look for unsafe code")


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("BLINDSPOT_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
async def sessions(admin: TestClient, database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@dataclass
class Scanner(Runner):
    """Records the argument list of each call, and reports one finding in the code."""

    calls: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    issues: list[Issue] = field(default_factory=list[Issue])

    async def unavailable(self, tools: list[Tool]) -> dict[str, str]:
        return {}

    async def run(self, tool: Tool, call: Call, scope: CompiledScope) -> Execution:
        self.calls.append(call.argv)
        result = ToolResult(tool=tool.manifest.id, parser="semgrep_json", issues=self.issues)
        return Execution(result, "raw output", 0, 5)


def finding(path: str = "app/main.py", line: int = 5, *tags: str) -> Issue:
    return Issue(
        title="Command built from input",
        severity=Severity.HIGH,
        target=f"{path}:{line}",
        location=CodeLocation(path=path, line=line),
        tags=list(tags),
    )


def archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        made.writestr("app/main.py", f"import os\n\n\ndef run():\n{CODE}\n")
        made.writestr("app/keys.py", f'ID = "{KEY}"\nname = "plain"\n')
        made.writestr("README.md", "# demo\n")
    return buffer.getvalue()


def import_code(admin: TestClient, made: dict[str, Any], *, consent: bool = False) -> None:
    base = f"/api/pentests/{made['id']}/source"
    assert admin.put(base, params={"filename": "c.zip"}, content=archive()).status_code == 200
    if consent:
        assert admin.put(f"{base}/ai-consent", json={"allow": True}).status_code == 200


async def mission(
    admin: TestClient,
    sessions: Sessions,
    turns: list[Any],
    scanner: Scanner,
    *,
    consent: bool = False,
    box: str = "white",
    code: bool = True,
) -> tuple[MissionEngine, ScriptedBrain, uuid.UUID]:
    made = authorized(admin, box=box)
    if code:
        import_code(admin, made, consent=consent)
    assert move(admin, made, "running").status_code == 200
    brain = ScriptedBrain({STATIC_TEST: turns})
    engine = make_engine(sessions, brain, scanner)
    return engine, brain, await start_mission(engine, sessions, made, (STATIC_TEST,))


def told(brain: ScriptedBrain) -> str:
    """Everything the agent was told, in every turn."""
    return "\n".join(
        [*(f for context in brain.asked for f in context.facts)]
        + [step.account for context in brain.asked for step in context.history]
    )


async def test_without_consent_the_agent_is_told_what_was_found_but_none_of_the_code(
    admin: TestClient, sessions: Sessions
) -> None:
    scanner = Scanner(issues=[finding()])
    engine, brain, mission_id = await mission(admin, sessions, [SEMGREP, done()], scanner)
    await engine.run(mission_id)
    assert len(scanner.calls) == 1
    said = told(brain)
    assert "1 issue found: 1 high" in said
    assert "os.system" not in said
    assert "app/main.py" not in said


async def test_with_consent_it_is_given_the_lines_at_each_place_and_never_a_secret(
    admin: TestClient, sessions: Sessions
) -> None:
    scanner = Scanner(
        issues=[finding(), finding("app/keys.py", 1), finding("app/keys.py", 2, "secret")]
    )
    engine, brain, mission_id = await mission(
        admin, sessions, [SEMGREP, done()], scanner, consent=True
    )
    await engine.run(mission_id)
    said = told(brain)
    assert "app/main.py:5 Command built from input: " in said
    assert "os.system('ls')" in said
    assert "app/keys.py:1" in said  # the place is shown, with what looks like a key hidden
    assert KEY not in said
    assert "app/keys.py:2" not in said  # a place a secret scanner pointed at is never quoted


async def test_a_consent_that_was_taken_back_stops_it_at_once(
    admin: TestClient, sessions: Sessions
) -> None:
    made = authorized(admin, box="white")
    import_code(admin, made, consent=True)
    admin.put(f"/api/pentests/{made['id']}/source/ai-consent", json={"allow": False})
    assert move(admin, made, "running").status_code == 200
    scanner = Scanner(issues=[finding()])
    brain = ScriptedBrain({STATIC_TEST: [SEMGREP, done()]})
    engine = make_engine(sessions, brain, scanner)
    mission_id = await start_mission(engine, sessions, made, (STATIC_TEST,))
    await engine.run(mission_id)
    assert "os.system" not in told(brain)


async def test_the_tool_is_given_the_imported_code_and_nothing_else(
    admin: TestClient, sessions: Sessions, tmp_path: Path
) -> None:
    scanner = Scanner()
    engine, _brain, mission_id = await mission(admin, sessions, [SEMGREP, done()], scanner)
    await engine.run(mission_id)
    [argv] = scanner.calls
    assert argv[-1].startswith(str(tmp_path / "source"))
    assert argv[-1].endswith("/blindspot-source")
    assert argv[-1] in str(next(tmp_path.glob("source/*/blindspot-source")))


@pytest.mark.parametrize("box", ["black", "grey"])
async def test_a_tool_that_reads_code_is_refused_on_a_pentest_that_is_not_white_box(
    admin: TestClient, sessions: Sessions, box: str
) -> None:
    scanner = Scanner()
    engine, _brain, mission_id = await mission(
        admin,
        sessions,
        [SEMGREP, done("blocked", summary="Refused.")],
        scanner,
        box=box,
        code=False,
    )
    await engine.run(mission_id)
    [step, *_] = await steps_of(sessions, mission_id)
    assert (step.status, scanner.calls) == ("denied", [])
    assert "white-box" in step.note


async def test_a_white_box_pentest_with_no_code_imported_cannot_run_one_either(
    admin: TestClient, sessions: Sessions
) -> None:
    scanner = Scanner()
    engine, _brain, mission_id = await mission(
        admin, sessions, [SEMGREP, done("blocked", summary="No code.")], scanner, code=False
    )
    await engine.run(mission_id)
    [step, *_] = await steps_of(sessions, mission_id)
    assert (step.status, scanner.calls) == ("denied", [])
    assert "none imported" in step.note


async def test_what_a_tool_said_about_the_code_cannot_be_read_back_without_consent(
    admin: TestClient, sessions: Sessions
) -> None:
    async with sessions.begin() as session:
        await save_techniques(session, Techniques(readback=True))
    read = ReadRequest(step=1, offset=0, length=4000)
    scanner = Scanner(issues=[finding()])
    engine, brain, mission_id = await mission(admin, sessions, [SEMGREP, read, done()], scanner)
    await engine.run(mission_id)
    steps = await steps_of(sessions, mission_id)
    assert steps[1].tool == "read"
    assert "has not been allowed to be shared with the AI" in steps[1].note
    assert "Command built from input" not in told(brain)


async def test_with_consent_it_can_be_read_back(admin: TestClient, sessions: Sessions) -> None:
    async with sessions.begin() as session:
        await save_techniques(session, Techniques(readback=True))
    read = ReadRequest(step=1, offset=0, length=4000)
    scanner = Scanner(issues=[finding()])
    engine, _brain, mission_id = await mission(
        admin, sessions, [SEMGREP, read, done()], scanner, consent=True
    )
    await engine.run(mission_id)
    steps = await steps_of(sessions, mission_id)
    assert "Command built from input" in steps[1].note


async def test_the_notes_are_empty_without_consent_and_capped_with_it(
    admin: TestClient, sessions: Sessions
) -> None:
    made = authorized(admin, box="white")
    import_code(admin, made)
    pentest = uuid.UUID(made["id"])
    many = ToolResult(
        tool="o.semgrep",
        parser="semgrep_json",
        issues=[finding("app/main.py", 5)] * (MAX_PLACES + 5)
        + [finding("gone.py", 1), finding("app/main.py", 99), finding("README.md", 1)],
    )
    async with sessions() as session:
        assert not await consent_given(session, pentest)
        assert await code_notes(session, pentest, many) == []
        assert not await consent_given(session, uuid.uuid4())
    import_code(admin, made, consent=True)
    async with sessions() as session:
        assert await consent_given(session, pentest)
        notes = await code_notes(session, pentest, many)
    assert len(notes) == MAX_PLACES
    assert all("os.system" in line for line in notes)
    async with sessions() as session:
        elsewhere = ToolResult(
            tool="o.semgrep", parser="semgrep_json", issues=[finding("gone.py", 1)]
        )
        assert await code_notes(session, pentest, elsewhere) == []
