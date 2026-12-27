"""From the name of an image as a person writes it (`projectdiscovery/nuclei:latest`) to the
pinned reference Blindspot may run (`docker.io/projectdiscovery/nuclei@sha256:...`).

A tag can move, so it is only ever looked up here, once, when an administrator adds a tool. What is
saved is the digest. An image that is only on this machine (built here, never pushed) has no
registry digest, so it is named by the id of its contents (`sha256:...`).
"""

import re
from dataclasses import dataclass
from typing import Any, cast

from app.tools.docker.engine import DockerEngine, DockerError
from app.tools.docker.lock import DIGEST, REGISTRY, REPOSITORY

DOCKER_HUB = "docker.io"
_HUB_NAMES = frozenset({DOCKER_HUB, "index.docker.io", "registry-1.docker.io"})
_TAG = re.compile(r"\w[A-Za-z0-9_.-]{0,127}", re.ASCII)
MAX_NAME = 300
PROXY_HINT = " A socket proxy also has to allow distribution (DISTRIBUTION=1)."


class ImageNameError(ValueError):
    """The name is not one an image can have. The message is safe to show."""


@dataclass(frozen=True)
class ImageName:
    """A name taken apart. Exactly one of `tag` and `digest` is used to find the image."""

    registry: str
    repository: str
    tag: str
    digest: str | None = None

    @property
    def path(self) -> str:
        return f"{self.registry}/{self.repository}"

    @property
    def tagged(self) -> str:
        return f"{self.path}:{self.tag}"


@dataclass(frozen=True)
class NamedImage:
    """What to save on the tool, and what is known about the image now."""

    reference: str
    present: bool
    size_mb: int | None = None


def _has_registry(first: str) -> bool:
    """Whether the name's first path segment looks like a registry host, not an owner."""
    return "." in first or ":" in first or first == "localhost"


def _well_formed(registry: str, repository: str, tag: str) -> bool:
    return bool(
        REGISTRY.fullmatch(registry)
        and ("." in registry or ":" in registry)
        and REPOSITORY.fullmatch(repository)
        and _TAG.fullmatch(tag)
    )


def parse_name(text: str) -> ImageName:
    """Read `[registry/]repository[:tag][@sha256:digest]`, filling in what Docker would."""
    name = text.strip()
    if not name or len(name) > MAX_NAME:
        raise ImageNameError("Give the image's name, such as projectdiscovery/nuclei:latest.")
    name, at, digest = name.partition("@")
    if at and not DIGEST.fullmatch(digest):
        raise ImageNameError("A digest is sha256: followed by 64 characters from 0-9 and a-f.")
    first, slash, rest = name.partition("/")
    if slash and _has_registry(first):
        registry, repository = first, rest
    else:
        registry, repository = DOCKER_HUB, name
    repository, colon, tag = repository.partition(":")
    registry = DOCKER_HUB if registry in _HUB_NAMES else registry
    if registry == DOCKER_HUB and "/" not in repository:
        repository = f"library/{repository}"
    tag = tag if colon else "latest"
    if not _well_formed(registry, repository, tag):
        raise ImageNameError(
            "That is not an image name. Use letters, numbers, dots and dashes, "
            "such as ghcr.io/owner/tool:1.2 (a registry on this machine needs its port)."
        )
    return ImageName(registry, repository, tag, digest if at else None)


def _digest_for(found: dict[str, Any], name: ImageName) -> str | None:
    """The digest under which this repository knows a local image, if it does."""
    for one in cast("list[object]", found.get("RepoDigests") or []):
        if not isinstance(one, str):
            continue
        repository, _, digest = one.partition("@")
        try:
            known = parse_name(repository)
        except ImageNameError:
            continue
        if known.path == name.path and DIGEST.fullmatch(digest):
            return digest
    return None


def _size_mb(found: dict[str, Any]) -> int | None:
    size = found.get("Size")
    return round(size / 1_000_000) if isinstance(size, int) else None


async def find_image(engine: DockerEngine, name: ImageName) -> NamedImage:
    """Pin the name. A local image answers first; otherwise the registry says what the tag is."""
    if name.digest:
        reference = f"{name.path}@{name.digest}"
        found = await engine.image_info(reference)
        return NamedImage(reference, found is not None, _size_mb(found or {}))
    found = await engine.image_info(name.tagged)
    if found is None:
        return NamedImage(f"{name.path}@{await engine.registry_digest(name.tagged)}", False)
    if digest := _digest_for(found, name):
        return NamedImage(f"{name.path}@{digest}", True, _size_mb(found))
    image_id = found.get("Id")
    if not isinstance(image_id, str) or not DIGEST.fullmatch(image_id):
        raise DockerError(0, "Docker did not say which image this is.")
    return NamedImage(image_id, True, _size_mb(found))
