"""Unpacking an uploaded archive of source code, safely.

The archive is not trusted. Its type is read from its first bytes, never from its name. Every
member's path is checked before anything is written (an absolute path, a `..` or a name the file
system cannot hold refuses the whole archive), only plain files and folders are kept (links,
devices and other special files are skipped and counted, so an archive cannot point outside the
code), and what is written is counted as it is written, so an archive that claims to be small
cannot unpack into something large. The `.git` folder is skipped: a repository's own settings can
make `git` run programs, and the tools that read history would run it.
"""

import io
import lzma
import os
import shutil
import tarfile
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, Final, cast

from app.source.paths import MAX_PATH

MAX_FILES: Final = 50_000
MAX_UNPACKED_BYTES: Final = 1024 * 1024 * 1024
MAX_FILE_BYTES: Final = 100 * 1024 * 1024
MAX_SEGMENT: Final = 255
MAX_DEPTH: Final = 40
SKIPPED_FOLDERS: Final = frozenset({".git"})
_CHUNK = 1024 * 1024
_ZIP = b"PK\x03\x04"
_GZIP = b"\x1f\x8b"
_BZIP2 = b"BZh"
_XZ = b"\xfd7zXZ\x00"
_TAR_MAGIC_AT = 257
# What a damaged or encrypted archive raises while it is read.
_DAMAGED = (
    tarfile.TarError,
    zipfile.BadZipFile,
    EOFError,
    zlib.error,
    lzma.LZMAError,
    RuntimeError,
)
# What a link, a device, a pipe or a socket has in the type bits of a zip entry's mode.
_SPECIAL_MODES = frozenset({0o120000, 0o060000, 0o020000, 0o010000, 0o140000})
_LANGUAGES: Final = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".go": "Go",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".rs": "Rust",
    ".swift": "Swift",
    ".scala": "Scala",
    ".tf": "Terraform",
    ".vue": "Vue",
    ".sh": "Shell",
}


class ArchiveError(ValueError):
    """The archive cannot be imported. The message is safe to show."""


@dataclass
class Unpacked:
    """What an unpacked archive holds."""

    files: int = 0
    bytes: int = 0
    skipped: int = 0
    languages: Counter[str] = field(default_factory=Counter[str])

    def top_languages(self) -> list[str]:
        return [name for name, _ in self.languages.most_common(5)]


@dataclass(frozen=True)
class Member:
    """One entry of an archive: its path inside it, whether it is a folder, whether it is a plain
    file (a link or a device is neither), and how to read it."""

    name: str
    is_dir: bool
    is_file: bool
    open: Callable[[], IO[bytes]]


def kind_of(data: bytes) -> str | None:
    """`zip` or `tar` (a tar file, plain or compressed), from the first bytes, or None."""
    if data.startswith(_ZIP):
        return "zip"
    if data.startswith((_GZIP, _BZIP2, _XZ)):
        return "tar"
    if data[_TAR_MAGIC_AT : _TAR_MAGIC_AT + 5] == b"ustar":
        return "tar"
    return None


def _clean(name: str) -> PurePosixPath:
    """A member's path, or an `ArchiveError` when it could lead outside the folder."""
    text = name.replace("\\", "/")
    path = PurePosixPath(text)
    parts = [part for part in path.parts if part not in ("", ".")]
    if (
        path.is_absolute()
        or ".." in parts
        or "\0" in text
        or len(text) > MAX_PATH
        or len(parts) > MAX_DEPTH
        or any(len(part) > MAX_SEGMENT or part.endswith(" ") for part in parts)
        or (parts and ":" in parts[0] and len(parts[0]) == 2)  # a drive letter
    ):
        raise ArchiveError("The archive has a file whose path leads outside the code")
    return PurePosixPath(*parts)


@contextmanager
def _zip_members(data: bytes) -> Generator[list[Member]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ArchiveError("The file is not a valid zip archive") from None
    with archive:
        members: list[Member] = []
        for info in archive.infolist():
            link = (info.external_attr >> 16) & 0o170000 in _SPECIAL_MODES
            members.append(
                Member(
                    info.filename,
                    info.is_dir(),
                    not info.is_dir() and not link,
                    lambda info=info: archive.open(info),
                )
            )
        yield members


@contextmanager
def _tar_members(data: bytes) -> Generator[list[Member]]:
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")  # noqa: SIM115  # closed below
        infos = archive.getmembers()
    except _DAMAGED as error:
        raise ArchiveError("The file is not a valid tar archive") from error
    with archive:
        yield [
            Member(
                info.name,
                info.isdir(),
                info.isfile(),
                # A tar entry that is a file always has something to read.
                lambda info=info: cast("IO[bytes]", archive.extractfile(info)),
            )
            for info in infos
        ]


def members_of(data: bytes) -> AbstractContextManager[list[Member]]:
    """The entries of an archive, while it is open, or an `ArchiveError` when it is not one this
    app reads."""
    kind = kind_of(data)
    if kind == "zip":
        return _zip_members(data)
    if kind == "tar":
        return _tar_members(data)
    raise ArchiveError("The file must be a zip or a tar archive (.zip, .tar, .tar.gz, .tar.xz)")


def _top_folder(kept: list[tuple[Member, PurePosixPath]]) -> str | None:
    """The one folder everything is in (as a repository download has), or None. A lone `.git`
    folder is not a wrapper: it is left out like any other."""
    tops = {path.parts[0] for _, path in kept}
    if len(tops) != 1 or (top := next(iter(tops))) in SKIPPED_FOLDERS:
        return None
    return top if all(len(path.parts) > 1 or member.is_dir for member, path in kept) else None


def _write(member: Member, target: Path, room: int) -> int:
    """Copy one file, counting what is written. Returns how many bytes."""
    total = 0
    with member.open() as source, target.open("wb") as out:
        while chunk := source.read(_CHUNK):
            total += len(chunk)
            if total > min(MAX_FILE_BYTES, room):
                raise ArchiveError("The archive unpacks to more than the code may hold")
            out.write(chunk)
    return total


def _plan(members: list[Member]) -> list[tuple[Member, PurePosixPath]]:
    """Every member that is kept, with its checked path (the common top folder removed)."""
    if len(members) > MAX_FILES * 2:
        raise ArchiveError("The archive has too many files")
    kept = [(member, path) for member in members if (path := _clean(member.name)).parts]
    if _top_folder(kept) is None:
        return kept
    return [(member, PurePosixPath(*path.parts[1:])) for member, path in kept if path.parts[1:]]


def unpack(data: bytes, destination: Path) -> Unpacked:
    """Unpack `data` into the empty folder `destination`. Raises `ArchiveError` when it is not
    acceptable; the caller removes `destination` then."""
    found = Unpacked()
    root = destination.resolve()
    try:
        with members_of(data) as members:
            for member, path in _plan(members):
                if any(part in SKIPPED_FOLDERS for part in path.parts):
                    found.skipped += 1
                    continue
                _place(member, root, path, found)
    except _DAMAGED as error:
        raise ArchiveError("The archive is damaged or protected with a password") from error
    found.languages.pop("", None)
    if found.files == 0:
        raise ArchiveError("The archive has no files in it")
    _open_up(root)
    return found


def _place(member: Member, root: Path, path: PurePosixPath, found: Unpacked) -> None:
    target = root.joinpath(*path.parts)
    if root not in target.resolve().parents:
        raise ArchiveError("The archive has a file whose path leads outside the code")
    if member.is_dir:
        target.mkdir(parents=True, exist_ok=True)
    elif not member.is_file:
        found.skipped += 1
    else:
        if found.files >= MAX_FILES:
            raise ArchiveError("The archive has too many files")
        target.parent.mkdir(parents=True, exist_ok=True)
        found.bytes += _write(member, target, MAX_UNPACKED_BYTES - found.bytes)
        found.files += 1
        found.languages[_LANGUAGES.get(path.suffix.lower(), "")] += 1


def _open_up(root: Path) -> None:
    """Folders may be entered and files read by the account the tools run as, and nothing is
    executable: the code is only ever read."""
    for folder, _dirs, names in os.walk(root):
        Path(folder).chmod(0o755)
        for name in names:
            (Path(folder) / name).chmod(0o644)


def remove(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
