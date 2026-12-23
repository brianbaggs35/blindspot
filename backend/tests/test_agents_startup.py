"""Building the agents when the server starts."""

import time
from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from tests.conftest import app_of

from app.agents.startup import build_supervisor, open_agents
from app.agents.supervisor import MissionSupervisor
from app.config import get_settings
from app.db.migrate import upgrade
from app.db.session import Database
from app.main import create_app


class Flaky:
    """A supervisor whose database is not there the first time."""

    def __init__(self) -> None:
        self.tries = 0

    async def start(self) -> None:
        self.tries += 1
        if self.tries < 2:
            raise OSError("not yet")


async def test_the_agents_wait_for_the_database() -> None:
    flaky = Flaky()
    handed: list[object] = []
    await open_agents(cast("MissionSupervisor", flaky), handed.append, retry_s=0)
    assert flaky.tries == 2
    assert handed == [flaky]


def test_there_are_no_agents_where_nothing_can_run_a_tool() -> None:
    database = cast("Database", object())
    assert build_supervisor(database, local=None, docker=None, docker_host="") is None


@pytest.fixture
def launcher(monkeypatch: pytest.MonkeyPatch, database_url: str) -> Iterator[TestClient]:
    """The app as it is in the container, with a launcher socket set."""
    monkeypatch.setenv("BLINDSPOT_TOOLS_SOCKET", "/nowhere/launcher.sock")
    get_settings.cache_clear()
    upgrade(database_url)
    with TestClient(create_app()) as client:
        yield client
    get_settings.cache_clear()


def test_a_server_with_a_launcher_has_agents(launcher: TestClient) -> None:
    state: Any = app_of(launcher).state
    give_up = time.monotonic() + 20
    while state.missions is None:
        assert time.monotonic() < give_up
        time.sleep(0.05)
    assert isinstance(state.missions, MissionSupervisor)
