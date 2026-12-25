"""The lock file: every image a tool may run in, by digest.

`images.lock.json` ships with a release. Blindspot pulls `registry/repository@sha256:...`, never a
floating tag, and refuses an image the lock does not list (unless an administrator added it to the
allow-list on purpose, which is audited and shown with a warning). The release pipeline writes the
file (docs/how-to/docker.md).
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE_ID = DIGEST  # how Docker names an image on a machine
# A registry host (with an optional port) and a lower-case repository path: the shapes Docker
# accepts, and nothing that could smuggle a query string, a space or a second reference.
REGISTRY = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*(?::\d{1,5})?", re.ASCII)
REPOSITORY = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)*", re.ASCII)
REFERENCE = re.compile(
    rf"(?P<registry>{REGISTRY.pattern})/(?P<repository>{REPOSITORY.pattern})@(?P<digest>{DIGEST.pattern})",
    re.ASCII,
)
SCHEMA = 1


class LockError(Exception):
    """The lock file is not usable. The message says which entry and why."""


def split_reference(reference: str) -> tuple[str, str, str] | None:
    """`(registry, repository, digest)` of `registry/repository@sha256:...`, or None for anything
    else: a tag, a missing registry, a missing digest, a query string."""
    found = REFERENCE.fullmatch(reference)
    # Docker reads a first part with no dot or colon as part of a Docker Hub name, so a registry
    # must say it is one.
    if found is None or not any(mark in found["registry"] for mark in ".:"):
        return None
    return found["registry"], found["repository"], found["digest"]


@dataclass(frozen=True)
class LockedImage:
    """One image of the lock."""

    id: str
    registry: str
    repository: str
    digest: str
    third_party: bool = False
    size_mb: int | None = None
    # The SHA-256 of the `docker save` archive, for importing the image without a network.
    archive_sha256: str | None = None
    # Where the cosign signature and the SBOM of the image are, for people who want to check.
    signature: str | None = None

    @property
    def reference(self) -> str:
        return f"{self.registry}/{self.repository}@{self.digest}"


def is_image_id(reference: str) -> bool:
    """Whether this names an image on a machine by the fingerprint of its contents."""
    return IMAGE_ID.fullmatch(reference) is not None


@dataclass(frozen=True)
class ImagesLock:
    """The images a release allows, and the registries they may be pulled from."""

    version: str
    images: tuple[LockedImage, ...] = ()
    registries: frozenset[str] = frozenset()
    _by_reference: dict[str, LockedImage] = field(default_factory=dict[str, LockedImage])

    def __post_init__(self) -> None:
        self._by_reference.update({one.reference: one for one in self.images})

    def find(self, reference: str) -> LockedImage | None:
        """The entry for exactly this reference, or None."""
        return self._by_reference.get(reference)

    def by_id(self, image_id: str) -> LockedImage | None:
        return next((one for one in self.images if one.id == image_id), None)

    def by_archive(self, sha256: str) -> LockedImage | None:
        """The entry whose `docker save` archive has this SHA-256."""
        return next((one for one in self.images if one.archive_sha256 == sha256), None)

    def allows(self, reference: str, allow_list: frozenset[str] = frozenset()) -> bool:
        """Whether this reference may be pulled and run: it is by digest, and it is in the lock
        (so its registry is one the lock names) or it is on the allow-list. An image id, which
        is how Blindspot names its own image, is only ever allowed through the allow-list."""
        if is_image_id(reference):
            return reference in allow_list
        if split_reference(reference) is None:
            return False
        return reference in self._by_reference or reference in allow_list


def _text(entry: dict[str, Any], name: str, where: str, pattern: re.Pattern[str]) -> str:
    value = entry.get(name)
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise LockError(f"{where}: {name} is missing or not valid")
    return value


def _entry(raw: object, index: int, registries: frozenset[str]) -> LockedImage:
    where = f"image {index + 1}"
    if not isinstance(raw, dict):
        raise LockError(f"{where} is not an object")
    entry = cast("dict[str, Any]", raw)
    image_id = entry.get("id")
    if not isinstance(image_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", image_id):
        raise LockError(f"{where}: id is missing or not valid")
    where = f"image {image_id}"
    registry = _text(entry, "registry", where, REGISTRY)
    if registry not in registries:
        raise LockError(f"{where}: registry {registry} is not in the list of registries")
    archive = entry.get("archive_sha256")
    if archive is not None and not (
        isinstance(archive, str) and re.fullmatch(r"[0-9a-f]{64}", archive)
    ):
        raise LockError(f"{where}: archive_sha256 is not a SHA-256")
    size = entry.get("size_mb")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 0):
        raise LockError(f"{where}: size_mb is not a number")
    signature = entry.get("signature")
    if signature is not None and not isinstance(signature, str):
        raise LockError(f"{where}: signature is not text")
    return LockedImage(
        id=image_id,
        registry=registry,
        repository=_text(entry, "repository", where, REPOSITORY),
        digest=_text(entry, "digest", where, DIGEST),
        third_party=entry.get("third_party") is True,
        size_mb=size,
        archive_sha256=archive,
        signature=signature,
    )


def parse_lock(text: str) -> ImagesLock:
    """Read a lock file's text. A duplicate id or reference, a tag where a digest belongs, or a
    registry that is not listed makes the whole file unusable: a half-trusted lock is not one."""
    try:
        document = json.loads(text)
    except ValueError:
        raise LockError("the lock file is not JSON") from None
    if not isinstance(document, dict):
        raise LockError("the lock file is not an object")
    top = cast("dict[str, Any]", document)
    if top.get("schema") != SCHEMA:
        raise LockError(f"the lock file's schema is not {SCHEMA}")
    version = top.get("version")
    registries_raw = top.get("registries")
    images_raw = top.get("images")
    if not isinstance(version, str) or not version:
        raise LockError("the lock file has no version")
    if not isinstance(registries_raw, list) or not all(
        isinstance(one, str) and REGISTRY.fullmatch(one)
        for one in cast("list[object]", registries_raw)
    ):
        raise LockError("registries must be a list of registry names")
    if not isinstance(images_raw, list):
        raise LockError("images must be a list")
    registries = frozenset(cast("list[str]", registries_raw))
    images = tuple(
        _entry(one, index, registries) for index, one in enumerate(cast("list[object]", images_raw))
    )
    for name, values in (
        ("id", [one.id for one in images]),
        ("reference", [one.reference for one in images]),
    ):
        if len(set(values)) != len(values):
            raise LockError(f"two images share a {name}")
    return ImagesLock(version=version, images=images, registries=registries)


def load_lock(path: Path) -> ImagesLock:
    """The lock file at `path`. A missing file is an empty lock (nothing may run in Docker), so
    an installation without images is told so instead of failing to start."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ImagesLock(version="none")
    except (OSError, UnicodeDecodeError) as error:
        raise LockError(f"the lock file cannot be read: {type(error).__name__}") from None
    return parse_lock(text)
