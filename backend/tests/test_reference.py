"""The generated reference pages say what the code says."""

import runpy
from pathlib import Path

import pytest

from app import reference
from app.methodology.packs import bundled
from app.tools.manifest import Tier
from app.tools.registry import bundled_tools


@pytest.mark.parametrize("name", sorted(reference.PAGES))
def test_the_committed_page_is_up_to_date(name: str) -> None:
    committed = (reference.DOCS / name).read_text(encoding="utf-8")
    assert committed == reference.PAGES[name](), "run `python -m app.reference` in backend"


def test_every_tool_is_in_the_tool_reference() -> None:
    page = reference.tools_page()
    missing = [t.manifest.id for t in bundled_tools() if f"(`{t.manifest.id}`)" not in page]
    assert missing == []


def test_every_test_is_in_the_agent_reference() -> None:
    page = reference.agents_page()
    missing = [t.id for spec in bundled() for t in spec.tests() if f"| {t.id} |" not in page]
    assert missing == []


def test_words_cannot_break_a_table_or_become_markup() -> None:
    assert reference._text("a | b\n<script>") == "a \\| b &lt;script>"  # pyright: ignore[reportPrivateUsage]


def test_the_pages_are_written_to_a_folder(tmp_path: Path) -> None:
    reference.write(tmp_path / "reference")
    assert sorted(p.name for p in (tmp_path / "reference").iterdir()) == sorted(reference.PAGES)


def test_a_tool_without_parameters_has_no_parameter_list() -> None:
    bare = bundled_tools()[0].manifest.model_copy(update={"params": {}})
    assert "Parameters:" not in reference._tool(bare)  # pyright: ignore[reportPrivateUsage]


def test_an_administrators_tool_without_an_image_is_their_own_install() -> None:
    own = bundled_tools()[0].manifest.model_copy(update={"tier": Tier.CUSTOM, "image": None})
    assert "- **Comes from:** Your own install" in reference._tool(own)  # pyright: ignore[reportPrivateUsage]


def test_running_the_module_writes_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[str] = []

    def record(path: Path, _text: str, **_: object) -> None:
        written.append(path.name)

    # The command writes into the repository's docs folder: the test must not.
    monkeypatch.setattr(Path, "write_text", record)
    runpy.run_module("app.reference", run_name="__main__")
    assert sorted(written) == sorted(reference.PAGES)
