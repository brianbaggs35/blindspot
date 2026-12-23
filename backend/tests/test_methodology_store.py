"""Spec rules, the diff between two snapshots and the pieces the store builds on."""

import copy
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError
from tests.methodology_helpers import PLAYBOOK

from app.methodology.build import Draft, PackError, ToolsFile, assemble, describe, parse
from app.methodology.defaults import GENERIC, generated_playbook, template_for
from app.methodology.diff import CategoryChange, TestDiff, Value, diff_specs, is_older
from app.methodology.packs import bundled
from app.methodology.spec import MethodologySpec, Playbook, RiskClass, hash_of, slug
from app.methodology.store import with_overrides


def wstg() -> MethodologySpec:
    return bundled()[0]


def edited(spec: MethodologySpec, change: Callable[[dict[str, Any]], None]) -> MethodologySpec:
    document = copy.deepcopy(spec.model_dump(mode="json"))
    change(document)
    return MethodologySpec.model_validate(document)


def test_a_playbook_needs_tools_or_manual_review() -> None:
    with pytest.raises(ValidationError, match="list the tools to use"):
        Playbook.model_validate(PLAYBOOK | {"tools": []})
    assert Playbook.model_validate(PLAYBOOK | {"tools": [], "manual_review": True}).manual_review


def test_a_playbook_needs_evidence_and_refuses_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        Playbook.model_validate(PLAYBOOK | {"evidence": []})
    with pytest.raises(ValidationError, match="Extra inputs"):
        Playbook.model_validate(PLAYBOOK | {"colour": "red"})


def test_the_hash_ignores_key_order_and_changes_with_content() -> None:
    assert hash_of({"a": 1, "b": 2}) == hash_of({"b": 2, "a": 1})
    assert hash_of({"a": 1}) != hash_of({"a": 2})

    def rename(document: dict[str, Any]) -> None:
        document["categories"][0]["tests"][0]["name"] = "Renamed"

    changed = edited(wstg(), rename)
    assert changed.content_hash() != wstg().content_hash()


def test_slug_makes_a_tag_from_a_title() -> None:
    assert slug("Configuration and Deployment Management") == "configuration-and-deployment-man"
    assert slug("!!!") == "other"
    assert slug("Client-side") == "client-side"


def changes_of(item: TestDiff | CategoryChange) -> dict[str, tuple[Value, Value]]:
    return {one.field: (one.before, one.after) for one in item.changes}


def test_a_diff_of_a_methodology_with_itself_is_empty() -> None:
    assert diff_specs(wstg(), wstg()).is_empty


def test_a_diff_gives_the_value_before_and_after_of_everything_that_differs() -> None:
    def change(document: dict[str, Any]) -> None:
        tests = document["categories"][0]["tests"]
        tests[1]["objectives"] = ["A different objective"]
        tests[2]["playbook"]["summary"] = "A different summary"
        tests[2]["playbook"]["tools"] = ["b.http"]
        tests[2]["playbook"]["manual_review"] = True
        document["categories"][0]["name"] = "Recon"
        document["license"] = "Another"

    diff = diff_specs(wstg(), edited(wstg(), change))
    old = wstg().categories[0].tests
    changed = {item.id: changes_of(item) for item in diff.changed}

    assert changed["WSTG-INFO-02"] == {"objectives": (old[1].objectives, ["A different objective"])}
    assert changed["WSTG-INFO-03"] == {
        "playbook.summary": (old[2].playbook.summary, "A different summary"),
        "playbook.tools": (old[2].playbook.tools, ["b.http"]),
        "playbook.manual_review": ("No", "Yes"),
    }
    assert [(item.id, changes_of(item)) for item in diff.categories_changed] == [
        ("WSTG-INFO", {"name": ("Information Gathering", "Recon")})
    ]
    assert [(one.field, one.after) for one in diff.details] == [("license", "Another")]
    assert (diff.added, diff.removed, diff.category_order, diff.test_order) == ([], [], None, [])


def test_a_diff_lists_what_is_added_and_removed_with_all_it_says() -> None:
    def change(document: dict[str, Any]) -> None:
        tests = document["categories"][0]["tests"]
        tests.pop(0)
        added = copy.deepcopy(tests[2])
        added["id"] = "WSTG-INFO-10"
        tests.append(added)
        document["categories"].pop()
        document["categories"].append(
            {"id": "WSTG-NEW", "name": "New", "tests": [{**added, "id": "WSTG-NEW-01"}]}
        )

    diff = diff_specs(wstg(), edited(wstg(), change))
    first = wstg().categories[0].tests[0]

    assert diff.removed[0].id == "WSTG-INFO-01"
    assert diff.removed[0].category == "WSTG-INFO"
    gone = changes_of(diff.removed[0])
    assert gone["name"] == (first.name, None)
    assert gone["playbook.instructions"] == (first.playbook.instructions, None)
    assert [item.id for item in diff.added] == ["WSTG-INFO-10", "WSTG-NEW-01"]
    assert changes_of(diff.added[1])["playbook.summary"][0] is None
    assert "requires" not in changes_of(diff.added[1]), "nothing to show for an empty value"
    assert [(one.id, one.tests) for one in diff.categories_added] == [("WSTG-NEW", 1)]
    assert [one.id for one in diff.categories_removed] == ["WSTG-WASM"]
    assert not diff.is_empty


def test_a_diff_shows_a_change_of_order() -> None:
    def change(document: dict[str, Any]) -> None:
        document["categories"][0]["tests"].reverse()
        document["categories"][0], document["categories"][1] = (
            document["categories"][1],
            document["categories"][0],
        )

    diff = diff_specs(wstg(), edited(wstg(), change))
    info = [test.id for test in wstg().categories[0].tests]

    assert diff.category_order is not None
    assert diff.category_order.after == [
        "WSTG-CONF",
        "WSTG-INFO",
        *[category.id for category in wstg().categories[2:]],
    ]
    assert [(one.field, one.before, one.after) for one in diff.test_order] == [
        ("WSTG-INFO", info, info[::-1])
    ]
    assert diff.changed == []


@pytest.mark.parametrize(
    ("candidate", "current", "older"),
    [
        ("snapshot 2026-01-01", "snapshot 2026-02-01", True),
        ("snapshot 2026-02-01", "snapshot 2026-02-01", False),
        ("1.0", "snapshot 2026-02-01", False),
        ("snapshot 2026-01-01", "snapshot later", False),
    ],
)
def test_only_dated_labels_can_be_older(candidate: str, current: str, older: bool) -> None:
    assert is_older(candidate, current) is older


def test_overrides_replace_a_playbook_and_leave_the_stored_snapshot_alone() -> None:
    spec = wstg()
    custom = Playbook.model_validate(PLAYBOOK)
    merged = with_overrides(spec, {"WSTG-INFO-01": custom, "WSTG-GONE-01": custom})
    found = merged.find("WSTG-INFO-01")
    original = spec.find("WSTG-INFO-01")
    assert found is not None
    assert original is not None
    assert found[1].playbook == custom
    assert found[1].playbook_source == "custom"
    assert original[1].playbook_source == "generated"
    assert merged.content_hash() != spec.content_hash()


def test_the_default_for_a_category_nobody_wrote_a_template_for_is_generic() -> None:
    assert template_for("WSTG-INJT").focus.startswith("whether input")
    assert template_for("OTHER-THING") is GENERIC
    playbook = generated_playbook(
        category_id="OTHER-THING",
        test_name="A test",
        objectives=[],
        tools=["b.http"],
        manual_review=False,
        risk_class=RiskClass.INTRUSIVE,
        approach=None,
    )
    assert "Establish whether it is present." in playbook.instructions
    assert playbook.intrusive_steps
    assert "Suggested approach" not in playbook.instructions


def test_an_approach_is_added_to_the_instructions_without_a_double_stop() -> None:
    playbook = generated_playbook(
        category_id="WSTG-INFO",
        test_name="A test",
        objectives=["Find it"],
        tools=[],
        manual_review=True,
        risk_class=RiskClass.SAFE,
        approach="Look closely.",
    )
    assert "Suggested approach: Look closely.\n" in playbook.instructions
    assert "judgement work" in playbook.instructions
    assert not playbook.active_steps


def test_errors_say_where_the_problem_is() -> None:
    with pytest.raises(PackError, match=r"tests.WSTG-X-01.tools.0"):
        parse(ToolsFile, {"tests": {"WSTG-X-01": {"tools": ["NotATool"]}}}, "tools.yaml")
    with pytest.raises(ValidationError) as raised:
        MethodologySpec.model_validate({})
    assert "id: Field required" in describe(raised.value)


def test_assembling_a_draft_that_builds_an_invalid_spec_is_a_pack_error() -> None:
    draft = Draft.model_validate(
        {
            "id": "tiny",
            "name": "Tiny",
            "version": "1",
            "source_url": "https://example.com/",
            "license": "MIT",
            "categories": [
                {"id": "TINY-A", "name": "A", "tests": [{"id": "TINY-A-01", "name": "x"}]}
            ],
        }
    )
    tools = ToolsFile.model_validate({"tests": {"TINY-A-01": {"tools": ["b.http"] * 21}}})
    with pytest.raises(PackError, match="The methodology is not valid"):
        assemble(draft, tools, {})


def test_a_stored_methodology_with_a_repeated_id_is_not_accepted() -> None:
    def repeat(document: dict[str, Any]) -> None:
        document["categories"][0]["tests"][1]["id"] = "WSTG-INFO-01"

    spec = wstg()
    with pytest.raises(ValidationError, match="WSTG-INFO-01 appears twice"):
        edited(spec, repeat)


def test_a_replaced_playbook_can_raise_a_tests_risk_and_never_lowers_it() -> None:
    spec = wstg()
    calm = Playbook.model_validate(PLAYBOOK)
    pushy = Playbook.model_validate(PLAYBOOK | {"intrusive_steps": ["Change a record"]})
    safe = next(test for test in spec.tests() if test.risk_class is RiskClass.SAFE)
    loud = next(test for test in spec.tests() if test.risk_class is RiskClass.INTRUSIVE)

    merged = with_overrides(spec, {safe.id: pushy, loud.id: calm})

    raised, kept = merged.find(safe.id), merged.find(loud.id)
    assert raised is not None
    assert raised[1].risk_class is RiskClass.INTRUSIVE
    assert kept is not None
    assert kept[1].risk_class is RiskClass.INTRUSIVE
