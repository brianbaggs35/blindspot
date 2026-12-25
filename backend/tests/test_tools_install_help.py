"""What the Tools page tells a person to do when a tool cannot run."""

from typing import Any

from tests.tools_helpers import NMAP, manifest

from app.db.models import ToolSetting
from app.tools.docker.own import OwnImage
from app.tools.install_help import DOCKER_INSTALL_URL, install_steps
from app.tools.manifest import Manifest
from app.tools.settings import DockerState, Resolution, RunMode, Status, resolve

IMAGE = "ghcr.io/x/nmap@sha256:" + "c" * 64


class Machine:
    def __init__(self, *, docker: bool = False, have: dict[str, str] | None = None) -> None:
        self.docker_up = docker
        self.have = have or {}

    def locate(self, binary: str) -> str | None:
        return self.have.get(binary)

    def docker(self) -> DockerState:
        return DockerState(self.docker_up, "" if self.docker_up else "Docker is not reachable.")

    def own_image(self) -> OwnImage:
        return OwnImage(None, "No image of its own.")


def steps_for(
    document: dict[str, Any],
    default: RunMode = RunMode.AUTO,
    setting: ToolSetting | None = None,
    *,
    docker: bool = False,
    have: dict[str, str] | None = None,
) -> tuple[Resolution, list[Any]]:
    one = Manifest.model_validate(document)
    found = resolve(one, setting, default, Machine(docker=docker, have=have))
    return found, install_steps(one, setting, found)


def test_a_missing_program_gets_package_commands_and_a_way_to_say_where_it_is() -> None:
    found, steps = steps_for(manifest(NMAP, homepage="https://nmap.org"))
    assert found.status is Status.BINARY_NOT_FOUND
    install, elsewhere = steps
    assert install.title == "Install Nmap on this machine"
    assert install.link == "https://nmap.org"
    assert [one.text for one in install.commands] == [
        "sudo apt-get install -y nmap",
        "sudo apk add nmap",
        "brew install nmap",
    ]
    assert elsewhere.commands[0].text == "command -v nmap"


def test_a_missing_program_with_an_image_also_offers_the_docker_way() -> None:
    found, steps = steps_for(manifest(NMAP, image=IMAGE))
    assert found.status is Status.BINARY_NOT_FOUND
    assert steps[-1].title == "Or run Nmap in Docker"
    assert steps[-1].commands[0].text == f"docker pull {IMAGE}"


def test_only_the_program_name_goes_into_a_command_even_from_a_path() -> None:
    setting = ToolSetting(tool_id="c.nmap", enabled=True, binary_path="/opt/odd tools/nmap")
    _found, steps = steps_for(NMAP, setting=setting)
    assert steps[0].commands[0].text == "sudo apt-get install -y nmap"
    quoted = ToolSetting(tool_id="c.nmap", enabled=True, binary_path="/opt/a;b/nmap;x")
    _found, steps = steps_for(NMAP, setting=quoted)
    assert steps[0].commands[0].text == "sudo apt-get install -y 'nmap;x'"


def test_docker_that_does_not_answer_gets_install_steps_and_the_program_alternative() -> None:
    found, steps = steps_for(manifest(NMAP, image=IMAGE), RunMode.DOCKER_ONLY)
    assert found.status is Status.DOCKER_UNREACHABLE
    docker, program = steps
    assert docker.link == DOCKER_INSTALL_URL
    assert docker.commands[0].text == "docker version"
    assert program.title == "Install Nmap on this machine"
    assert len(steps) == 2


def test_docker_that_does_not_answer_has_no_program_step_for_a_tool_without_one() -> None:
    one = Manifest.model_validate(NMAP).model_copy(update={"binary": None})
    found = resolve(one, None, RunMode.DOCKER_ONLY, Machine())
    assert found.status is Status.DOCKER_UNREACHABLE
    assert [step.link for step in install_steps(one, None, found)] == [DOCKER_INSTALL_URL]


def test_a_tool_with_no_image_is_told_to_set_one() -> None:
    found, steps = steps_for(NMAP, RunMode.DOCKER_ONLY, docker=True)
    assert found.status is Status.IMAGE_MISSING
    assert steps[0].title == "Give this tool an image"
    assert "docker pull" in steps[0].commands[0].text
    assert steps[1].title == "Install Nmap on this machine"
    assert len(steps) == 2


def test_an_image_problem_alone_when_the_tool_has_no_program() -> None:
    one = Manifest.model_validate(NMAP).model_copy(update={"binary": None})
    found = resolve(one, None, RunMode.DOCKER_ONLY, Machine(docker=True))
    assert [step.title for step in install_steps(one, None, found)] == ["Give this tool an image"]


def test_a_tool_that_runs_or_is_switched_off_needs_nothing() -> None:
    found, steps = steps_for(NMAP, have={"nmap": "/usr/bin/nmap"})
    assert (found.status, steps) == (Status.READY, [])
    off = ToolSetting(tool_id="c.nmap", enabled=False)
    found, steps = steps_for(NMAP, setting=off)
    assert (found.status, steps) == (Status.DISABLED, [])
