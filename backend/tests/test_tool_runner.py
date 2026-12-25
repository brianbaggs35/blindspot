"""The local tool runner: the sandbox that runs a program, the launcher that serves it on a socket,
the client the API uses and the checks made from inside the container."""

import asyncio
import json
import os
import pwd
import runpy
import shutil
import signal
import stat
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.tools.runner import (
    BadRequestError,
    LocalRunner,
    RunLimits,
    RunnerError,
    RunRequest,
    RunResult,
    build_runner,
    launcher,
    protocol,
    sandbox,
    selftest,
)
from app.tools.runner.sandbox import Sandbox

HERE = Path(__file__).parent
FAKE_SETPRIV = str(HERE / "fakes" / "setpriv")
ME = pwd.getpwuid(os.getuid()).pw_name
FAST = RunLimits(timeout_s=20)


def found(path: str | None) -> Callable[..., str | None]:
    """A stand-in for shutil.which that finds `path`, or nothing."""

    def which(_name: str, **_options: object) -> str | None:
        return path

    return which


def request(*argv: str, **more: object) -> RunRequest:
    return RunRequest(argv=argv, limits=FAST, **more)  # type: ignore[arg-type]


def python(code: str) -> RunRequest:
    return request(sys.executable, "-c", code)


def alive(pid: int) -> bool:
    """Whether a process is still running (a zombie nobody has reaped yet is not)."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return False
    return text.rsplit(")", 1)[1].split()[0] != "Z"


# ---- what a request may be -------------------------------------------------------------------


def test_a_request_is_an_argument_list_with_limits() -> None:
    made = request("nmap", "-sV", "host")
    assert made.argv == ("nmap", "-sV", "host")
    assert made.limits.timeout_s == 20
    assert made.env == {}


@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        ((), "nothing to run"),
        (("",), "empty"),
        (("echo", "a\0b"), "NUL"),
        (("echo", "x" * 9000), "too long"),
        (("echo", *["y"] * 2001), "too many"),
        (("echo", *["z" * 8000] * 20), "command line is too long"),
    ],
)
def test_a_request_that_breaks_a_rule_is_refused(argv: tuple[str, ...], problem: str) -> None:
    with pytest.raises(BadRequestError, match=problem):
        RunRequest(argv=argv)


def test_input_and_environment_are_checked() -> None:
    with pytest.raises(BadRequestError, match="input is too long"):
        RunRequest(argv=("cat",), stdin=b"x" * (1024 * 1024 + 1))
    with pytest.raises(BadRequestError, match="too many environment"):
        RunRequest(argv=("env",), env={f"V{n}": "1" for n in range(40)})
    for name in ("1BAD", "has space", "", "A" * 65):
        with pytest.raises(BadRequestError, match="name is not valid"):
            RunRequest(argv=("env",), env={name: "1"})
    for name in (
        "PATH",
        "HOME",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "BLINDSPOT_SECRET_KEY",
        "PYTHONPATH",
    ):
        with pytest.raises(BadRequestError, match="may not be set"):
            RunRequest(argv=("env",), env={name: "1"})
    with pytest.raises(BadRequestError, match="value of TOKEN"):
        RunRequest(argv=("env",), env={"TOKEN": "a\0b"})
    with pytest.raises(BadRequestError, match="value of TOKEN"):
        RunRequest(argv=("env",), env={"TOKEN": "t" * 5000})


@pytest.mark.parametrize(
    "bad",
    [
        {"timeout_s": 0},
        {"timeout_s": 99999},
        {"max_output_bytes": 0},
        {"cpu_s": 0},
        {"memory_bytes": 1024},
        {"processes": 0},
        {"file_bytes": 0},
        {"open_files": 1},
        {"timeout_s": True},
        {"timeout_s": "5"},
    ],
)
def test_limits_have_a_range(bad: dict[str, object]) -> None:
    with pytest.raises(BadRequestError):
        RunLimits(**bad)  # type: ignore[arg-type]


def test_limits_travel_as_json() -> None:
    made = RunLimits(timeout_s=5, cpu_s=7)
    assert RunLimits.from_json(made.to_json()) == made
    assert RunLimits.from_json({}) == RunLimits()
    with pytest.raises(BadRequestError, match="object"):
        RunLimits.from_json([])
    with pytest.raises(BadRequestError, match="not known"):
        RunLimits.from_json({"nice": 5})
    with pytest.raises(BadRequestError, match="must be a number"):
        RunLimits.from_json({"cpu_s": "5"})


# ---- running a program ------------------------------------------------------------------------


async def test_shell_characters_never_reach_a_shell(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    nasty = f"a; touch {marker} && echo $(id) | cat `id` > {marker}\n&& $HOME ${{PATH}} *"
    result = await Sandbox().run(request("echo", nasty, "b|c", "d&e"))
    assert result.succeeded
    assert result.stdout.decode() == f"{nasty} b|c d&e\n"
    assert not marker.exists()
    assert result.argv == ("echo", nasty, "b|c", "d&e")


async def test_the_runner_starts_the_program_without_a_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[tuple[object, ...]] = []
    real = asyncio.create_subprocess_exec

    async def watch(*command: object, **options: object) -> asyncio.subprocess.Process:
        started.append(command)
        assert options["start_new_session"] is True
        return await real(*command, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", watch)
    await Sandbox().run(request("echo", "$(id)"))
    assert started == [(shutil.which("echo"), "$(id)")]


@pytest.mark.parametrize("program", ["sh", "bash", "/bin/sh", "zsh", "dash"])
async def test_a_shell_cannot_be_run(program: str) -> None:
    job = request(program, "-c", "id")
    target = Sandbox()
    with pytest.raises(BadRequestError, match="shell"):
        await target.run(job)


async def test_a_multi_call_program_may_run_under_the_name_of_an_applet(tmp_path: Path) -> None:
    """Where cat, env and sleep are all busybox, they must still run (a shell by that name or as
    busybox itself must not)."""
    one = tmp_path / "busybox"
    shutil.copy(shutil.which("echo") or "/bin/echo", one)
    applet = tmp_path / "applet"
    applet.symlink_to(one)
    done = await Sandbox().run(request(str(applet), "hello"))
    assert done.stdout == b"hello\n"
    job = request(str(one), "hello")
    target = Sandbox()
    with pytest.raises(BadRequestError, match="shell"):
        await target.run(job)


async def test_a_shell_under_another_name_cannot_be_run(tmp_path: Path) -> None:
    disguised = tmp_path / "harmless"
    disguised.symlink_to(shutil.which("sh") or "/bin/sh")
    job = request(str(disguised), "-c", "id")
    target = Sandbox()
    with pytest.raises(BadRequestError, match="shell"):
        await target.run(job)


async def test_a_program_that_is_not_there_is_an_error(tmp_path: Path) -> None:
    job = request("no-such-program-here")
    target = Sandbox()
    with pytest.raises(RunnerError, match="not installed"):
        await target.run(job)
    plain = tmp_path / "plain"
    plain.write_text("not executable")
    job = request(str(plain))
    target = Sandbox()
    with pytest.raises(RunnerError, match="not installed"):
        await target.run(job)


async def test_a_program_that_cannot_start_is_an_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.write_bytes(b"\x00\x01 not a program")
    broken.chmod(0o755)
    job = request(str(broken))
    target = Sandbox()
    with pytest.raises(RunnerError, match="could not be started"):
        await target.run(job)


async def test_output_stderr_and_the_exit_code_are_kept_apart() -> None:
    result = await Sandbox().run(
        python("import sys; sys.stdout.write('out'); sys.stderr.write('err'); sys.exit(3)")
    )
    assert (result.stdout, result.stderr, result.exit_code) == (b"out", b"err", 3)
    assert result.signal is None
    assert not result.succeeded
    assert not result.timed_out
    assert not result.truncated
    assert result.runner == "local"
    assert result.duration_s >= 0


async def test_output_is_kept_exactly_as_written() -> None:
    result = await Sandbox().run(
        python(
            "import sys; sys.stdout.buffer.write(bytes(range(256)) + b'\\xff\\xfe\\r\\n\\x00end')"
        )
    )
    assert result.stdout == bytes(range(256)) + b"\xff\xfe\r\n\x00end"


async def test_a_program_ended_by_a_signal_says_which() -> None:
    result = await Sandbox().run(python("import os, signal; os.kill(os.getpid(), signal.SIGTERM)"))
    assert result.exit_code is None
    assert result.signal == signal.SIGTERM
    assert not result.succeeded


async def test_input_reaches_the_program() -> None:
    result = await Sandbox().run(request("cat", stdin=b"hello \xff there"))
    assert result.stdout == b"hello \xff there"


async def test_a_program_that_ignores_its_input_is_not_a_problem() -> None:
    result = await Sandbox().run(request("true", stdin=b"x" * 900_000))
    assert result.succeeded


async def test_the_environment_holds_only_what_was_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLINDSPOT_SECRET_KEY", "do-not-leak")
    monkeypatch.setenv("IONOS_SECRET", "do-not-leak-either")
    result = await Sandbox().run(request("env", env={"MY_FLAG": "1"}))
    names = {line.partition("=")[0] for line in result.stdout.decode().splitlines()}
    assert {"PATH", "HOME", "TMPDIR", "LANG", "MY_FLAG"} <= names
    assert names <= {"PATH", "HOME", "TMPDIR", "LANG", "MY_FLAG", "PWD", "SHLVL", "_", "OLDPWD"}
    assert b"do-not-leak" not in result.stdout


async def test_the_work_folder_can_be_passed_through_whatever_the_umask(tmp_path: Path) -> None:
    root = tmp_path / "work"
    before = os.umask(0o077)  # as the container's entrypoint starts the launcher
    try:
        result = await Sandbox(work_root=str(root)).run(request("pwd"))
    finally:
        os.umask(before)
    assert result.exit_code == 0
    assert stat.S_IMODE(root.stat().st_mode) == 0o711


async def test_a_program_runs_in_a_work_directory_that_is_removed(tmp_path: Path) -> None:
    root = tmp_path / "work"
    result = await Sandbox(work_root=str(root)).run(request("pwd"))
    directory = result.stdout.decode().strip()
    assert Path(directory).parent == root
    assert not Path(directory).exists()
    home = await Sandbox(work_root=str(root)).run(request("env"))
    assert f"HOME={Path(directory).parent}/" in home.stdout.decode()


async def test_the_operating_system_limits_are_applied() -> None:
    limits = RunLimits(
        timeout_s=20,
        cpu_s=7,
        memory_bytes=1024**3,
        processes=1234,
        file_bytes=3 * 1024 * 1024,
        open_files=77,
    )
    result = await Sandbox().run(RunRequest(("cat", "/proc/self/limits"), limits))
    text = result.stdout.decode()

    def row(name: str) -> list[str]:
        line = next(line for line in text.splitlines() if line.startswith(name))
        return line[len(name) :].split()

    assert row("Max cpu time")[:2] == ["7", "7"]
    assert row("Max address space")[:2] == [str(1024**3)] * 2
    assert row("Max processes")[:2] == ["1234", "1234"]
    assert row("Max file size")[:2] == [str(3 * 1024 * 1024)] * 2
    assert row("Max open files")[:2] == ["77", "77"]
    assert row("Max core file size")[:2] == ["0", "0"]


async def test_a_file_bigger_than_the_limit_cannot_be_written() -> None:
    code = (
        "try:\n"
        "    with open('big', 'wb') as out:\n"
        "        out.write(b'x' * 100000)\n"
        "    print('written')\n"
        "except OSError as error:\n"
        "    print('refused', error.errno)\n"
    )
    result = await Sandbox().run(
        RunRequest((sys.executable, "-c", code), RunLimits(timeout_s=20, file_bytes=4096))
    )
    assert result.stdout.decode().startswith("refused")


async def test_the_launcher_ceiling_holds_a_request_down() -> None:
    held = Sandbox(ceiling=RunLimits(timeout_s=1, max_output_bytes=100))
    slow = await held.run(RunRequest(("sleep", "30"), RunLimits(timeout_s=500)))
    assert slow.timed_out
    assert slow.duration_s < 10
    loud = await held.run(python("print('x' * 5000)"))
    assert loud.truncated
    assert len(loud.stdout) == 100


async def test_a_run_has_a_ceiling_only_when_there_is_one() -> None:
    free = Sandbox()
    assert free.limited(RunLimits(timeout_s=900)).timeout_s == 900


# ---- stopping a run ---------------------------------------------------------------------------


async def test_the_timeout_kills_the_whole_process_group() -> None:
    code = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen(['sleep', '60'])\n"
        "print(child.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    result = await Sandbox().run(RunRequest((sys.executable, "-c", code), RunLimits(timeout_s=2)))
    assert result.timed_out
    assert result.signal == signal.SIGKILL
    assert not result.succeeded
    child = int(result.stdout.split()[0])
    await asyncio.sleep(0.3)
    assert not alive(child)


SLEEPER = (
    "import subprocess, time\n"
    "child = subprocess.Popen(['sleep', '60'])\n"
    "print(child.pid, flush=True)\n"
    "time.sleep(60)\n"
)


async def test_the_kill_switch_stops_every_run_that_is_going_and_what_each_started() -> None:
    sandbox = Sandbox()
    assert sandbox.kill_all() == 0  # nothing is running
    running = [
        asyncio.create_task(sandbox.run(RunRequest((sys.executable, "-c", SLEEPER), RunLimits())))
        for _ in range(2)
    ]
    for _ in range(100):
        if sandbox.running == 2:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(1.5)  # long enough for each to have started its child and said so
    assert sandbox.kill_all() == 2
    results = await asyncio.gather(*running)
    assert [one.signal for one in results] == [signal.SIGKILL, signal.SIGKILL]
    assert not any(one.timed_out for one in results)
    await asyncio.sleep(0.3)
    assert not any(alive(int(one.stdout.split()[0])) for one in results)
    assert sandbox.kill_all() == 0  # the runs are over and forgotten


async def test_the_output_cap_kills_the_whole_process_group() -> None:
    code = (
        "import subprocess, sys\n"
        "child = subprocess.Popen(['sleep', '60'])\n"
        "print(child.pid, flush=True)\n"
        "while True:\n"
        "    sys.stdout.write('x' * 65536)\n"
        "    sys.stdout.flush()\n"
    )
    result = await Sandbox().run(
        RunRequest((sys.executable, "-c", code), RunLimits(timeout_s=30, max_output_bytes=100_000))
    )
    assert result.truncated
    assert not result.timed_out
    assert len(result.stdout) + len(result.stderr) == 100_000
    assert not result.succeeded
    child = int(result.stdout.split()[0])
    await asyncio.sleep(0.3)
    assert not alive(child)


async def test_the_cap_is_shared_between_the_two_streams() -> None:
    code = (
        "import sys\nsys.stderr.write('e' * 50)\nsys.stderr.flush()\nsys.stdout.write('o' * 5000)\n"
    )
    result = await Sandbox().run(
        RunRequest((sys.executable, "-c", code), RunLimits(timeout_s=20, max_output_bytes=60))
    )
    assert result.truncated
    assert len(result.stdout) + len(result.stderr) == 60


async def test_what_a_program_left_running_is_killed_when_it_ends() -> None:
    code = (
        "import subprocess\n"
        "quiet = subprocess.DEVNULL\n"
        "child = subprocess.Popen(['sleep', '60'], stdout=quiet, stderr=quiet)\n"
        "print(child.pid)\n"
    )
    result = await Sandbox().run(python(code))
    assert result.succeeded
    await asyncio.sleep(0.3)
    assert not alive(int(result.stdout))


async def test_a_program_that_cannot_be_reaped_is_reported_as_killed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Stuck:
        async def wait(self) -> int:
            await asyncio.sleep(60)
            return 0

    monkeypatch.setattr(sandbox, "DRAIN_S", 0.05)
    assert await sandbox.reap(Stuck()) == -signal.SIGKILL  # type: ignore[arg-type]


def test_killing_a_group_that_is_gone_is_fine() -> None:
    sandbox.kill_group(2**22 - 5)


async def test_only_a_few_runs_go_at_once() -> None:
    held = Sandbox(max_concurrent=1)
    started = asyncio.get_running_loop().time()
    await asyncio.gather(held.run(request("sleep", "0.4")), held.run(request("sleep", "0.4")))
    assert asyncio.get_running_loop().time() - started >= 0.8


# ---- running as another user ------------------------------------------------------------------


async def test_a_program_is_started_through_setpriv_with_everything_dropped(tmp_path: Path) -> None:
    work = str(tmp_path / "work")
    held = Sandbox(user=ME, setpriv=FAKE_SETPRIV, work_root=work, drop_bounding=True)
    result = await held.run(request("echo", "hi"))
    assert result.stdout == b"hi\n"
    assert result.stderr.decode().splitlines() == [
        f"setpriv --reuid={os.getuid()}",
        f"setpriv --regid={pwd.getpwnam(ME).pw_gid}",
        "setpriv --clear-groups",
        "setpriv --no-new-privs",
        "setpriv --bounding-set=-all",
        "setpriv --inh-caps=-all",
        "setpriv --ambient-caps=-all",
    ]


async def test_the_bounding_set_is_left_alone_without_the_capability_to_empty_it(
    tmp_path: Path,
) -> None:
    held = Sandbox(
        user=ME, setpriv=FAKE_SETPRIV, work_root=str(tmp_path / "w"), drop_bounding=False
    )
    result = await held.run(request("true"))
    assert "--bounding-set=-all" not in result.stderr.decode()
    assert "setpriv --no-new-privs" in result.stderr.decode()


def test_the_capability_to_empty_the_bounding_set_is_looked_for(tmp_path: Path) -> None:
    status = tmp_path / "status"
    status.write_text("Name:\tx\nCapEff:\t0000000000000100\n")
    assert sandbox.can_drop_bounding(str(status)) is True
    status.write_text("Name:\tx\nCapEff:\t00000000000000bf\n")
    assert sandbox.can_drop_bounding(str(status)) is False
    assert isinstance(Sandbox().drop_bounding, bool)


def test_setpriv_is_looked_for_when_a_user_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", found("/usr/bin/setpriv"))
    assert Sandbox(user=ME).setpriv == "/usr/bin/setpriv"
    monkeypatch.setattr(shutil, "which", found(None))
    with pytest.raises(RunnerError, match="setpriv is not installed"):
        Sandbox(user=ME)


# ---- what travels on the socket ---------------------------------------------------------------


def a_result(**more: object) -> RunResult:
    base: dict[str, object] = {
        "argv": ("nmap", "-sV"),
        "executable": "/usr/bin/nmap",
        "exit_code": 0,
        "signal": None,
        "timed_out": False,
        "truncated": False,
        "duration_s": 1.5,
        "stdout": bytes(range(256)),
        "stderr": b"warn",
        "runner": "local",
    }
    return RunResult(**{**base, **more})  # type: ignore[arg-type]


def test_a_request_and_a_result_survive_the_trip() -> None:
    made = request("cat", "a b", env={"X": "1"}, stdin=b"\x00\xff")
    body = protocol.frame(protocol.encode_request(made))[protocol.HEADER_SIZE :]
    assert protocol.decode_request(body) == made
    for result in (a_result(), a_result(exit_code=None, signal=9, timed_out=True, truncated=True)):
        body = protocol.frame(protocol.encode_result(result))[protocol.HEADER_SIZE :]
        assert protocol.decode_answer(body) == result


def test_a_frame_announces_its_size_and_is_refused_when_too_large() -> None:
    framed = protocol.frame({"a": 1})
    size = protocol.frame_size(framed[: protocol.HEADER_SIZE], 100)
    assert framed[protocol.HEADER_SIZE :] == b'{"a":1}'
    assert size == 7
    with pytest.raises(RunnerError, match="too large"):
        protocol.frame_size(framed[: protocol.HEADER_SIZE], 5)


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b'{"argv": "echo", "env": {}, "stdin": ""}',
        b'{"argv": [1], "env": {}, "stdin": ""}',
        b'{"argv": ["echo"], "env": [], "stdin": ""}',
        b'{"argv": ["echo"], "env": {"A": 1}, "stdin": ""}',
        b'{"argv": ["echo"], "env": {}, "stdin": 5}',
        b'{"argv": ["echo"], "env": {}, "stdin": "***"}',
        b'{"argv": ["echo"], "env": {}, "stdin": "", "limits": 5}',
        b'{"argv": ["echo"], "env": {"PATH": "/x"}, "stdin": ""}',
    ],
)
def test_a_request_from_the_socket_is_checked_like_any_other(body: bytes) -> None:
    with pytest.raises(RunnerError):
        protocol.decode_request(body)


def test_a_request_without_limits_gets_the_defaults() -> None:
    made = protocol.decode_request(b'{"argv": ["echo"], "env": {}, "stdin": "", "limits": {}}')
    assert made.limits == RunLimits()


@pytest.mark.parametrize(
    "body",
    [
        b"nope",
        b"[]",
        b'{"ok": false, "error": "no good"}',
        b'{"ok": false}',
        b'{"ok": true}',
        b'{"ok": true, "argv": ["a"], "executable": "a", "exit_code": true, "signal": null,'
        b' "timed_out": false, "truncated": false, "duration_s": 1, "stdout": "", "stderr": "",'
        b' "runner": "local"}',
        b'{"ok": true, "argv": ["a"], "executable": "a", "exit_code": 0, "signal": null,'
        b' "timed_out": false, "truncated": false, "duration_s": 1, "stdout": 5, "stderr": "",'
        b' "runner": "local"}',
    ],
)
def test_an_answer_that_is_not_understood_is_an_error(body: bytes) -> None:
    with pytest.raises(RunnerError):
        protocol.decode_answer(body)


def test_a_message_says_what_it_asks_for() -> None:
    assert protocol.operation(b"{}") == "run"
    assert protocol.operation(json.dumps(protocol.encode_kill_all()).encode()) == "kill_all"
    assert protocol.operation(b'{"op": 7}') == ""
    assert protocol.decode_killed(json.dumps(protocol.encode_killed(3)).encode()) == 3


@pytest.mark.parametrize(
    "body", [b'{"ok": true}', b'{"ok": true, "killed": "2"}', b'{"ok": true, "killed": true}']
)
def test_a_count_that_is_not_a_number_is_an_error(body: bytes) -> None:
    with pytest.raises(RunnerError, match="refused"):
        protocol.decode_killed(body)
    with pytest.raises(RunnerError, match="no good"):
        protocol.decode_killed(b'{"ok": false, "error": "no good"}')


def test_the_error_the_launcher_gave_is_the_one_raised() -> None:
    with pytest.raises(RunnerError, match="no good"):
        protocol.decode_answer(b'{"ok": false, "error": "no good"}')
    with pytest.raises(RunnerError, match="refused the run"):
        protocol.decode_answer(b'{"ok": false}')


# ---- the launcher and its client --------------------------------------------------------------


@pytest.fixture
async def socket_path(tmp_path: Path) -> AsyncIterator[str]:
    """A launcher serving on a socket, run as the current user."""
    path = str(tmp_path / "run" / "launcher.sock")
    served = launcher.Launcher(Sandbox(), frozenset({os.getuid()}))
    task = asyncio.create_task(launcher.serve(path, served, group=os.getgid()))
    for _ in range(100):
        if Path(path).exists():
            break
        await asyncio.sleep(0.02)
    yield path
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_the_api_runs_a_tool_through_the_launcher(socket_path: str) -> None:
    runner = LocalRunner.at(socket_path)
    result = await runner.run(request("echo", "a; b", env={"K": "v"}))
    assert result.succeeded
    assert result.stdout == b"a; b\n"
    assert runner.name == "local"
    stat = Path(socket_path).stat()
    assert stat.st_mode & 0o777 == 0o660
    assert Path(socket_path).parent.stat().st_mode & 0o7777 == 0o750
    assert stat.st_gid == os.getgid()


async def test_the_api_can_stop_what_the_launcher_is_running(socket_path: str) -> None:
    runner = LocalRunner.at(socket_path)
    assert await runner.kill_all() == 0
    going = asyncio.create_task(runner.run(python("import time; time.sleep(60)")))
    await asyncio.sleep(0.5)
    assert await runner.kill_all() == 1
    result = await going
    assert result.signal == signal.SIGKILL
    assert not result.timed_out


async def test_a_launcher_that_cannot_be_reached_cannot_be_told_to_stop(tmp_path: Path) -> None:
    runner = LocalRunner.at(str(tmp_path / "nothing.sock"))
    with pytest.raises(RunnerError, match="did not answer"):
        await runner.kill_all()


async def test_a_stale_socket_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "again" / "launcher.sock"
    path.parent.mkdir()
    path.write_text("left over")
    served = launcher.Launcher(Sandbox(), frozenset({os.getuid()}))
    task = asyncio.create_task(launcher.serve(str(path), served))
    for _ in range(100):
        if path.is_socket():
            break
        await asyncio.sleep(0.02)
    result = await LocalRunner.at(str(path)).run(request("true"))
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert result.succeeded


async def test_the_launcher_refuses_what_a_request_may_not_ask(socket_path: str) -> None:
    runner = LocalRunner.at(socket_path)
    job = request("bash", "-c", "id")
    with pytest.raises(RunnerError, match="shell"):
        await runner.run(job)
    job = request("no-such-program-here")
    with pytest.raises(RunnerError, match="not installed"):
        await runner.run(job)


async def test_the_launcher_checks_what_arrives_on_its_socket(socket_path: str) -> None:
    async def send(body: bytes) -> dict[str, object]:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        writer.write(len(body).to_bytes(4, "big") + body)
        await writer.drain()
        header = await reader.readexactly(4)
        answer = await reader.readexactly(int.from_bytes(header, "big"))
        writer.close()
        return json.loads(answer)  # type: ignore[no-any-return]

    refused = await send(
        b'{"argv": ["env"], "env": {"LD_PRELOAD": "/x"}, "stdin": "", "limits": {}}'
    )
    assert refused["ok"] is False
    assert "may not be set" in str(refused["error"])
    garbage = await send(b"{{")
    assert garbage["ok"] is False


async def test_the_launcher_ignores_a_message_that_is_too_large_or_cut_short(
    socket_path: str,
) -> None:
    reader, writer = await asyncio.open_unix_connection(socket_path)
    writer.write((protocol.MAX_REQUEST_BYTES + 1).to_bytes(4, "big"))
    await writer.drain()
    header = await reader.readexactly(4)
    answer = await reader.readexactly(int.from_bytes(header, "big"))
    assert b"too large" in answer
    writer.close()

    reader, writer = await asyncio.open_unix_connection(socket_path)
    writer.write(b"\x00\x00")
    await writer.drain()
    writer.close()
    assert await reader.read() == b""
    # And it still answers.
    assert (await LocalRunner.at(socket_path).run(request("true"))).succeeded


async def test_the_launcher_gives_up_on_a_client_that_says_nothing(
    socket_path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launcher, "READ_TIMEOUT_S", 0.1)
    reader, writer = await asyncio.open_unix_connection(socket_path)
    assert await asyncio.wait_for(reader.read(), 5) == b""
    writer.close()


async def test_only_the_allowed_account_is_answered(tmp_path: Path) -> None:
    path = str(tmp_path / "other" / "launcher.sock")
    served = launcher.Launcher(Sandbox(), frozenset({os.getuid() + 1}))
    task = asyncio.create_task(launcher.serve(path, served))
    for _ in range(100):
        if Path(path).exists():
            break
        await asyncio.sleep(0.02)
    job = request("true")
    target = LocalRunner.at(path)
    with pytest.raises(RunnerError, match="did not answer"):
        await target.run(job)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_missing_launcher_is_an_error_not_a_crash(tmp_path: Path) -> None:
    job = request("true")
    target = LocalRunner.at(str(tmp_path / "nothing.sock"))
    with pytest.raises(RunnerError, match="did not answer"):
        await target.run(job)


async def test_a_launcher_that_answers_nonsense_is_an_error(tmp_path: Path) -> None:
    async def nonsense(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(protocol.frame({"ok": "maybe"}))
        await writer.drain()
        writer.close()

    path = str(tmp_path / "nonsense.sock")
    server = await asyncio.start_unix_server(nonsense, path=path)
    job = request("true")
    target = LocalRunner.at(path)
    with pytest.raises(RunnerError, match="refused the run"):
        await target.run(job)
    server.close()
    await server.wait_closed()

    async def huge(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write((protocol.MAX_ANSWER_BYTES + 1).to_bytes(4, "big"))
        await writer.drain()
        writer.close()

    path = str(tmp_path / "huge.sock")
    server = await asyncio.start_unix_server(huge, path=path)
    job = request("true")
    target = LocalRunner.at(path)
    with pytest.raises(RunnerError, match="too large"):
        await target.run(job)
    server.close()
    await server.wait_closed()


def test_the_launcher_is_built_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", found("/usr/bin/setpriv"))
    monkeypatch.setenv("BLINDSPOT_TOOLS_SOCKET", "/somewhere/launcher.sock")
    monkeypatch.setenv("BLINDSPOT_TOOLS_USER", "nobody")
    monkeypatch.setenv("BLINDSPOT_TOOLS_CLIENT_USER", ME)
    monkeypatch.setenv("BLINDSPOT_TOOLS_WORK", "/somewhere/work")
    path, served, group = launcher.build()
    assert path == "/somewhere/launcher.sock"
    assert served.allowed_uids == {os.getuid()}
    assert group == pwd.getpwnam(ME).pw_gid
    assert served.sandbox.user == "nobody"
    assert served.sandbox.work_root == "/somewhere/work"
    assert served.sandbox.ceiling == launcher.CEILING


def test_programs_are_never_run_as_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLINDSPOT_TOOLS_USER", "root")
    monkeypatch.setenv("BLINDSPOT_TOOLS_CLIENT_USER", ME)
    with pytest.raises(RunnerError, match="must not run as root"):
        launcher.build()


async def test_a_launcher_that_cannot_be_set_up_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BLINDSPOT_TOOLS_USER", "no-such-account-here")
    assert launcher.main() == 1
    assert "launcher:" in capsys.readouterr().err


def test_main_serves_until_it_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    served: list[str] = []

    async def stopped(path: str, _launcher: launcher.Launcher, *, group: int | None = None) -> None:
        served.append(path)
        raise asyncio.CancelledError

    monkeypatch.setenv("BLINDSPOT_TOOLS_SOCKET", "/x/launcher.sock")
    monkeypatch.setenv("BLINDSPOT_TOOLS_USER", "nobody")
    monkeypatch.setenv("BLINDSPOT_TOOLS_CLIENT_USER", ME)
    monkeypatch.setattr(shutil, "which", found("/usr/bin/setpriv"))
    monkeypatch.setattr(launcher, "serve", stopped)
    assert launcher.main() == 0
    assert served == ["/x/launcher.sock"]


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_the_launcher_module_can_be_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLINDSPOT_TOOLS_USER", "no-such-account-here")
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("app.tools.runner.launcher", run_name="__main__")
    assert stopped.value.code == 1


# ---- the runner the app uses ------------------------------------------------------------------


def test_there_is_no_runner_without_a_launcher() -> None:
    assert build_runner("") is None
    assert isinstance(build_runner("/run/x.sock"), LocalRunner)


def test_the_app_has_a_runner_when_a_launcher_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(create_app()) as client:
        assert client.app.state.tool_runner is None  # type: ignore[attr-defined]
    monkeypatch.setenv("BLINDSPOT_TOOLS_SOCKET", "/run/x.sock")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        assert isinstance(client.app.state.tool_runner, LocalRunner)  # type: ignore[attr-defined]


# ---- the checks made from inside the container ------------------------------------------------


class Pretend:
    """A runner that answers like a well sandboxed one, with the answers changed by `wrong`."""

    name = "pretend"

    def __init__(self, wrong: set[str]) -> None:
        self.wrong = wrong

    async def run(self, request: RunRequest) -> RunResult:
        program = request.argv[0]
        out = b""
        code: int | None = 0
        timed_out = False
        if program == "cat" and request.argv[1] == "/proc/self/status":
            uid = "1" if "uid" in self.wrong else "0"
            caps = "0000000000000001" if "caps" in self.wrong else "0000000000000000"
            out = (
                f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}\nCapInh:\t{caps}\nCapPrm:\t0000000000000000\n"
                f"CapEff:\t0000000000000000\nCapAmb:\t0000000000000000\n"
                f"NoNewPrivs:\t{'0' if 'nnp' in self.wrong else '1'}\n"
                f"Groups:\t{'5' if 'groups' in self.wrong else ''}\n"
            ).encode()
        elif program == "mktemp":
            code = 1 if "scratch" in self.wrong else 0
        elif program == "env":
            out = b"PATH=/x\nHOME=/y\n" + (b"SECRET=1\n" if "env" in self.wrong else b"")
        elif program == "cat":
            out = b"the key" if "read" in self.wrong else b""
            code = 0 if "read" in self.wrong else 1
        elif program == "sleep":
            timed_out = "slow" not in self.wrong
        return a_result(stdout=out, exit_code=code, timed_out=timed_out)


async def test_a_sandboxed_runner_passes_the_checks(tmp_path: Path) -> None:
    key = tmp_path / "secret.key"
    key.write_text("k")
    assert await selftest.check(Pretend(set()), "root", str(key)) == []
    assert await selftest.check(Pretend(set()), "root", str(tmp_path / "absent")) == []


async def test_every_way_of_not_being_sandboxed_is_found(tmp_path: Path) -> None:
    key = tmp_path / "secret.key"
    key.write_text("k")
    problems = await selftest.check(
        Pretend({"uid", "caps", "nnp", "groups", "env", "read", "slow", "scratch"}),
        "root",
        str(key),
    )
    assert len(problems) == 8
    joined = " ".join(problems)
    for word in (
        "ran as",
        "capabilities",
        "no-new-privileges",
        "groups",
        "environment",
        "read",
        "stopped",
        "its own folder",
    ):
        assert word in joined


async def test_the_selftest_reports_and_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fine(_runner: object, _user: str) -> list[str]:
        return []

    monkeypatch.setattr(selftest, "check", fine)
    assert await selftest.main("/run/x.sock", "root") == 0
    assert "sandboxed" in capsys.readouterr().out

    async def wrong(_runner: object, _user: str) -> list[str]:
        return ["it is wrong"]

    monkeypatch.setattr(selftest, "check", wrong)
    assert await selftest.main("/run/x.sock", "root") == 1
    assert "it is wrong" in capsys.readouterr().err

    async def down(_runner: object, _user: str) -> list[str]:
        raise RunnerError("the tool launcher did not answer")

    monkeypatch.setattr(selftest, "check", down)
    assert await selftest.main("/run/x.sock", "root") == 1
    assert "did not answer" in capsys.readouterr().err


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_the_selftest_module_can_be_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLINDSPOT_TOOLS_SOCKET", "/nowhere/launcher.sock")
    monkeypatch.setenv("BLINDSPOT_TOOLS_USER", "root")
    with pytest.raises(SystemExit) as stopped:
        runpy.run_module("app.tools.runner.selftest", run_name="__main__")
    assert stopped.value.code == 1
