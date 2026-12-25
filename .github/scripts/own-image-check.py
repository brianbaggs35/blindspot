"""Runs the shipped tools in Docker from Blindspot's own image, the way the app does.

Run inside a container of the built image that can reach Docker (see docker-socket-test.sh), with
the Docker address as its argument. Each tool that may run this way answers its version check from
a new, locked-down container of the same image; it exits with 1 when one does not.
"""

# ruff: noqa: T201
import asyncio
import re
import sys
from pathlib import Path

import app.tools
from app.tools.docker import own
from app.tools.docker.runner import build_docker_runner
from app.tools.registry import bundled_tools
from app.tools.runner.model import RunnerError, RunRequest
from app.tools.settings import SystemProbe, fits_own_image

LOCK = Path(app.tools.__file__).parent / "images.lock.json"


async def main(host: str) -> int:
    found = own.find(host)
    if found.reference is None:
        print(f"::error::{found.note}")
        return 1
    image = found.reference
    print(f"Blindspot's own image: {image}")

    async def approved() -> frozenset[str]:
        return frozenset({image})

    runner = build_docker_runner(host, str(LOCK), pull_missing=False, approved=approved)
    assert runner is not None  # noqa: S101  # nosec B101 - a host was given
    probe = SystemProbe(host)
    failed = tried = 0
    for tool in bundled_tools():
        manifest = tool.manifest
        program = probe.locate(manifest.binary) if manifest.binary else None
        if program is None or manifest.version is None or not fits_own_image(manifest):
            continue
        tried += 1
        request = RunRequest((program, *manifest.version.args), image=image, network="none")
        try:
            ran = await runner.run(request)
        except RunnerError as error:
            print(f"::error::{manifest.id}: {error}")
            failed += 1
            continue
        output = (ran.stdout + ran.stderr).decode("utf-8", "replace")
        ok = re.search(manifest.version.pattern, output) is not None
        print(f"{manifest.id}: {program} {'ok' if ok else 'FAILED'}")
        if not ok:
            print(f"::error::{manifest.id} did not answer with a version: {output[:500]!r}")
            failed += 1
    await runner.aclose()
    if not tried:
        print("::error::No shipped tool was run.")
    return 1 if failed or not tried else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1])))
