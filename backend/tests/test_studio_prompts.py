"""Every test agent of the bundled methodology can be shown in full: its prompt, its first request
and its tool list, with nothing left unfilled."""

import re
from typing import Any

from fastapi.testclient import TestClient
from tests.pentest_helpers import make

ROOT = "/api/agents/studio"
# What a template leaves behind when a value was not put in.
UNFILLED = re.compile(
    r"\{\{|\}\}|\{[A-Za-z_][A-Za-z0-9_.]*\}|\$\{|%\([a-z_]+\)s|\{\}"
    r"|(?m:: None$)|\(None\)|\[None[,\]]|\bTODO\b|<unfilled"
)
SECTIONS = (
    "Engagement:",
    "In scope:",
    "Objectives:",
    "Guidance:",
    "Safe steps:",
    "Active steps:",
    "Intrusive steps:",
    "Evidence to collect:",
    "It passes when:",
    "It is a finding when:",
    "Tools you may ask for (id: what it is for):",
    "What other agents learned",
    "Steps so far",
)


def every_test(admin: TestClient) -> list[dict[str, Any]]:
    tree = admin.get("/api/agents/overview", params={"methodology": "wstg"}).json()["commander"]
    return [test for category in tree["children"] for test in category["children"]]


def test_there_are_a_hundred_and_thirty_three_tests_to_show(admin: TestClient) -> None:
    assert len(every_test(admin)) == 133


def test_every_test_agent_has_a_complete_first_request_and_tool_list_with_nothing_unfilled(
    admin: TestClient,
) -> None:
    pentest = make(admin)
    problems: list[str] = []
    for test in every_test(admin):
        found = admin.get(
            f"{ROOT}/agent", params={"kind": "test", "ref": test["id"], "pentest": pentest["id"]}
        ).json()
        dry = admin.post(
            f"{ROOT}/dry-run", json={"pentest_id": pentest["id"], "test_id": test["id"]}
        ).json()
        request, system = dry["first_request"], dry["system_prompt"]
        where = test["id"]
        problems += [f"{where}: no {name}" for name in SECTIONS if name not in request]
        problems += [
            f"{where}: unfilled text {match.group(0)!r} in the request"
            for match in UNFILLED.finditer(request)
        ]
        problems += [
            f"{where}: unfilled text {match.group(0)!r} in the prompt"
            for match in UNFILLED.finditer(system)
        ]
        book = found["playbook"]
        problems += [
            f"{where}: no {name}"
            for name in ("instructions", "success", "failure")
            if not book[name].strip()
        ]
        problems += [f"{where}: no evidence listed" for _ in [0] if not book["evidence"]]
        problems += [f"{where}: no objectives" for _ in [0] if not book["objectives"]]
        # Every tool the playbook names is shown, installed or not, and says which.
        named = [one["id"] for one in found["tools"]]
        problems += [
            f"{where}: tool list differs from the playbook" for _ in [0] if named != test["tools"]
        ]
        listed = [one for one in found["tools"] if one["installed"] and one["allowed"]]
        problems += [
            f"{where}: the request lists {dry['tools']}, not {[one['id'] for one in listed]}"
            for _ in [0]
            if dry["tools"] != [one["id"] for one in listed]
        ]
        for one in found["tools"]:
            problems += [
                f"{where}: {one['id']} has no explanation"
                for _ in [0]
                if not one["explain"].strip()
            ]
            problems += [
                f"{where}: {one['id']} has no approval rule" for _ in [0] if not one["approval"]
            ]
        # A test with nothing installed to run says so in words, so the agent is not left guessing.
        says_none = "- no tool is available" in request
        problems += [
            f"{where}: the request does not say that no tool is available"
            for _ in [0]
            if bool(listed) == says_none
        ]
    assert problems == []


def test_the_request_names_the_pentest_and_its_scope(admin: TestClient) -> None:
    pentest = make(admin)
    request = admin.post(
        f"{ROOT}/dry-run", json={"pentest_id": pentest["id"], "test_id": "WSTG-CONF-06"}
    ).json()["first_request"]
    assert "Shop, autumn (grey-box)" in request
    assert re.search(r"shop\.example\.com", request, re.IGNORECASE) is not None
