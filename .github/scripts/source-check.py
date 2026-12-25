"""Every shipped scanner does its job in the built image, run as a mission runs it.

Run inside a started container as the API's account (see ci.yml). Code with known faults is imported
the way the app imports it, and each tool runs through the launcher, as the account that has no
other rights, with the limits and variables its manifest names. It exits with 1 when a tool fails,
or finds nothing in code that has a fault. Nuclei is run against the app itself, to show that it
starts with the checks the image holds.

The tools that look packages up download their databases first, so this needs the internet.
"""

# ruff: noqa: T201
import asyncio
import io
import json
import os
import secrets
import string
import sys
import uuid
import zipfile
from typing import Any

from app.agents.executor import run_request
from app.config import get_settings
from app.source.store import import_archive, remove_all, root_of
from app.tools.argv import build_call
from app.tools.manifest import Manifest
from app.tools.parsers import parse_output
from app.tools.registry import bundled_tools
from app.tools.runner.local import build_runner
from app.tools.settings import SystemProbe, limits_of

# A storage bucket with none of the protections Checkov and Trivy look for.
TERRAFORM = 'resource "aws_s3_bucket" "example" {\n  bucket = "example"\n}\n'
# A release of a library with published flaws.
PACKAGES = {"node_modules/lodash": {"version": "4.17.4"}}
LOCK = {
    "name": "example",
    "version": "1.0.0",
    "lockfileVersion": 3,
    "requires": True,
    "packages": {"": {"name": "example", "dependencies": {"lodash": "4.17.4"}}, **PACKAGES},
}
# Code that runs whatever it is given, and that asks no certificate to prove itself.
PYTHON = (
    "import requests\n\n\n"
    "def run(text):\n"
    "    return eval(text)\n\n\n"
    "def fetch(url):\n"
    "    return requests.get(url, verify=False)\n"
)
SOURCE_TOOLS = (
    "o.checkov",
    "o.gitleaks",
    "o.trufflehog",
    "o.semgrep",
    "o.syft",
    "o.osv",
    "o.grype",
    "o.trivy",
)


def made_up(alphabet: str, length: int) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(length))


def keys() -> str:
    """Text shaped like keys, made new each time so that none is ever written down."""
    token = "ghp_" + made_up(string.ascii_letters + string.digits, 36)
    return f'GITHUB_TOKEN = "{token}"\n'


def example() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        made.writestr("main.tf", TERRAFORM)
        made.writestr("package-lock.json", json.dumps(LOCK))
        made.writestr("app.py", PYTHON)
        made.writestr("settings.py", keys())
    return buffer.getvalue()


async def run_tool(manifest: Manifest, params: dict[str, Any], root: str | None) -> str | None:
    """Why the tool did not do its job, or None."""
    runner = build_runner(get_settings().tools_socket)
    assert runner is not None  # noqa: S101  # nosec B101 - the container has a launcher
    program = SystemProbe().locate(manifest.binary or "")
    if program is None:
        return "is not in the image"
    call = build_call(manifest, params, root)
    limits = limits_of(manifest, None)
    ran = await runner.run(run_request(manifest, (program, *call.argv[1:]), limits, None))
    said = ran.stderr.decode("utf-8", "replace")[-800:]
    if ran.exit_code not in manifest.ok_exit_codes:
        # Some tools report what went wrong on their output instead.
        printed = ran.stdout.decode("utf-8", "replace")[-1500:]
        return f"ended with {ran.exit_code} (signal {ran.signal}): {said!r} {printed!r}"
    if root is None:
        return None
    result = parse_output(manifest.parsers[0], manifest.id, ran.stdout)
    if result.is_empty():
        return f"found nothing, so it did not read the code: {said!r}"
    print(f"{manifest.id}: {len(result.issues)} issues, {len(result.technologies)} packages")
    return None


async def check(root: str) -> int:
    manifests = {tool.manifest.id: tool.manifest for tool in bundled_tools()}
    runs: list[tuple[str, dict[str, Any], str | None]] = [(tool, {}, root) for tool in SOURCE_TOOLS]
    # The redirect on port 8080 is enough: what is checked is that the checks load and run.
    address = {"url": "http://127.0.0.1:8080/", "min_severity": "critical", "rate": 500}
    runs.append(("c.nuclei", address, None))
    failed = 0
    for tool_id, params, folder in runs:
        problem = await run_tool(manifests[tool_id], params, folder)
        if problem is not None:
            print(f"::error::{tool_id} {problem}")
            failed += 1
        elif folder is None:
            print(f"{tool_id}: ran with the checks in the image")
    return 1 if failed else 0


async def main() -> int:
    os.umask(0o007)  # as the API runs (docker/s6/api/run)
    pentest = uuid.uuid4()
    import_archive(pentest, example())
    try:
        root = root_of(pentest)
        assert root is not None  # noqa: S101  # nosec B101 - it was just imported
        return await check(root)
    finally:
        remove_all(pentest)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
