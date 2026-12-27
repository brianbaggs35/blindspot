"""Agent Studio over the API: what an agent is programmed with, where each value comes from, what
an administrator may change (only ways to narrow it), versions, rollback and the dry run."""

import uuid
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from tests.agents_helpers import HEADERS_TEST, SCAN_TEST
from tests.conftest import add_account, another_browser
from tests.pentest_helpers import make
from tests.test_agents_llm import configure

from app.agents.prompts import BUILTIN
from app.db.events import connection_string

ROOT = "/api/agents/studio"
CATEGORY = "WSTG-CONF"
TEST_CONFIG = f"{ROOT}/config/test/{HEADERS_TEST}"
CATEGORY_CONFIG = f"{ROOT}/config/category/{CATEGORY}"
ALL_CONFIG = f"{ROOT}/config/all/*"
QUERY = {"methodology": "wstg"}


def trail(database_url: str, action: str) -> list[dict[str, Any]]:
    with psycopg.connect(connection_string(database_url)) as connection:
        rows = connection.execute(
            "SELECT outcome, detail FROM audit_event WHERE action = %s ORDER BY id", (action,)
        ).fetchall()
    return [{"outcome": outcome, "detail": detail} for outcome, detail in rows]


def put(admin: TestClient, url: str, config: dict[str, Any], note: str = "") -> Any:
    return admin.put(url, params=QUERY, json={"config": config, "note": note})


def agent(admin: TestClient, **query: Any) -> dict[str, Any]:
    answer = admin.get(f"{ROOT}/agent", params={"kind": "test", "ref": HEADERS_TEST} | query)
    assert answer.status_code == 200, answer.text
    return answer.json()


def field(found: dict[str, Any], name: str) -> dict[str, Any]:
    return next(one for one in found["effective"] if one["name"] == name)


def test_a_test_agent_shows_everything_it_is_programmed_with(admin: TestClient) -> None:
    found = agent(admin, methodology="wstg")
    assert (found["kind"], found["id"], found["category"]) == ("test", HEADERS_TEST, CATEGORY)
    assert found["model_driven"] is True
    assert found["playbook"]["instructions"]
    assert found["playbook"]["evidence"]
    assert [(one["agent"], one["version"]) for one in found["prompts"]] == [
        ("test-agent", 0),
        ("verifier", 0),
    ]
    assert found["prompts"][0]["text"] == BUILTIN["test-agent"]
    headers = next(one for one in found["tools"] if one["id"] == "b.headers")
    assert (headers["risk"], headers["approval"], headers["allowed"], headers["installed"]) == (
        "passive",
        "Runs on its own",
        True,
        True,
    )
    assert headers["takes_targets"] is True
    assert headers["reads_source"] is False
    tls = next(one for one in found["tools"] if one["id"] == "b.tls")
    assert (tls["risk"], tls["approval"], tls["installed"]) == (
        "active",
        "Asks a person first",
        True,
    )
    lockout = agent(admin, methodology="wstg", ref="WSTG-ATHN-02")
    missing = next(one for one in lockout["tools"] if not one["installed"])
    assert (missing["id"], missing["approval"], missing["allowed"]) == (
        "c.hydra",
        "Not installed",
        False,
    )
    assert missing["name"] == "THC Hydra"
    assert "not in Blindspot's image" in missing["explain"]
    assert found["model"] == {"provider": None, "model": None, "source": "none"}
    assert [one["name"] for one in found["effective"]][:2] == ["tools", "steps_per_test"]
    assert field(found, "steps_per_test") == {
        "name": "steps_per_test",
        "label": "Steps for the test",
        "value": 12,
        "source": "defaults",
    }
    assert {one["level"] for one in found["layers"]} == {"all", "category", "test"}
    assert all(one["version"] is None for one in found["layers"])
    assert found["memory"]["reads"]
    assert found["memory"]["writes"]
    assert {"ToolRequest", "ReadRequest", "Finish"} <= set(found["output_schema"]["$defs"])


def test_the_model_a_test_agent_uses_is_the_one_set_for_the_role(admin: TestClient) -> None:
    configure(admin)
    found = agent(admin, methodology="wstg")
    assert found["model"] == {"provider": "OpenAI", "model": "gpt-6-luna", "source": "role"}


def test_the_commander_and_a_category_agent_are_code_with_nothing_to_edit(
    admin: TestClient,
) -> None:
    commander = admin.get(f"{ROOT}/agent", params={"kind": "commander"})
    assert commander.status_code == 200, commander.text
    assert commander.json()["model_driven"] is False
    assert commander.json()["prompts"] == []
    assert "not a model" in commander.json()["about"]
    category = admin.get(
        f"{ROOT}/agent", params={"kind": "category", "ref": CATEGORY, "methodology": "wstg"}
    )
    assert (category.json()["name"], category.json()["model_driven"]) == (
        "Configuration and Deployment Management",
        False,
    )
    made = make(admin)
    pinned = admin.get(
        f"{ROOT}/agent", params={"kind": "category", "ref": CATEGORY, "pentest": made["id"]}
    )
    assert pinned.json()["id"] == CATEGORY


@pytest.mark.parametrize(
    ("query", "status"),
    [
        ({"kind": "test", "ref": "WSTG-NOPE-01"}, 404),
        ({"kind": "test", "ref": "WSTG-NOPE-01", "methodology": "wstg"}, 404),
        ({"kind": "category", "ref": "WSTG-NOPE", "methodology": "wstg"}, 404),
        ({"kind": "test", "ref": HEADERS_TEST, "methodology": "nope-nothing"}, 404),
        ({"kind": "test", "ref": HEADERS_TEST, "pentest": str(uuid.uuid4())}, 404),
        ({"kind": "robot"}, 422),
    ],
)
def test_an_agent_that_is_not_there_is_not_found(
    admin: TestClient, query: dict[str, Any], status: int
) -> None:
    assert admin.get(f"{ROOT}/agent", params=query).status_code == status


def test_a_setting_is_saved_as_a_version_and_the_effective_value_says_where_it_came_from(
    admin: TestClient, database_url: str
) -> None:
    empty = admin.get(TEST_CONFIG, params=QUERY).json()
    assert (empty["active"], empty["config"], empty["versions"]) == (None, {}, [])
    assert empty["label"] == "The test: HTTP Strict Transport Security"
    assert "b.headers" in empty["parent_tools"]

    saved = put(admin, TEST_CONFIG, {"steps_per_test": 5, "tools": ["b.headers"]}, "Quieter")
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert (body["active"], body["config"]) == (1, {"steps_per_test": 5, "tools": ["b.headers"]})
    [one] = body["versions"]
    assert (one["note"], one["created_by"], one["active"]) == ("Quieter", "admin", True)

    found = agent(admin, methodology="wstg")
    assert field(found, "steps_per_test")["value"] == 5
    assert field(found, "steps_per_test")["source"] == "test"
    assert field(found, "tools")["value"] == ["b.headers"]
    assert next(one for one in found["layers"] if one["level"] == "test")["version"] == 1
    assert [one["id"] for one in found["tools"] if one["allowed"]] == ["b.headers"]

    [entry] = trail(database_url, "agent.config.save")
    assert entry["outcome"] == "success"
    assert entry["detail"]["version"] == 1
    assert {change["field"] for change in entry["detail"]["changes"]} == {"steps_per_test", "tools"}


def test_every_save_is_a_new_version_and_the_newest_is_in_force(admin: TestClient) -> None:
    put(admin, TEST_CONFIG, {"steps_per_test": 5})
    second = put(admin, TEST_CONFIG, {"steps_per_test": 3, "prompt_addition": "Be gentle."})
    assert second.json()["active"] == 2
    assert [(one["version"], one["active"]) for one in second.json()["versions"]] == [
        (2, True),
        (1, False),
    ]
    cleared = put(admin, TEST_CONFIG, {}, "Back to normal")
    assert (cleared.json()["active"], cleared.json()["config"]) == (3, {})
    assert field(agent(admin, methodology="wstg"), "steps_per_test")["source"] == "defaults"


def test_the_levels_combine_and_a_pentest_can_narrow_its_own_agents(admin: TestClient) -> None:
    made = make(admin)
    assert (
        put(admin, ALL_CONFIG, {"steps_per_test": 9, "prompt_addition": "Be calm."}).status_code
        == 200
    )
    assert put(admin, CATEGORY_CONFIG, {"steps_per_test": 7}).status_code == 200
    assert put(admin, TEST_CONFIG, {"prompt_addition": "Cite steps."}).status_code == 200
    mine = f"{ROOT}/config/pentest/{made['id']}"
    assert (
        put(
            admin, mine, {"require_approval": True, "prompt_addition": "Client is nervous."}
        ).status_code
        == 200
    )
    found = agent(admin, methodology="wstg", pentest=made["id"])
    assert (field(found, "steps_per_test")["value"], field(found, "steps_per_test")["source"]) == (
        7,
        "category",
    )
    assert (
        field(found, "require_approval")["value"],
        field(found, "require_approval")["source"],
    ) == (True, "pentest")
    assert [(one["source"], one["text"]) for one in found["prompt_parts"]] == [
        ("all", "Be calm."),
        ("test", "Cite steps."),
        ("pentest", "Client is nervous."),
    ]
    assert {one["level"] for one in found["layers"]} == {"all", "category", "test", "pentest"}
    assert all(
        tool["approval"] == "Asks a person first" for tool in found["tools"] if tool["installed"]
    )
    without = agent(admin, methodology="wstg")
    assert field(without, "require_approval")["value"] is False


def test_a_viewer_can_read_but_not_change_anything(admin: TestClient) -> None:
    add_account(admin, "vic")
    viewer = another_browser(admin, "vic")
    assert viewer.get(TEST_CONFIG, params=QUERY).status_code == 200
    assert viewer.get(f"{ROOT}/agent", params={"kind": "commander"}).status_code == 200
    body = {"config": {"steps_per_test": 2}}
    assert viewer.put(TEST_CONFIG, params=QUERY, json=body).status_code == 403
    assert viewer.post(f"{TEST_CONFIG}/preview", params=QUERY, json=body).status_code == 403
    assert (
        viewer.post(f"{TEST_CONFIG}/rollback", params=QUERY, json={"version": 1}).status_code == 403
    )


@pytest.mark.parametrize(
    ("config", "field_name"),
    [
        ({"tools": ["c.nmap"]}, "tools"),  # not in this test's playbook
        ({"steps_per_test": 13}, "steps_per_test"),  # more than the caps new missions start with
        ({"tokens_per_test": 120_001}, "tokens_per_test"),
        ({"seconds_per_test": 901}, "seconds_per_test"),
    ],
)
def test_a_setting_that_would_widen_an_agent_is_refused_and_logged(
    admin: TestClient, database_url: str, config: dict[str, Any], field_name: str
) -> None:
    answer = put(admin, TEST_CONFIG, config)
    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "would_widen"
    assert answer.json()["problems"][0]["field"] == field_name
    assert admin.get(TEST_CONFIG, params=QUERY).json()["active"] is None
    [entry] = trail(database_url, "agent.config.refused")
    assert entry["outcome"] == "failure"
    assert entry["detail"]["attempt"] == "save"
    assert entry["detail"]["problems"][0]["code"] == "would_widen"


@pytest.mark.parametrize(
    "config",
    [{"scope": ["*"]}, {"kill_switch": False}, {"policy": "allow"}, {"max_risk": "intrusive"}],
)
def test_the_scope_the_policy_and_the_kill_switch_are_not_settings_and_asking_is_logged(
    admin: TestClient, database_url: str, config: dict[str, Any]
) -> None:
    answer = put(admin, TEST_CONFIG, config)
    assert answer.status_code == 403
    assert answer.json()["code"] == "would_widen"
    assert "can only narrow" in answer.json()["problems"][0]["message"]
    assert len(trail(database_url, "agent.config.refused")) == 1


def test_a_lower_level_cannot_widen_what_a_higher_level_narrowed(admin: TestClient) -> None:
    assert put(admin, ALL_CONFIG, {"steps_per_test": 6}).status_code == 200
    assert put(admin, CATEGORY_CONFIG, {"steps_per_test": 7}).status_code == 403
    assert put(admin, CATEGORY_CONFIG, {"steps_per_test": 6}).status_code == 200
    assert put(admin, CATEGORY_CONFIG, {"tools": ["b.headers", "c.nmap"]}).status_code == 200
    assert put(admin, TEST_CONFIG, {"tools": ["c.nmap"]}).status_code == 403
    assert put(admin, f"{ROOT}/config/test/{SCAN_TEST}", {"tools": ["c.nmap"]}).status_code == 200


@pytest.mark.parametrize(
    ("config", "code"),
    [
        ({"colour": "red"}, "unknown_setting"),
        ({"steps_per_test": 0}, "bad_value"),
        ({"require_approval": False}, "bad_value"),
        ({"tools": ["c.nothing"]}, "unknown_tool"),
        ({"model_ref": str(uuid.uuid4())}, "unknown_model"),
        ([1, 2], "validation_failed"),
    ],
)
def test_a_setting_that_does_not_fit_is_refused_with_why(
    admin: TestClient, database_url: str, config: Any, code: str
) -> None:
    answer = put(admin, TEST_CONFIG, config)
    assert answer.status_code == 422
    assert answer.json()["code"] == code
    expected = 0 if code == "validation_failed" else 1
    assert len(trail(database_url, "agent.config.refused")) == expected


def test_a_chosen_model_that_is_switched_off_later_falls_back_to_the_roles(
    admin: TestClient,
) -> None:
    provider = configure(admin)
    spare = admin.post(f"/api/providers/{provider['id']}/models", json={"model_id": "gpt-6-spare"})
    assert spare.status_code == 201, spare.text
    chosen = spare.json()["id"]
    assert put(admin, TEST_CONFIG, {"model_ref": chosen}).status_code == 200
    assert agent(admin, methodology="wstg")["model"]["model"] == "gpt-6-spare"
    off = admin.patch(f"/api/providers/{provider['id']}/models/{chosen}", json={"enabled": False})
    assert off.status_code == 200, off.text
    found = agent(admin, methodology="wstg")
    assert found["model"] == {"provider": "OpenAI", "model": "gpt-6-luna", "source": "role"}


def test_a_model_must_be_one_that_is_switched_on(admin: TestClient) -> None:
    provider = configure(admin)
    models = admin.get(f"/api/providers/{provider['id']}/models").json()
    chosen = models[0]["id"]
    saved = put(admin, TEST_CONFIG, {"model_ref": chosen, "temperature": 0.2})
    assert saved.status_code == 200, saved.text
    found = agent(admin, methodology="wstg")
    assert found["model"] == {"provider": "OpenAI", "model": "gpt-6-luna", "source": "test"}
    assert field(found, "temperature")["value"] == 0.2
    assert field(found, "model_ref")["value"] == chosen


def test_a_preview_shows_the_change_and_the_refusal_without_saving(admin: TestClient) -> None:
    put(admin, TEST_CONFIG, {"steps_per_test": 5})
    good = admin.post(
        f"{TEST_CONFIG}/preview",
        params=QUERY,
        json={"config": {"steps_per_test": 3, "temperature": 0.1}},
    )
    assert good.json() == {
        "allowed": True,
        "problems": [],
        "changes": [
            {"field": "steps_per_test", "before": 5, "after": 3},
            {"field": "temperature", "before": None, "after": 0.1},
        ],
    }
    bad = admin.post(
        f"{TEST_CONFIG}/preview", params=QUERY, json={"config": {"steps_per_test": 50}}
    )
    assert bad.json()["allowed"] is False
    assert bad.json()["problems"][0]["code"] == "would_widen"
    assert bad.json()["changes"] == [{"field": "steps_per_test", "before": 5, "after": 50}]
    nonsense = admin.post(f"{TEST_CONFIG}/preview", params=QUERY, json={"config": {"colour": 1}})
    assert nonsense.json()["allowed"] is False
    assert admin.get(TEST_CONFIG, params=QUERY).json()["active"] == 1


def test_versions_can_be_compared_and_rolled_back(admin: TestClient, database_url: str) -> None:
    put(admin, TEST_CONFIG, {"steps_per_test": 5})
    put(admin, TEST_CONFIG, {"steps_per_test": 3, "tools": ["b.headers"]})
    changes = admin.get(f"{TEST_CONFIG}/compare", params=QUERY | {"older": 1, "newer": 2}).json()
    assert changes == [
        {"field": "tools", "before": None, "after": ["b.headers"]},
        {"field": "steps_per_test", "before": 5, "after": 3},
    ] or {one["field"] for one in changes} == {"tools", "steps_per_test"}
    from_nothing = admin.get(
        f"{TEST_CONFIG}/compare", params=QUERY | {"older": 0, "newer": 1}
    ).json()
    assert from_nothing == [{"field": "steps_per_test", "before": None, "after": 5}]
    assert (
        admin.get(f"{TEST_CONFIG}/compare", params=QUERY | {"older": 1, "newer": 9}).status_code
        == 404
    )

    back = admin.post(f"{TEST_CONFIG}/rollback", params=QUERY, json={"version": 1})
    assert back.status_code == 200, back.text
    body = back.json()
    assert (body["active"], body["config"]) == (3, {"steps_per_test": 5})
    newest = body["versions"][0]
    assert (newest["rolled_back_from"], newest["note"]) == (1, "Rolled back to version 1")
    assert [one["version"] for one in body["versions"]] == [3, 2, 1]  # nothing was removed
    assert field(agent(admin, methodology="wstg"), "steps_per_test")["value"] == 5
    [entry] = trail(database_url, "agent.config.rollback")
    assert entry["detail"]["rolled_back_from"] == 1
    assert (
        admin.post(f"{TEST_CONFIG}/rollback", params=QUERY, json={"version": 9}).status_code == 404
    )


def test_a_rollback_to_something_that_would_now_widen_is_refused_and_logged(
    admin: TestClient, database_url: str
) -> None:
    put(admin, CATEGORY_CONFIG, {"steps_per_test": 10})
    put(admin, ALL_CONFIG, {"steps_per_test": 4})
    answer = admin.post(f"{CATEGORY_CONFIG}/rollback", params=QUERY, json={"version": 1})
    assert answer.status_code == 403
    [entry] = trail(database_url, "agent.config.refused")
    assert entry["detail"]["attempt"] == "rollback"
    assert admin.get(CATEGORY_CONFIG, params=QUERY).json()["active"] == 1


@pytest.mark.parametrize(
    ("url", "status"),
    [
        (f"{ROOT}/config/robot/x", 404),
        (f"{ROOT}/config/all/other", 422),
        (f"{ROOT}/config/pentest/not-a-uuid", 422),
        (f"{ROOT}/config/pentest/{uuid.uuid4()}", 404),
        (f"{ROOT}/config/category/WSTG-NOPE", 404),
        (f"{ROOT}/config/test/WSTG-NOPE-01", 404),
        (f"{ROOT}/config/test/bad_key!", 422),
    ],
)
def test_a_target_that_is_not_there_is_refused(admin: TestClient, url: str, status: int) -> None:
    assert admin.get(url, params=QUERY).status_code == status


def test_a_test_or_category_needs_its_methodology_named(admin: TestClient) -> None:
    answer = admin.get(TEST_CONFIG)
    assert (answer.status_code, answer.json()["code"]) == (422, "methodology_needed")


def test_the_dry_run_is_the_first_request_with_every_setting_in_it_and_asks_no_provider(
    admin: TestClient,
) -> None:
    configure(admin)
    made = make(admin)
    put(
        admin,
        TEST_CONFIG,
        {"prompt_addition": "Tell the client first.", "temperature": 0.3, "steps_per_test": 4},
    )
    answer = admin.post(f"{ROOT}/dry-run", json={"pentest_id": made["id"], "test_id": HEADERS_TEST})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["system_prompt"] == BUILTIN["test-agent"]
    assert body["system_prompt_version"] == 0
    request = body["first_request"]
    assert "Engagement: Shop, autumn (grey-box). Maximum risk: active." in request
    assert f"Test {HEADERS_TEST}:" in request
    assert "Tell the client first." in request
    assert "You have 4 steps left for this test." in request
    assert "b.headers:" in request
    assert body["tools"] == ["b.headers", "b.tls"]
    assert (body["temperature"], body["steps_left"]) == (0.3, 4)
    assert body["model"]["model"] == "gpt-6-luna"
    assert "first request of a fresh mission" in body["note"]


def test_the_dry_run_needs_a_pentest_and_a_test_that_are_there(admin: TestClient) -> None:
    made = make(admin)
    missing = admin.post(
        f"{ROOT}/dry-run", json={"pentest_id": made["id"], "test_id": "WSTG-NOPE-01"}
    )
    assert missing.status_code == 404
    other = admin.post(
        f"{ROOT}/dry-run", json={"pentest_id": str(uuid.uuid4()), "test_id": HEADERS_TEST}
    )
    assert other.status_code == 404
    assert (
        admin.post(
            f"{ROOT}/dry-run", json={"pentest_id": made["id"], "test_id": "nope"}
        ).status_code
        == 422
    )
