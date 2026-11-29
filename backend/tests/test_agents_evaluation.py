"""Scoring a mission against an application whose weaknesses are known."""

import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from tests.agents_helpers import (
    HEADERS_TEST,
    Runner,
    ScriptedBrain,
    done,
    look,
    make_engine,
    running_pentest,
    start_mission,
)
from tests.conftest import add_account, another_browser

from app.agents.evaluation import TARGETS, Claim, score, target_named
from app.agents.ports import FindingIn
from app.tools.parsers.schema import Severity

ROOT = "/api/agents"
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions(admin: TestClient, database_url: str) -> AsyncIterator[Sessions]:
    engine = create_async_engine(database_url)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def test_every_target_lists_weaknesses_with_a_way_to_recognise_each() -> None:
    assert [one.id for one in TARGETS] == ["juice-shop", "dvwa", "webgoat", "crapi", "vampi"]
    for target in TARGETS:
        assert target.weaknesses
        assert 0 < target.min_recall <= 1
        assert 0 <= target.max_false_positive_rate < 1
        ids = [one.id for one in target.weaknesses]
        assert len(set(ids)) == len(ids)
        for weakness in target.weaknesses:
            assert weakness.tests or weakness.words, f"{target.id}/{weakness.id} cannot be found"
            assert all(word == word.lower() for word in weakness.words)
            assert all(test.startswith("WSTG-") for test in weakness.tests)
    assert target_named("nothing") is None


def test_a_finding_matches_by_the_test_it_cites_or_by_its_words() -> None:
    target = target_named("juice-shop")
    assert target is not None
    result = score(
        target,
        [
            Claim("Login can be bypassed", ("WSTG-INPV-05",)),
            Claim("Reflected XSS in the search box", ()),
            Claim("The server says it likes tea", ("WSTG-INFO-02",)),
        ],
    )
    found = {one.weakness: one.by for one in result.weaknesses if one.found}
    assert found == {
        "login-sqli": ["Login can be bypassed"],
        "search-xss": ["Reflected XSS in the search box"],
    }
    assert (result.findings, result.true_positives, result.false_positives) == (3, 2, 1)
    assert result.unmatched == ["The server says it likes tea"]
    assert (result.precision, result.recall, result.f1) == (0.667, 0.4, 0.5)
    assert result.false_positive_rate == 0.333
    assert result.passed is False  # recall 0.4 is under 0.6 and 0.333 is over 0.3


def test_a_run_that_finds_enough_and_invents_little_passes() -> None:
    target = target_named("juice-shop")
    assert target is not None
    claims = [
        Claim("SQL injection in login", ()),
        Claim("XSS", ()),
        Claim("Basket IDOR", ()),
    ]
    result = score(target, claims, tests_done=4, cost_usd=0.5)
    assert (result.recall, result.false_positive_rate, result.passed) == (0.6, 0.0, True)
    assert (result.tests_done, result.cost_usd, result.cost_per_test_usd) == (4, 0.5, 0.125)


def test_a_run_that_found_nothing_scores_zero_without_dividing_by_zero() -> None:
    target = target_named("vampi")
    assert target is not None
    result = score(target, [])
    assert (result.precision, result.recall, result.f1, result.false_positive_rate) == (0, 0, 0, 0)
    assert (result.cost_per_test_usd, result.passed) == (0.0, False)
    assert not any(one.found for one in result.weaknesses)


async def test_a_finished_mission_is_scored_from_its_confirmed_findings(
    admin: TestClient, sessions: Sessions
) -> None:
    claims = [
        FindingIn(
            title="Confidential files are open at /ftp", severity=Severity.MEDIUM, evidence=[1]
        ),
        FindingIn(title="The shop is too friendly", severity=Severity.MEDIUM, evidence=[1]),
        FindingIn(title="Low-key note", severity=Severity.LOW, evidence=[1]),  # never replayed
    ]
    brain = ScriptedBrain({HEADERS_TEST: [look(), done("finding", findings=claims)]})
    engine = make_engine(sessions, brain, Runner())
    mission_id = await start_mission(engine, sessions, running_pentest(admin))
    await engine.run(mission_id)
    found = admin.post(
        f"{ROOT}/evaluations", json={"mission_id": str(mission_id), "target": "juice-shop"}
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert (body["findings"], body["true_positives"], body["false_positives"]) == (2, 1, 1)
    assert body["unmatched"] == ["The shop is too friendly"]
    assert body["tests_done"] == 1
    assert body["passed"] is False


def test_the_targets_are_listed_and_an_unknown_one_or_mission_is_a_clear_error(
    admin: TestClient,
) -> None:
    listed = admin.get(f"{ROOT}/evaluation-targets").json()
    assert [one["id"] for one in listed][:2] == ["juice-shop", "dvwa"]
    assert "SQL injection in the login" in listed[0]["weaknesses"]
    assert listed[0]["min_recall"] == 0.6
    missing = {"mission_id": str(uuid.uuid4())}
    assert admin.post(f"{ROOT}/evaluations", json=missing | {"target": "x"}).status_code == 404
    unknown = admin.post(f"{ROOT}/evaluations", json=missing | {"target": "juice-shop"})
    assert unknown.json()["code"] == "unknown_mission"
    assert admin.post(f"{ROOT}/evaluations", json={"target": "dvwa"}).status_code == 422


def test_only_an_administrator_scores_a_mission(admin: TestClient) -> None:
    add_account(admin, "vic")
    viewer = another_browser(admin, "vic")
    assert viewer.get(f"{ROOT}/evaluation-targets").status_code == 200
    body = {"mission_id": str(uuid.uuid4()), "target": "dvwa"}
    assert viewer.post(f"{ROOT}/evaluations", json=body).status_code == 403
