"""The lock file: only images by digest, from listed registries."""

import json
from pathlib import Path
from typing import Any

import pytest
from tests.docker_helpers import DIGEST, LOCK, OTHER, REF, REPOSITORY

from app.tools.docker.lock import LockError, load_lock, parse_lock, split_reference


def document(**changes: Any) -> dict[str, Any]:
    image = {"id": "recon", "registry": "ghcr.io", "repository": REPOSITORY, "digest": DIGEST}
    return {"schema": 1, "version": "1", "registries": ["ghcr.io"], "images": [image]} | changes


def parse(text: object) -> Any:
    return parse_lock(json.dumps(text))


def test_a_good_lock_is_read() -> None:
    lock = parse(document())
    assert lock.version == "1"
    assert lock.find(REF) == lock.images[0]
    assert lock.images[0].reference == REF
    assert lock.by_id("recon") == lock.images[0]
    assert lock.by_id("nope") is None


@pytest.mark.parametrize(
    ("reference", "parts"),
    [
        (REF, ("ghcr.io", REPOSITORY, DIGEST)),
        (f"registry.example:5000/a/b@{OTHER}", ("registry.example:5000", "a/b", OTHER)),
    ],
)
def test_a_reference_is_split(reference: str, parts: tuple[str, str, str]) -> None:
    assert split_reference(reference) == parts


@pytest.mark.parametrize(
    "reference",
    [
        "ghcr.io/blindspot/tools:latest",
        f"{REPOSITORY}@{DIGEST}",
        f"ghcr.io/Blind/X@{DIGEST}",
        f"ghcr.io/blindspot/tools@{DIGEST}?x=1",
        f"ghcr.io/blindspot/tools@{DIGEST} ghcr.io/other@{DIGEST}",
        "ghcr.io/blindspot/tools@sha256:abc",
        "",
    ],
)
def test_anything_but_a_reference_by_digest_is_not_one(reference: str) -> None:
    assert split_reference(reference) is None


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("not json", "is not JSON"),
        ("[]", "is not an object"),
        (json.dumps(document(schema=2)), "schema"),
        (json.dumps(document(version="")), "no version"),
        (json.dumps(document(registries="ghcr.io")), "registries"),
        (json.dumps(document(registries=["Bad Name"])), "registries"),
        (json.dumps(document(images={})), "images must be a list"),
        (json.dumps(document(images=["x"])), "is not an object"),
        (json.dumps(document(images=[{"id": "A b"}])), "id is missing"),
        (
            json.dumps(
                document(
                    images=[
                        {"id": "x", "registry": "evil.example", "repository": "a", "digest": DIGEST}
                    ]
                )
            ),
            "not in the list of registries",
        ),
        (
            json.dumps(
                document(
                    images=[
                        {"id": "x", "registry": "ghcr.io", "repository": "a", "digest": "latest"}
                    ]
                )
            ),
            "digest",
        ),
    ],
)
def test_a_lock_that_is_not_right_is_refused(text: str, why: str) -> None:
    with pytest.raises(LockError, match=why):
        parse_lock(text)


@pytest.mark.parametrize(
    ("extra", "why"),
    [
        ({"archive_sha256": "short"}, "archive_sha256"),
        ({"size_mb": -1}, "size_mb"),
        ({"size_mb": True}, "size_mb"),
        ({"signature": 4}, "signature"),
    ],
)
def test_a_bad_optional_field_is_refused(extra: dict[str, Any], why: str) -> None:
    image = {"id": "x", "registry": "ghcr.io", "repository": "a", "digest": DIGEST} | extra
    text = document(images=[image])
    with pytest.raises(LockError, match=why):
        parse(text)


def test_optional_fields_are_kept() -> None:
    image = {
        "id": "x",
        "registry": "ghcr.io",
        "repository": "a",
        "digest": DIGEST,
        "third_party": True,
        "size_mb": 12,
        "archive_sha256": "d" * 64,
        "signature": "cosign",
    }
    found = parse(document(images=[image])).images[0]
    assert (found.third_party, found.size_mb, found.signature) == (True, 12, "cosign")
    assert parse(document(images=[image])).by_archive("d" * 64) == found
    assert parse(document(images=[image])).by_archive("e" * 64) is None


def test_two_images_cannot_share_an_id_or_a_reference() -> None:
    one = {"id": "x", "registry": "ghcr.io", "repository": "a", "digest": DIGEST}
    same_id = document(images=[one, one | {"repository": "b"}])
    same_reference = document(images=[one, one | {"id": "y"}])
    with pytest.raises(LockError, match="share a id"):
        parse(same_id)
    with pytest.raises(LockError, match="share a reference"):
        parse(same_reference)


def test_what_may_run_is_in_the_lock_or_on_the_allow_list() -> None:
    other = f"ghcr.io/blindspot/else@{OTHER}"
    assert LOCK.allows(REF)
    assert not LOCK.allows(other)
    assert LOCK.allows(other, frozenset({other}))
    assert not LOCK.allows(
        "ghcr.io/blindspot/else:latest", frozenset({"ghcr.io/blindspot/else:latest"})
    )


def test_a_missing_lock_file_is_an_empty_lock(tmp_path: Path) -> None:
    lock = load_lock(tmp_path / "none.json")
    assert (lock.version, lock.images) == ("none", ())
    assert not lock.allows(REF)


def test_a_lock_file_is_read_from_disk(tmp_path: Path) -> None:
    path = tmp_path / "images.lock.json"
    path.write_text(json.dumps(document()), encoding="utf-8")
    assert load_lock(path).find(REF) is not None
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(LockError, match="cannot be read"):
        load_lock(path)
    with pytest.raises(LockError, match="cannot be read"):
        load_lock(tmp_path)


def test_the_lock_that_ships_is_valid() -> None:
    from app.config import get_settings  # noqa: PLC0415

    shipped = load_lock(get_settings().docker_lock_file)
    assert shipped.registries == {"docker.io", "ghcr.io"}
