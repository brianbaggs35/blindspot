"""Checks, from inside the running container, that the local runner really does what it promises.
The container job runs it as the API's user:

    docker exec --user blindspot <container> python -m app.tools.runner.selftest

It asks the launcher to run a few harmless programs and reads back who they ran as, which
capabilities they had, and what they could see. It prints each problem and exits with 1 if there
is one.
"""

import asyncio
import os
import pwd
import sys

from app.tools.runner.local import LocalRunner
from app.tools.runner.model import RunLimits, Runner, RunnerError, RunRequest

KEY_FILE = "/data/secrets/secret.key"


def _status(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in text.splitlines():
        name, _, value = line.partition(":")
        found[name] = value.strip()
    return found


async def check(runner: Runner, user: str, forbidden: str = KEY_FILE) -> list[str]:
    """What is wrong with the runner, in words; nothing is wrong when the list is empty."""
    problems: list[str] = []
    limits = RunLimits(timeout_s=20)
    uid = str(pwd.getpwnam(user).pw_uid)

    status = await runner.run(RunRequest(("cat", "/proc/self/status"), limits))
    found = _status(status.stdout.decode(errors="replace"))
    if found.get("Uid", "").split()[:1] != [uid]:
        problems.append(f"the program ran as {found.get('Uid')}, not as {user} ({uid})")
    held = {name: found.get(name, "x") for name in ("CapInh", "CapPrm", "CapEff", "CapAmb")}
    if any(value.strip("0") for value in held.values()):
        problems.append(f"the program has capabilities: {held}")
    if found.get("NoNewPrivs") != "1":
        problems.append("no-new-privileges is not set")
    if found.get("Groups", "x") != "":
        problems.append(f"the program is in groups: {found.get('Groups')}")

    environment = await runner.run(RunRequest(("env",), limits, {"ONE": "1"}))
    names = {line.partition("=")[0] for line in environment.stdout.decode().splitlines()}
    extra = names - {"PATH", "HOME", "TMPDIR", "LANG", "ONE", "PWD", "SHLVL", "_", "OLDPWD"}
    if extra:
        problems.append(f"the program's environment has more than it was given: {sorted(extra)}")

    # mktemp is given the whole path of the run's folder (TMPDIR), as a tool uses its HOME.
    scratch = await runner.run(RunRequest(("mktemp",), limits))
    if scratch.exit_code != 0:
        said = scratch.stderr.decode(errors="replace").strip()
        problems.append(f"the program could not write to its own folder: {said}")

    if await asyncio.to_thread(os.path.exists, forbidden):
        secret = await runner.run(RunRequest(("cat", forbidden), limits))
        if secret.exit_code == 0 or secret.stdout:
            problems.append(f"the program could read {forbidden}")

    slow = await runner.run(RunRequest(("sleep", "30"), RunLimits(timeout_s=1)))
    if not slow.timed_out:
        problems.append("a program that ran too long was not stopped")
    return problems


async def main(socket_path: str, user: str) -> int:
    try:
        problems = await check(LocalRunner.at(socket_path), user)
    except RunnerError as error:
        problems = [str(error)]
    for problem in problems:
        print(f"selftest: {problem}", file=sys.stderr)  # noqa: T201 - a command line tool
    if not problems:
        print("selftest: the local runner is sandboxed")  # noqa: T201
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(
        asyncio.run(
            main(
                os.environ.get("BLINDSPOT_TOOLS_SOCKET", "/run/blindspot-tools/launcher.sock"),
                os.environ.get("BLINDSPOT_TOOLS_USER", "blindspot-tools"),
            )
        )
    )
