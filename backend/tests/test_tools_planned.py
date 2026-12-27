"""The tools a methodology names that cannot run yet: each has a name, what it is and why."""

from fastapi.testclient import TestClient

from app.methodology.packs import bundled
from app.tools.planned import NOT_SHIPPED, PLANNED, label
from app.tools.registry import bundled_tools


def test_every_tool_a_methodology_names_is_either_there_or_described() -> None:
    named = {name for spec in bundled() for test in spec.tests() for name in test.playbook.tools}
    real = {tool.manifest.id for tool in bundled_tools()}
    assert named - real - set(PLANNED) == set()


def test_a_tool_that_exists_is_not_also_planned_and_nothing_planned_is_unused() -> None:
    real = {tool.manifest.id for tool in bundled_tools()}
    named = {name for spec in bundled() for test in spec.tests() for name in test.playbook.tools}
    assert real.isdisjoint(PLANNED)
    assert set(PLANNED) <= named


def test_every_entry_says_what_it_is_and_why_it_is_missing() -> None:
    for tool_id, tool in PLANNED.items():
        assert tool.id == tool_id
        assert tool.name != tool_id
        assert tool.explain.endswith(".")
        assert tool.reason.endswith(".")


def test_a_planned_tool_is_labelled_with_its_name() -> None:
    assert label("c.hydra") == "THC Hydra (c.hydra)"
    assert label("c.nmap") == "c.nmap"


def test_the_planned_tools_are_listed(admin: TestClient) -> None:
    listed = {one["id"]: one for one in admin.get("/api/tools/planned").json()}
    assert set(listed) == set(PLANNED)
    assert listed["c.hydra"]["name"] == "THC Hydra"
    assert listed["c.hydra"]["reason"] == NOT_SHIPPED
