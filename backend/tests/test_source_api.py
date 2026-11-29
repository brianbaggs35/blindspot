"""The source-code routes: importing, what was imported, the lines around a finding, removing it,
and the consent that decides whether any of it goes to an AI provider."""

import io
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.agents_helpers import running_pentest
from tests.conftest import add_account, another_browser
from tests.pentest_helpers import actions, make

from app.config import get_settings
from app.source import routes as source_routes
from app.source.store import tree_for

# Put together here so that no scanner mistakes this file for a leak.
KEY = "AKIA" + "ABCDEFGHIJKLMNOP"


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("BLINDSPOT_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def archive(files: dict[str, str] | None = None) -> bytes:
    files = files or {
        "app/main.py": "import os\n\n\ndef run():\n    os.system('ls')\n",
        "app/keys.py": f'ID = "{KEY}"\n',
        "README.md": "# demo\n",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        for name, content in files.items():
            made.writestr(name, content)
    return buffer.getvalue()


def white_box(admin: TestClient) -> dict[str, Any]:
    return make(admin, box="white")


def put(admin: TestClient, made: dict[str, Any], data: bytes, name: str = "code.zip") -> Any:
    return admin.put(
        f"/api/pentests/{made['id']}/source",
        params={"filename": name},
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )


def test_source_code_is_imported_for_a_white_box_pentest_and_described(
    admin: TestClient, database_url: str, tmp_path: Path
) -> None:
    made = white_box(admin)
    assert admin.get(f"/api/pentests/{made['id']}/source").json() is None
    answer = put(admin, made, archive(), "my code (v2).zip")
    assert answer.status_code == 200, answer.text
    shown = answer.json()
    assert shown["filename"] == "my code _v2_.zip"
    assert (shown["file_count"], shown["skipped"]) == (3, 0)
    assert shown["languages"] == ["Python"]
    assert shown["ai_consent"] is None
    assert len(shown["sha256"]) == 64
    assert admin.get(f"/api/pentests/{made['id']}/source").json() == shown
    assert (tree_for(uuid.UUID(made["id"])) / "app" / "main.py").is_file()
    assert "pentest.source.import" in actions(database_url)


def test_only_a_white_box_pentest_takes_source_code(admin: TestClient) -> None:
    for box in ("black", "grey"):
        answer = put(admin, make(admin, box=box), archive())
        assert (answer.status_code, answer.json()["code"]) == (409, "not_white_box")


def test_a_viewer_can_read_what_was_imported_but_not_change_it(admin: TestClient) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    add_account(admin, "vic")
    viewer = another_browser(admin, "vic")
    base = f"/api/pentests/{made['id']}/source"
    assert viewer.get(base).status_code == 200
    assert viewer.get(base, params={"path": "x", "line": 1}).status_code == 200
    assert viewer.put(base, params={"filename": "a.zip"}, content=archive()).status_code == 403
    assert viewer.delete(base).status_code == 403
    assert viewer.put(f"{base}/ai-consent", json={"allow": True}).status_code == 403


def test_an_archive_that_is_not_acceptable_is_refused_and_leaves_what_was_there(
    admin: TestClient,
) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    for bad in (b"not an archive", archive({"../evil.py": "x"}), archive({".git/config": "x"})):
        answer = put(admin, made, bad)
        assert (answer.status_code, answer.json()["code"]) == (422, "bad_archive")
    shown = admin.get(f"/api/pentests/{made['id']}/source").json()
    assert shown["file_count"] == 3
    assert (tree_for(uuid.UUID(made["id"])) / "app" / "main.py").is_file()
    assert not list(tree_for(uuid.UUID(made["id"])).parent.glob("incoming-*"))


def test_a_second_import_replaces_the_first_and_switches_the_ai_permission_off(
    admin: TestClient,
) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    assert admin.put(f"/api/pentests/{made['id']}/source/ai-consent", json={"allow": True}).json()[
        "ai_consent"
    ]
    again = put(admin, made, archive({"other/file.go": "package main\n", "go.mod": "module x\n"}))
    assert again.status_code == 200
    assert again.json()["ai_consent"] is None
    assert again.json()["languages"] == ["Go"]
    tree = tree_for(uuid.UUID(made["id"]))
    assert not (tree / "app").exists()
    assert (tree / "other" / "file.go").is_file()


def test_the_code_cannot_be_replaced_while_the_pentest_is_running(admin: TestClient) -> None:
    made = running_pentest(admin, box="white")
    answer = put(admin, made, archive())
    assert (answer.status_code, answer.json()["code"]) == (409, "pentest_running")


def test_a_pentest_in_the_trash_or_archived_takes_no_changes(admin: TestClient) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    admin.post(f"/api/pentests/{made['id']}/archive")
    base = f"/api/pentests/{made['id']}/source"
    assert put(admin, made, archive()).json()["code"] == "archived"
    assert admin.delete(base).json()["code"] == "archived"
    assert admin.put(f"{base}/ai-consent", json={"allow": True}).json()["code"] == "archived"
    assert admin.get(base).status_code == 200


def test_an_archive_that_is_too_large_is_refused_either_way_it_arrives(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(source_routes, "MAX_ARCHIVE_BYTES", 1000)
    made = white_box(admin)
    declared = put(admin, made, b"PK" + b"\x00" * 2000)
    assert (declared.status_code, declared.json()["code"]) == (413, "source_too_large")
    streamed = admin.put(
        f"/api/pentests/{made['id']}/source",
        params={"filename": "big.zip"},
        content=iter([b"PK", b"\x00" * 600, b"\x00" * 600]),
    )
    assert (streamed.status_code, streamed.json()["code"]) == (413, "source_too_large")
    assert admin.get(f"/api/pentests/{made['id']}/source").json() is None


def test_the_ai_permission_is_off_until_an_administrator_turns_it_on_and_can_be_turned_off(
    admin: TestClient, database_url: str
) -> None:
    made = white_box(admin)
    base = f"/api/pentests/{made['id']}/source"
    assert admin.put(f"{base}/ai-consent", json={"allow": True}).json()["code"] == "no_source"
    assert put(admin, made, archive()).json()["ai_consent"] is None
    on = admin.put(f"{base}/ai-consent", json={"allow": True}).json()["ai_consent"]
    assert on["by"] == "admin"
    assert admin.get(base).json()["ai_consent"] == on
    off = admin.put(f"{base}/ai-consent", json={"allow": False}).json()
    assert off["ai_consent"] is None
    assert admin.put(f"{base}/ai-consent", json={"allow": "yes"}).status_code == 422
    assert admin.put(f"{base}/ai-consent", json={}).status_code == 422
    assert actions(database_url).count("pentest.source.ai_consent") == 2


def test_the_lines_around_a_place_are_shown_with_secrets_hidden(admin: TestClient) -> None:
    made = white_box(admin)
    base = f"/api/pentests/{made['id']}/source/excerpt"
    assert admin.get(base, params={"path": "app/main.py", "line": 1}).json()["code"] == "no_source"
    put(admin, made, archive())
    shown = admin.get(base, params={"path": "app/main.py", "line": 5, "context": 1}).json()
    assert shown == {
        "path": "app/main.py",
        "start": 4,
        "lines": ["def run():", "    os.system('ls')"],
        "hidden": False,
    }
    secret = admin.get(base, params={"path": "app/keys.py", "line": 1}).json()
    assert secret["hidden"]
    assert KEY not in "".join(secret["lines"])


@pytest.mark.parametrize(
    "params",
    [
        {"path": "../outside", "line": 1},
        {"path": "/etc/passwd", "line": 1},
        {"path": "app/missing.py", "line": 1},
        {"path": "app/main.py", "line": 99},
    ],
)
def test_a_place_that_is_not_in_the_code_is_a_404_with_a_reason(
    admin: TestClient, params: dict[str, Any]
) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    answer = admin.get(f"/api/pentests/{made['id']}/source/excerpt", params=params)
    assert (answer.status_code, answer.json()["code"]) == (404, "no_such_place")


@pytest.mark.parametrize(
    "params",
    [{"path": "a", "line": 0}, {"path": "a", "line": 1, "context": 11}, {"line": 1}, {"path": "a"}],
)
def test_the_excerpt_asks_for_a_path_and_a_line(admin: TestClient, params: dict[str, Any]) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    assert admin.get(f"/api/pentests/{made['id']}/source/excerpt", params=params).status_code == 422


def test_removing_the_code_removes_it_from_the_machine(
    admin: TestClient, database_url: str
) -> None:
    made = white_box(admin)
    base = f"/api/pentests/{made['id']}/source"
    assert admin.delete(base).json()["code"] == "no_source"
    put(admin, made, archive())
    assert admin.delete(base).status_code == 204
    assert admin.get(base).json() is None
    assert not tree_for(uuid.UUID(made["id"])).parent.exists()
    assert "pentest.source.remove" in actions(database_url)


def test_deleting_a_pentest_for_good_takes_its_code_with_it(admin: TestClient) -> None:
    made = white_box(admin)
    put(admin, made, archive())
    folder = tree_for(uuid.UUID(made["id"])).parent
    assert folder.is_dir()
    assert admin.delete(f"/api/pentests/{made['id']}").status_code == 204
    assert folder.is_dir()
    assert admin.delete(f"/api/pentests/{made['id']}/permanent").status_code == 204
    assert not folder.exists()


def test_a_pentest_that_does_not_exist_has_no_source(admin: TestClient) -> None:
    ghost = uuid.uuid4()
    assert admin.get(f"/api/pentests/{ghost}/source").status_code == 404
    assert put(admin, {"id": str(ghost)}, archive()).status_code == 404
    assert (
        admin.get(
            f"/api/pentests/{ghost}/source/excerpt", params={"path": "a", "line": 1}
        ).status_code
        == 404
    )
