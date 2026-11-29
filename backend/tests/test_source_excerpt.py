"""Reading a few lines of the imported code back: only inside the tree, only text, and with
anything that looks like a secret hidden."""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.config import get_settings
from app.source import excerpt
from app.source.excerpt import ExcerptError, hide_secrets, read_excerpt
from app.source.store import tree_for

PENTEST = uuid.UUID("3f6c1e0a-6b0a-4d6e-9d51-0f3c2b7a9e11")
# Written so that no scanner mistakes this file for a leak: the key is only put together here.
KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
LONG_TOKEN = "q3Zr8" + "T1vKxL9" + "mWp2Yc7Nd4" + "Hb6Js0Ga5Fe"


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("BLINDSPOT_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    tree = tree_for(PENTEST)
    (tree / "app").mkdir(parents=True)
    (tree / "app" / "main.py").write_text(
        "\n".join(f"line {n}" for n in range(1, 21)) + "\n", encoding="utf-8"
    )
    (tree / "app" / "keys.py").write_text(
        f'ID = "{KEY}"\nTOKEN = "{LONG_TOKEN}"\npassword = "hunter2hunter2"\nplain = 1\n',
        encoding="utf-8",
    )
    (tree / "app" / "blob.bin").write_bytes(b"\x00\x01\x02 binary")
    (tree / "app" / "wide.txt").write_text("w" * 1000 + "\n", encoding="utf-8")
    (tree / "app" / "empty.py").write_text("", encoding="utf-8")
    yield tmp_path
    get_settings.cache_clear()


def test_the_lines_around_a_place_are_returned_with_where_they_start() -> None:
    shown = read_excerpt(PENTEST, "app/main.py", 10, 2)
    assert shown.start == 8
    assert shown.lines == ["line 8", "line 9", "line 10", "line 11", "line 12"]
    assert not shown.hidden
    assert read_excerpt(PENTEST, "app/main.py", 1, 3).lines[0] == "line 1"
    assert read_excerpt(PENTEST, "app/main.py", 20, 3).lines[-1] == "line 20"


def test_the_context_is_capped_and_a_long_line_is_cut() -> None:
    assert len(read_excerpt(PENTEST, "app/main.py", 10, 99).lines) == 20
    assert len(read_excerpt(PENTEST, "app/wide.txt", 1, 0).lines[0]) == excerpt.MAX_LINE_CHARS


def test_what_looks_like_a_secret_is_hidden_and_the_result_says_so() -> None:
    shown = read_excerpt(PENTEST, "app/keys.py", 2, 2)
    text = "\n".join(shown.lines)
    assert shown.hidden
    assert KEY not in text
    assert LONG_TOKEN not in text
    assert "hunter2hunter2" not in text
    assert "plain = 1" in text
    assert hide_secrets("nothing to hide here") == "nothing to hide here"
    assert excerpt.HIDDEN in hide_secrets(f"x = {LONG_TOKEN}")


def test_an_empty_file_has_a_first_line_and_nothing_in_it() -> None:
    assert read_excerpt(PENTEST, "app/empty.py", 1).lines == []


@pytest.mark.parametrize(
    ("path", "line", "message"),
    [
        ("../outside.py", 1, "not a path"),
        ("/etc/passwd", 1, "not a path"),
        ("app/./main.py", 1, "not a path"),
        ("app/missing.py", 1, "no such file"),
        ("app", 1, "no such file"),
        ("app/blob.bin", 1, "not text"),
        ("app/main.py", 21, "not in the file"),
        ("app/main.py", 0, "not in the file"),
    ],
)
def test_a_place_that_cannot_be_shown_is_refused_with_a_reason(
    path: str, line: int, message: str
) -> None:
    with pytest.raises(ExcerptError, match=message):
        read_excerpt(PENTEST, path, line)


def test_a_link_inside_the_code_is_never_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("not part of the code\n", encoding="utf-8")
    (tree_for(PENTEST) / "app" / "link.txt").symlink_to(outside)
    with pytest.raises(ExcerptError, match="no such file"):
        read_excerpt(PENTEST, "app/link.txt", 1)
    (tree_for(PENTEST) / "folder-link").symlink_to(tmp_path)
    with pytest.raises(ExcerptError, match="no such file"):
        read_excerpt(PENTEST, "folder-link/outside.txt", 1)


def test_a_file_that_is_too_large_is_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(excerpt, "MAX_FILE_BYTES", 10)
    with pytest.raises(ExcerptError, match="too large"):
        read_excerpt(PENTEST, "app/main.py", 1)


def test_another_pentests_code_is_not_reachable() -> None:
    with pytest.raises(ExcerptError, match="no such file"):
        read_excerpt(uuid.uuid4(), "app/main.py", 1)
