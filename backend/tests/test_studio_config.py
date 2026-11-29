"""What an administrator may set for an agent (only ways to narrow it) and how levels combine."""

import uuid
from typing import Any

import pytest

from app.agents.budget import Budget
from app.studio.config import FIELDS, StudioConfig, diff_of, parse
from app.studio.effective import BUILT_IN, DEFAULTS, METHODOLOGY, Layers, resolve

TOOLS = ["b.headers", "c.nmap", "c.nuclei"]


def config(**values: Any) -> StudioConfig:
    return StudioConfig.model_validate(values)


@pytest.mark.parametrize(
    "name",
    ["scope", "in_scope", "out_of_scope", "scope_guard", "kill_switch", "policy", "max_risk"],
)
def test_a_name_that_stands_for_a_guard_is_an_attempt_to_widen_not_a_typo(name: str) -> None:
    found, problems = parse({name: ["https://anywhere.example"]})
    assert found is None
    [problem] = problems
    assert (problem.code, problem.field, problem.widens) == ("would_widen", name, True)
    assert "can only narrow" in problem.message


def test_a_name_that_is_not_a_setting_is_refused_by_name() -> None:
    found, problems = parse({"colour": "red", "mood": 1})
    assert found is None
    assert [(one.code, one.field) for one in problems] == [
        ("unknown_setting", "colour"),
        ("unknown_setting", "mood"),
    ]
    assert not any(one.widens for one in problems)


@pytest.mark.parametrize(
    ("raw", "where"),
    [
        ({"steps_per_test": 0}, "steps_per_test"),
        ({"steps_per_test": 201}, "steps_per_test"),
        ({"temperature": 1.5}, "temperature"),
        ({"require_approval": False}, "require_approval"),
        ({"tools": ["not a tool"]}, "tools.0"),
        ({"prompt_addition": "x" * 4001}, "prompt_addition"),
        ({"prompt_addition": "a\x00b"}, "prompt_addition"),
        ({"model_ref": "nope"}, "model_ref"),
    ],
)
def test_a_value_that_does_not_fit_is_refused_with_where(raw: dict[str, Any], where: str) -> None:
    found, problems = parse(raw)
    assert found is None
    assert [(one.code, one.field) for one in problems] == [("bad_value", where)]


@pytest.mark.parametrize("raw", [[], "x", 3, None])
def test_what_is_not_an_object_is_refused(raw: object) -> None:
    found, problems = parse(raw)
    assert found is None
    assert problems[0].code == "bad_config"


def test_a_setting_keeps_only_what_is_set() -> None:
    found, problems = parse({"steps_per_test": 5, "prompt_addition": "  Be careful.  "})
    assert problems == []
    assert found is not None
    assert found.stored() == {"steps_per_test": 5, "prompt_addition": "Be careful."}
    assert parse({})[0] == StudioConfig()
    assert StudioConfig().stored() == {}


def test_a_diff_lists_each_field_that_differs_and_nothing_else() -> None:
    before = {"steps_per_test": 8, "tools": ["b.headers"]}
    after = {"steps_per_test": 5, "tools": ["b.headers"], "temperature": 0.2}
    changes = diff_of(before, after)
    assert [one.record() for one in changes] == [
        {"field": "steps_per_test", "before": 8, "after": 5},
        {"field": "temperature", "before": None, "after": 0.2},
    ]
    assert diff_of(before, before) == []
    assert {one.field for one in diff_of({}, dict.fromkeys(FIELDS, 1))} == set(FIELDS)


def test_with_nothing_set_an_agent_has_what_the_methodology_and_the_defaults_give() -> None:
    got = resolve(TOOLS, Budget(), {})
    assert got.tools == TOOLS
    assert (got.steps_per_test, got.tokens_per_test, got.seconds_per_test) == (12, 120_000, 900)
    assert (got.require_approval, got.model_ref, got.temperature) == (False, None, None)
    assert got.prompt_addition == ""
    assert got.sources == {
        "tools": METHODOLOGY,
        "steps_per_test": DEFAULTS,
        "tokens_per_test": DEFAULTS,
        "seconds_per_test": DEFAULTS,
        "require_approval": BUILT_IN,
        "model_ref": BUILT_IN,
        "temperature": BUILT_IN,
        "prompt_addition": BUILT_IN,
    }


def test_each_level_narrows_what_the_level_above_left() -> None:
    layers: Layers = {
        "all": config(tools=["b.headers", "c.nmap"], steps_per_test=10, temperature=0.5),
        "category": config(tools=["c.nmap", "c.nuclei"], steps_per_test=6),
        "test": config(steps_per_test=8, require_approval=True),
    }
    got = resolve(TOOLS, Budget(), layers)
    assert got.tools == ["c.nmap"]  # only what every level allows
    assert got.sources["tools"] == "category"
    assert got.steps_per_test == 6  # a level cannot raise the cap the one above lowered
    assert got.sources["steps_per_test"] == "category"
    assert (got.require_approval, got.sources["require_approval"]) == (True, "test")
    assert (got.temperature, got.sources["temperature"]) == (0.5, "all")


def test_a_stored_value_wider_than_its_parent_is_cut_down_not_trusted() -> None:
    layers: Layers = {"all": config(steps_per_test=3), "test": config(steps_per_test=100)}
    got = resolve(TOOLS, Budget(), layers)
    assert (got.steps_per_test, got.sources["steps_per_test"]) == (3, "all")
    layers = {"all": config(tools=["c.nmap"]), "test": config(tools=["b.headers", "c.nmap"])}
    assert resolve(TOOLS, Budget(), layers).tools == ["c.nmap"]


def test_asking_a_person_stays_on_once_it_is_on() -> None:
    layers: Layers = {"all": config(require_approval=True), "test": config(require_approval=True)}
    got = resolve(TOOLS, Budget(), layers)
    assert (got.require_approval, got.sources["require_approval"]) == (True, "all")


def test_the_most_specific_model_and_temperature_win_and_instructions_add_up() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    layers: Layers = {
        "all": config(model_ref=first, temperature=0.9, prompt_addition="Be brief."),
        "pentest": config(model_ref=second, prompt_addition="Ask before anything noisy."),
    }
    got = resolve(TOOLS, Budget(), layers)
    assert (got.model_ref, got.sources["model_ref"]) == (second, "pentest")
    assert (got.temperature, got.sources["temperature"]) == (0.9, "all")
    assert got.prompt_parts == [("all", "Be brief."), ("pentest", "Ask before anything noisy.")]
    assert got.prompt_addition == "Be brief.\n\nAsk before anything noisy."
    assert got.sources["prompt_addition"] == "pentest"


def test_a_test_gets_the_caps_of_the_mission_with_its_own_in_place() -> None:
    got = resolve(TOOLS, Budget(steps=50), {"test": config(steps_per_test=4, seconds_per_test=60)})
    budget = got.budget(Budget(steps=50))
    assert (budget.steps, budget.steps_per_test, budget.seconds_per_test) == (50, 4, 60)
    assert budget.tokens_per_test == 120_000
