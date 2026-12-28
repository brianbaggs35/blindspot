"""What to do when a tool cannot run: steps a person can follow, with commands to copy.

Blindspot never installs software on its own. When a program or Docker is missing, the Tools page
shows these steps for an administrator to carry out on the machine. Every name that goes into a
command comes from a validated manifest or setting (see `Binary` and `Image`) and is quoted too.
"""

import shlex
from dataclasses import dataclass

from app.db.models import ToolSetting
from app.tools.manifest import Manifest, Tier
from app.tools.settings import Resolution, Status, binary_of, image_of

DOCKER_INSTALL_URL = "https://docs.docker.com/engine/install/"


@dataclass(frozen=True)
class InstallCommand:
    """One command to copy. `label` says where it applies, such as "Debian and Ubuntu"."""

    label: str
    text: str


@dataclass(frozen=True)
class InstallStep:
    title: str
    detail: str
    commands: tuple[InstallCommand, ...] = ()
    link: str | None = None


def _program_steps(manifest: Manifest, wanted: str) -> list[InstallStep]:
    name = shlex.quote(wanted.rsplit("/", 1)[-1])
    return [
        InstallStep(
            f"Install {manifest.name} on this machine",
            "Use the package manager of the system Blindspot runs on. In a container that is "
            "the container: installing on the computer that runs Docker does not help. The "
            "package may be named differently, so the tool's own page has the exact steps.",
            (
                InstallCommand("Debian and Ubuntu", f"sudo apt-get install -y {name}"),
                InstallCommand("Alpine and Wolfi", f"sudo apk add {name}"),
                InstallCommand("macOS (Homebrew)", f"brew install {name}"),
            ),
            manifest.homepage,
        ),
        InstallStep(
            "Already installed somewhere else?",
            "Find where it is, then set that path as the program in this tool's Settings.",
            (InstallCommand("Find it", f"command -v {name}"),),
        ),
    ]


def _mounted_steps(wanted: str) -> list[InstallStep]:
    """Where a custom tool's program has to be: inside the Blindspot container."""
    return [
        InstallStep(
            "Put the program where Blindspot can run it",
            f"The path {wanted} is inside the Blindspot container, so mount the folder that "
            "holds the program under /opt. It has to run on Linux (Wolfi, glibc; a static binary "
            "is safest) and be readable and executable by everyone (chmod 755).",
            (
                InstallCommand(
                    "compose.yaml, under blindspot: volumes:",
                    "- ./tools:/opt/custom-tools:ro",
                ),
                InstallCommand("Apply the change", "docker compose up -d"),
            ),
        ),
    ]


def _docker_steps(manifest: Manifest, image: str | None) -> list[InstallStep]:
    if image is None:
        return []
    return [
        InstallStep(
            f"Or run {manifest.name} in Docker",
            "Download its image once, then choose Docker in this tool's Settings.",
            (InstallCommand("Download the image", f"docker pull {shlex.quote(image)}"),),
        )
    ]


SOCKET = "/var/run/docker.sock"
COMPOSE_LINES = """services:
  blindspot:
    environment:
      BLINDSPOT_DOCKER_HOST: unix:///var/run/docker.sock
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    group_add:
      - "<the number from the step above>"
"""


def connect_steps() -> list[InstallStep]:
    """How to give Blindspot a Docker. Blindspot runs in a container, so none of this can be done
    from inside it: a person does it on the machine."""
    return [
        InstallStep(
            "Install Docker, if the machine has none",
            "Blindspot itself usually runs in Docker, so it is there already.",
            (InstallCommand("Check that it answers", "docker version"),),
            DOCKER_INSTALL_URL,
        ),
        InstallStep(
            "Find the group that owns Docker's socket",
            "Blindspot does not run as root, so it needs this group to use the socket.",
            (InstallCommand("On the machine that runs Docker", f"stat -c %g {SOCKET}"),),
        ),
        InstallStep(
            "Add the socket, its address and that group to compose.yaml",
            "These lines go beside the ones already there. Whoever controls Blindspot then "
            "controls Docker on this machine; the Docker how-to describes a socket proxy that "
            "limits that.",
            (InstallCommand("compose.yaml", COMPOSE_LINES.rstrip()),),
        ),
        InstallStep(
            "Start Blindspot again",
            "Then press Check again here.",
            (InstallCommand("Apply the change", "docker compose up -d"),),
        ),
    ]


def install_steps(
    manifest: Manifest, setting: ToolSetting | None, found: Resolution
) -> list[InstallStep]:
    """The steps for a tool that cannot run, or none when it can (or is switched off)."""
    wanted = binary_of(manifest, setting)
    image = image_of(manifest, setting)
    if found.status is Status.BINARY_NOT_FOUND and wanted:
        if manifest.tier is Tier.CUSTOM:
            return _mounted_steps(wanted)
        return [*_program_steps(manifest, wanted), *_docker_steps(manifest, image)]
    if found.status is Status.DOCKER_UNREACHABLE:
        steps = [
            InstallStep(
                "Install Docker, or start it",
                "Install Docker Engine on the machine, then make sure it is running. "
                "If Blindspot runs in a container, give it Docker's socket "
                "(see the Docker how-to).",
                (InstallCommand("Check that it answers", "docker version"),),
                DOCKER_INSTALL_URL,
            )
        ]
        if wanted:
            steps.extend(_program_steps(manifest, wanted)[:1])
        return steps
    if found.status is Status.IMAGE_MISSING:
        steps = [
            InstallStep(
                "Give this tool an image",
                "Set the image, pinned by its digest, in this tool's Settings. "
                "Then download it once with docker pull.",
                (InstallCommand("Download an image", "docker pull <image>@sha256:<digest>"),),
            )
        ]
        if wanted:
            steps.extend(_program_steps(manifest, wanted)[:1])
        return steps
    return []
