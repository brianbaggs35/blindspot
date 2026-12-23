"""One audit event in full, and that every action the app records has words for it on screen."""

import ast
import re
import uuid
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from tests.conftest import add_account
from tests.methodology_helpers import PLAYBOOK

from app.auth.audit_target import target_name
from app.db.models import AiModel, AiProvider, Finding, Passkey, Pentest, Report, User

ROOT = Path(__file__).parent.parent
LABELS = ROOT.parent / "frontend" / "src" / "audit.ts"


def event(admin: TestClient, action: str) -> dict[str, object]:
    found = admin.get("/api/audit", params={"action": action}).json()["items"][0]
    detail = admin.get(f"/api/audit/{found['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()


def test_an_event_says_who_and_what_by_their_names_now(admin: TestClient) -> None:
    user_id = add_account(admin, "vera", "viewer")
    shown = event(admin, "user.create")

    assert (shown["target_type"], shown["target_name"]) == ("user", "vera")
    assert shown["actor_role"] == "admin"
    assert shown["detail"] == {"username": "vera", "role": "viewer"}

    assert admin.delete(f"/api/users/{user_id}").status_code == 204
    assert event(admin, "user.create")["target_name"] is None


def test_an_event_about_a_methodology_names_it(admin: TestClient) -> None:
    admin.put("/api/methodologies/wstg/tests/WSTG-INFO-01/playbook", json=PLAYBOOK)
    shown = event(admin, "methodology.playbook.change")
    assert shown["target_name"] == "OWASP Web Security Testing Guide"


def test_an_event_that_is_not_there_is_not_found(admin: TestClient) -> None:
    answer = admin.get(f"/api/audit/{uuid.uuid4()}")
    assert (answer.status_code, answer.json()["code"]) == (404, "not_found")


class OneRow:
    """Stands in for the session: it holds one row, or none, whatever is asked for."""

    def __init__(self, row: object) -> None:
        self.row = row
        self.asked: list[tuple[object, object]] = []

    async def get(self, model: object, key: object) -> object:
        self.asked.append((model, key))
        return self.row


@pytest.mark.parametrize(
    ("kind", "row"),
    [
        ("user", User(username="Shop")),
        ("pentest", Pentest(name="Shop")),
        ("provider", AiProvider(name="Shop")),
        ("model", AiModel(model_id="Shop")),
        ("finding", Finding(title="Shop")),
        ("report", Report(title="Shop")),
        ("passkey", Passkey(name="Shop")),
    ],
)
async def test_each_kind_of_target_is_named_by_its_own_row(kind: str, row: object) -> None:
    key = uuid.uuid4()
    session = OneRow(row)
    assert await target_name(cast("AsyncSession", session), kind, str(key)) == "Shop"
    assert session.asked == [(type(row), key)]


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        (None, "x"),
        ("user", None),
        ("certificate", "x"),
        ("user", "not-an-id"),
        ("user", str(uuid.uuid4())),
        ("methodology", "gone"),
    ],
)
async def test_a_target_that_cannot_be_named_has_no_name(kind: str | None, key: str | None) -> None:
    assert await target_name(cast("AsyncSession", OneRow(None)), kind, key) is None


async def test_a_tool_is_named_from_the_registry(admin: TestClient, database_url: str) -> None:
    engine = create_async_engine(database_url)
    async with AsyncSession(engine) as session:
        assert await target_name(session, "tool", "c.nmap") == "Nmap"
        assert await target_name(session, "tool", "c.nothing") is None
    await engine.dispose()


def recorded_actions() -> set[str]:
    """Every action written out in a call that records an audit event."""
    found: set[str] = set()
    for path in (ROOT / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "attr", getattr(node.func, "id", "")) != "record":
                continue
            for argument in node.args:
                for part in ast.walk(argument):
                    if (
                        isinstance(part, ast.Constant)
                        and isinstance(part.value, str)
                        and re.fullmatch(r"[a-z]+(\.[a-z_]*[a-z])+", part.value)
                    ):
                        found.add(part.value)
    return found


@pytest.mark.parametrize("action", sorted(recorded_actions()))
def test_every_recorded_action_has_words(action: str) -> None:
    assert f'"{action}":' in LABELS.read_text()
