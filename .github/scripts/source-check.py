"""A shipped tool reads a pentest's imported source code in the built image, as a mission runs it.

Run inside a started container as the API's account (see ci.yml). The code is imported the way the
app imports it, and the tool runs through the launcher, as the account that has no other rights.
It exits with 1 when the tool cannot read the code or finds nothing in code that has a fault.
"""

# ruff: noqa: T201
import asyncio
import io
import os
import sys
import uuid
import zipfile

from app.config import get_settings
from app.source.store import import_archive, remove_all, root_of
from app.tools.argv import build_call
from app.tools.parsers import parse_output
from app.tools.registry import bundled_tools
from app.tools.runner.local import build_runner
from app.tools.runner.model import RunLimits, RunRequest
from app.tools.settings import SystemProbe

# A storage bucket with none of the protections Checkov looks for.
TERRAFORM = 'resource "aws_s3_bucket" "example" {\n  bucket = "example"\n}\n'
TOOLS = ("o.checkov",)


def example() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        made.writestr("main.tf", TERRAFORM)
    return buffer.getvalue()


async def check(root: str) -> int:
    runner = build_runner(get_settings().tools_socket)
    assert runner is not None  # noqa: S101  # nosec B101 - the container has a launcher
    probe = SystemProbe()
    manifests = {tool.manifest.id: tool.manifest for tool in bundled_tools()}
    failed = 0
    for tool_id in TOOLS:
        manifest = manifests[tool_id]
        call = build_call(manifest, {}, root)
        program = probe.locate(manifest.binary or "")
        assert program is not None, f"{tool_id} is not in the image"  # noqa: S101  # nosec B101
        ran = await runner.run(RunRequest((program, *call.argv[1:]), RunLimits(timeout_s=600)))
        said = ran.stderr.decode("utf-8", "replace")[-800:]
        if ran.exit_code not in manifest.ok_exit_codes:
            print(f"::error::{tool_id} ended with {ran.exit_code}: {said!r}")
            failed += 1
            continue
        issues = parse_output(manifest.parsers[0], tool_id, ran.stdout).issues
        print(f"{tool_id}: {len(issues)} findings in the imported code")
        if not issues:
            print(f"::error::{tool_id} found nothing, so it did not read the code: {said!r}")
            failed += 1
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
