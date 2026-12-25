"""Every program the image ships is found the way the app finds it and answers its version check.

Run inside the built image (see ci.yml): it prints one line per program and exits with 1 when a
shipped one is missing, or when a program that is found does not answer with its version.
"""


# ruff: noqa: T201
import os
import re
import subprocess
import sys

from app.tools.manifest import Manifest, Tier
from app.tools.registry import bundled_tools
from app.tools.settings import SystemProbe

# Not in the image on purpose, because of its size (docs/how-to/tools.md).
NOT_SHIPPED = {"c.nuclei"}


def problem_with(manifest: Manifest, path: str) -> str | None:
    """Why the program at `path` is not the tool the manifest describes, or None."""
    if manifest.version is None:
        return None
    ran = subprocess.run(  # noqa: S603  # nosec B603
        [path, *manifest.version.args],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
        env={**os.environ, "HOME": "/tmp"},  # noqa: S108  # nosec B108
    )
    output = ran.stdout + ran.stderr
    if re.search(manifest.version.pattern, output):
        return None
    return f"did not answer with a version: {output[:500]!r}"


def main() -> int:
    probe = SystemProbe()
    failed = False
    for tool in bundled_tools():
        manifest = tool.manifest
        if manifest.execution != "process" or manifest.binary is None:
            continue
        path = probe.locate(manifest.binary)
        shipped = manifest.tier in (Tier.CORE, Tier.PACK) and manifest.id not in NOT_SHIPPED
        if path is None:
            if shipped:
                print(f"::error::{manifest.id}: {manifest.binary} is not in the image")
                failed = True
            continue
        problem = problem_with(manifest, path)
        print(f"{manifest.id}: {path} {'ok' if problem is None else 'FAILED'}")
        if problem is not None:
            print(f"::error::{manifest.id}: {path} {problem}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
