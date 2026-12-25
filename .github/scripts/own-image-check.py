"""Runs the shipped tools in Docker from Blindspot's own image, the way the app does.

Run inside a container of the built image that can reach Docker (see docker-socket-test.sh), with
the Docker address as its argument. Each tool that may run this way answers its version check from
a new, locked-down container of the same image; it exits with 1 when one does not.
"""

# ruff: noqa: T201
import asyncio
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import app.tools
from app.tools.docker import own
from app.tools.docker.runner import DockerRunner, build_docker_runner
from app.tools.manifest import Manifest
from app.tools.registry import bundled_tools
from app.tools.runner.model import RunnerError, RunRequest
from app.tools.settings import SystemProbe, fits_own_image

LOCK = Path(app.tools.__file__).parent / "images.lock.json"


def shipped_tools(host: str) -> Iterator[tuple[Manifest, str]]:
    """Every tool that may run from the own image, with where its program is in it."""
    probe = SystemProbe(host)
    for tool in bundled_tools():
        manifest = tool.manifest
        program = probe.locate(manifest.binary) if manifest.binary else None
        if program is not None and manifest.version is not None and fits_own_image(manifest):
            yield manifest, program


async def problem_with(
    runner: DockerRunner, manifest: Manifest, program: str, image: str
) -> str | None:
    """Why the tool did not answer its version check from a container of the image, or None."""
    assert manifest.version is not None  # noqa: S101  # nosec B101 - shipped_tools checks it
    request = RunRequest((program, *manifest.version.args), image=image, network="none")
    try:
        ran = await runner.run(request)
    except RunnerError as error:
        return str(error)
    output = (ran.stdout + ran.stderr).decode("utf-8", "replace")
    if re.search(manifest.version.pattern, output):
        return None
    return f"did not answer with a version: {output[:500]!r}"


async def check(host: str, image: str) -> int:
    async def approved() -> frozenset[str]:
        # The runner asks this before every run, and waits for the answer.
        await asyncio.sleep(0)
        return frozenset({image})

    runner = build_docker_runner(host, str(LOCK), pull_missing=False, approved=approved)
    assert runner is not None  # noqa: S101  # nosec B101 - a host was given
    failed = tried = 0
    for manifest, program in shipped_tools(host):
        tried += 1
        problem = await problem_with(runner, manifest, program, image)
        print(f"{manifest.id}: {program} {'ok' if problem is None else 'FAILED'}")
        if problem is not None:
            print(f"::error::{manifest.id}: {problem}")
            failed += 1
    await runner.aclose()
    if not tried:
        print("::error::No shipped tool was run.")
    return 1 if failed or not tried else 0


async def main(host: str) -> int:
    found = own.find(host)
    if found.reference is None:
        print(f"::error::{found.note}")
        return 1
    print(f"Blindspot's own image: {found.reference}")
    return await check(host, found.reference)


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1])))
