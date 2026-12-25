"""Unpacking an uploaded archive of source code: what is kept, what is refused, and that nothing
can be written outside the folder."""

import bz2
import gzip
import io
import lzma
import os
import stat
import tarfile
import uuid
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import pytest

from app.config import get_settings
from app.source import archive, store
from app.source.archive import ArchiveError, kind_of, unpack
from app.source.paths import relative_path


def zipped(files: dict[str, bytes | str], *, extra: list[zipfile.ZipInfo] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        for name, content in files.items():
            made.writestr(name, content)
        for info in extra or []:
            made.writestr(info, "target")
    return buffer.getvalue()


COMPRESSORS: dict[str, Callable[[bytes], bytes]] = {
    "w": lambda data: data,
    "w:gz": gzip.compress,
    "w:bz2": bz2.compress,
    "w:xz": lzma.compress,
}


def tarred(files: dict[str, bytes | str], mode: str = "w", **special: tuple[bytes, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.TarFile(fileobj=buffer, mode="w") as made:
        for name, content in files.items():
            raw = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            made.addfile(info, io.BytesIO(raw))
        for name, (kind, target) in special.items():
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = target
            made.addfile(info)
    return COMPRESSORS[mode](buffer.getvalue())


def names_under(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}


def test_a_zip_is_unpacked_and_counted(tmp_path: Path) -> None:
    found = unpack(
        zipped({"app/main.py": "print(1)\n", "app/util.py": "x = 1\n", "README.md": "hi"}),
        tmp_path,
    )
    assert names_under(tmp_path) == {"app/main.py", "app/util.py", "README.md"}
    assert (found.files, found.bytes, found.skipped) == (3, 9 + 6 + 2, 0)
    assert found.top_languages() == ["Python"]


@pytest.mark.parametrize("mode", ["w", "w:gz", "w:bz2", "w:xz"])
def test_a_tar_is_unpacked_plain_or_compressed(tmp_path: Path, mode: str) -> None:
    found = unpack(tarred({"a/b.js": "1", "c.ts": "2", "d.ts": "3"}, mode), tmp_path)
    assert names_under(tmp_path) == {"a/b.js", "c.ts", "d.ts"}
    assert found.top_languages() == ["TypeScript", "JavaScript"]


def test_the_type_comes_from_the_first_bytes_not_the_name() -> None:
    assert kind_of(zipped({"a": "1"})) == "zip"
    assert kind_of(tarred({"a": "1"})) == "tar"
    assert kind_of(tarred({"a": "1"}, "w:gz")) == "tar"
    assert kind_of(b"%PDF-1.7 ...") is None
    assert kind_of(b"") is None


def test_something_that_is_not_an_archive_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ArchiveError, match="zip or a tar"):
        unpack(b"just some text", tmp_path)
    with pytest.raises(ArchiveError, match="not a valid zip"):
        unpack(b"PK\x03\x04 and then rubbish", tmp_path)
    with pytest.raises(ArchiveError, match="not a valid tar"):
        unpack(b"\x1f\x8b not really gzip", tmp_path)


def test_a_cut_off_archive_is_refused(tmp_path: Path) -> None:
    data = tarred({"a.py": "x" * 100_000}, "w:gz")
    with pytest.raises(ArchiveError, match="not a valid tar"):
        unpack(data[: len(data) // 2], tmp_path)


def test_a_file_that_is_damaged_inside_an_archive_is_refused(tmp_path: Path) -> None:
    data = bytearray(zipped({"a.py": "important code"}))
    data[data.index(b"important") + 3] ^= 0xFF  # the file is stored as it is, so its checksum fails
    with pytest.raises(ArchiveError, match="damaged"):
        unpack(bytes(data), tmp_path)


@pytest.mark.parametrize(
    "name", ["../evil.py", "a/../../evil.py", "/etc/passwd", "C:/windows/x.py", "a\\..\\b.py"]
)
def test_a_path_that_leads_outside_the_code_refuses_the_whole_archive(
    tmp_path: Path, name: str
) -> None:
    for data in (zipped({"ok.py": "1", name: "x"}), tarred({"ok.py": "1", name: "x"})):
        with pytest.raises(ArchiveError, match="leads outside"):
            unpack(data, tmp_path / "x")


def test_a_path_that_is_too_long_or_too_deep_is_refused(tmp_path: Path) -> None:
    for name in ("a/" * 41 + "f.py", "f" * 300 + ".py", "d/" + "x" * 600):
        data = zipped({name: "1"})
        with pytest.raises(ArchiveError, match="leads outside"):
            unpack(data, tmp_path)


def test_links_and_devices_are_skipped_not_followed(tmp_path: Path) -> None:
    data = tarred(
        {"real.py": "1"},
        link=(tarfile.SYMTYPE, "/etc/passwd"),
        hard=(tarfile.LNKTYPE, "real.py"),
        fifo=(tarfile.FIFOTYPE, ""),
    )
    found = unpack(data, tmp_path)
    assert names_under(tmp_path) == {"real.py"}
    assert found.skipped == 3
    link = zipfile.ZipInfo("link")
    link.external_attr = 0o120777 << 16
    found = unpack(zipped({"real.py": "1"}, extra=[link]), tmp_path / "z")
    assert names_under(tmp_path / "z") == {"real.py"}
    assert found.skipped == 1


def test_the_git_folder_is_left_out_because_its_settings_can_run_programs(tmp_path: Path) -> None:
    found = unpack(
        zipped({"app.py": "1", ".git/config": "[core]\nfsmonitor = x", ".git/HEAD": "ref"}),
        tmp_path,
    )
    assert names_under(tmp_path) == {"app.py"}
    assert found.skipped == 2


def test_the_one_folder_a_download_wraps_everything_in_is_removed(tmp_path: Path) -> None:
    unpack(zipped({"repo-main/": "", "repo-main/src/a.py": "1", "repo-main/b.py": "2"}), tmp_path)
    assert names_under(tmp_path) == {"src/a.py", "b.py"}
    other = tmp_path / "two"
    unpack(zipped({"one/a.py": "1", "two/b.py": "2"}), other)
    assert names_under(other) == {"one/a.py", "two/b.py"}
    flat = tmp_path / "flat"
    unpack(zipped({"top.py": "1", "dir/a.py": "2"}), flat)
    assert names_under(flat) == {"top.py", "dir/a.py"}


def test_what_is_written_is_counted_not_what_the_archive_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(archive, "MAX_FILE_BYTES", 1000)
    big = zipped({"big.txt": "a" * 5000})
    with pytest.raises(ArchiveError, match="more than the code may hold"):
        unpack(big, tmp_path)
    monkeypatch.setattr(archive, "MAX_FILE_BYTES", 10_000)
    monkeypatch.setattr(archive, "MAX_UNPACKED_BYTES", 1500)
    two = zipped({"a.txt": "a" * 1000, "b.txt": "b" * 1000})
    with pytest.raises(ArchiveError, match="more than the code may hold"):
        unpack(two, tmp_path / "two")


def test_too_many_files_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(archive, "MAX_FILES", 2)
    three = zipped({"a": "1", "b": "2", "c": "3"})
    five = zipped({str(n): "1" for n in range(5)})
    with pytest.raises(ArchiveError, match="too many files"):
        unpack(three, tmp_path)
    with pytest.raises(ArchiveError, match="too many files"):
        unpack(five, tmp_path / "many")


def test_an_archive_with_no_files_is_refused(tmp_path: Path) -> None:
    data = zipped({".git/config": "x"})
    with pytest.raises(ArchiveError, match="no files"):
        unpack(data, tmp_path)


def test_unpacked_files_can_be_read_and_nothing_is_executable(tmp_path: Path) -> None:
    info = zipfile.ZipInfo("run.sh")
    info.external_attr = 0o755 << 16
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as made:
        made.writestr(info, "#!/bin/sh\n")
        made.writestr("d/x.py", "1")
    unpack(buffer.getvalue(), tmp_path)
    assert (tmp_path / "run.sh").stat().st_mode & 0o777 == 0o644
    assert (tmp_path / "d").stat().st_mode & 0o777 == 0o755


def test_a_password_protected_zip_is_refused(tmp_path: Path) -> None:
    data = bytearray(zipped({"a.py": "secret"}))
    data[data.index(b"PK\x03\x04") + 6] |= 1  # the "encrypted" flag of the entry
    data[data.rindex(b"PK\x01\x02") + 8] |= 1
    with pytest.raises(ArchiveError, match="password"):
        unpack(bytes(data), tmp_path)


def test_remove_deletes_a_folder_and_ignores_one_that_is_not_there(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    archive.remove(tmp_path / "a")
    archive.remove(tmp_path / "a")
    assert not (tmp_path / "a").exists()


@pytest.mark.parametrize(
    ("raw", "path"),
    [
        ("/data/source/abc/blindspot-source/app/main.py", "app/main.py"),
        ("/data/x/blindspot-source/a/blindspot-source/b.py", "a/blindspot-source/b.py"),
        ("./app//main.py", "app/main.py"),
        ("/main.tf", "main.tf"),
        ("app\\main.py", "app/main.py"),
        ("  src/a.py  ", "src/a.py"),
    ],
)
def test_a_path_a_tool_prints_becomes_a_path_inside_the_code(raw: str, path: str) -> None:
    assert relative_path(raw) == path


@pytest.mark.parametrize(
    "raw", [None, 7, "", ".", "/", "../x", "a/../../x", "a\x00b", "a\nb", "x" * 600]
)
def test_what_is_not_a_path_inside_the_code_is_none(raw: object) -> None:
    assert relative_path(raw) is None


def test_an_empty_folder_in_an_archive_is_kept(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with tarfile.TarFile(fileobj=buffer, mode="w") as made:
        for name in ("app/", "app/empty/", "docs/"):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            made.addfile(info)
        raw = b"x = 1\n"
        info = tarfile.TarInfo("app/main.py")
        info.size = len(raw)
        made.addfile(info, io.BytesIO(raw))
    found = unpack(buffer.getvalue(), tmp_path)
    assert found.files == 1
    assert (tmp_path / "app" / "empty").is_dir()


def test_a_path_that_got_past_the_name_check_still_cannot_be_written_outside(
    tmp_path: Path,
) -> None:
    member = archive.Member("x", is_dir=False, is_file=True, open=lambda: io.BytesIO(b"x"))
    root, path, found = tmp_path.resolve(), PurePosixPath("../x"), archive.Unpacked()
    with pytest.raises(ArchiveError, match="leads outside"):
        archive._place(member, root, path, found)  # pyright: ignore[reportPrivateUsage]
    assert not (tmp_path.parent / "x").exists()


def test_an_imported_tree_can_be_entered_by_the_account_the_tools_run_as(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    pentest = uuid.uuid4()
    before = os.umask(0o007)  # as the API runs
    try:
        store.import_archive(pentest, zipped({"app/main.py": "print(1)\n"}))
    finally:
        os.umask(before)
    folder = store.folder_for(pentest)
    tree = store.tree_for(pentest)
    modes = [stat.S_IMODE(one.stat().st_mode) for one in (folder, tree, tree / "main.py")]
    assert modes == [0o711, 0o755, 0o644]
