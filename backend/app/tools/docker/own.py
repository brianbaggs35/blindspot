"""The image Blindspot's own container runs, found by asking Docker about that container.

Most tools ship inside that image, so a Docker-mode run of one of them uses exactly the version
that is installed. The image is named by its id (`sha256:...`), the fingerprint of its contents,
which works for a pulled image and for one built on this machine. This asks Docker one thing,
`GET /containers/{own id}/json`, and reads only the image from the answer (the rest of it holds the
container's settings, and is neither kept nor logged).
"""

import re
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import httpx2

from app.tools.docker import policy
from app.tools.docker.engine import API_VERSION, QUICK, address_of
from app.tools.docker.lock import is_image_id

# Docker mounts this file into every container from the container's own folder.
MOUNTED_HOSTNAME = re.compile(r"/containers/([0-9a-f]{64})/hostname /etc/hostname ")
SHORT_ID = re.compile(r"[0-9a-f]{12}")

NOT_IN_A_CONTAINER = (
    "Blindspot is not running in a Docker container, so it has no image of its own to run."
)
NOT_CONNECTED = "Docker is not connected."
UNREACHABLE = "Docker did not answer when Blindspot asked about its own container."
NOT_KNOWN = (
    "Docker does not know Blindspot's own container. "
    "The Docker that runs tools must be the one that runs Blindspot."
)
NOT_ALLOWED = (
    "Docker did not let Blindspot look at its own container. "
    "A socket proxy must allow that (see the Docker how-to)."
)
NO_IMAGE_NAMED = "Docker did not say which image Blindspot runs."


@dataclass(frozen=True)
class OwnImage:
    """The image's id, or None with why it is not known."""

    reference: str | None
    note: str = ""


# An image found stays the same for as long as the process runs. A failure is asked again.
_found: dict[str, OwnImage] = {}


def forget() -> None:
    """Ask again next time (the tests use this)."""
    _found.clear()


def container_id(root: Path = Path("/")) -> str | None:
    """The id of the container this process runs in, or None outside one. The host name is only
    believed when Docker's marker file is there, as any computer can be named like a container."""
    try:
        mounts = (root / "proc/self/mountinfo").read_text()
    except OSError:
        mounts = ""
    if found := MOUNTED_HOSTNAME.search(mounts):
        return found[1]
    name = socket.gethostname()
    return name if SHORT_ID.fullmatch(name) and (root / ".dockerenv").exists() else None


def _client(host: str) -> httpx2.Client:
    path, base_url = address_of(host)
    transport = httpx2.HTTPTransport(uds=path) if path else None
    return httpx2.Client(transport=transport, base_url=base_url, trust_env=False, timeout=QUICK)


def _image_in(answer: httpx2.Response) -> OwnImage:
    if answer.status_code == 404:
        return OwnImage(None, NOT_KNOWN)
    if answer.status_code >= 400:
        return OwnImage(None, NOT_ALLOWED)
    try:
        document: object = answer.json()
    except ValueError:
        return OwnImage(None, NO_IMAGE_NAMED)
    if not isinstance(document, dict):
        return OwnImage(None, NO_IMAGE_NAMED)
    image = cast("dict[str, object]", document).get("Image")
    if not isinstance(image, str) or not is_image_id(image):
        return OwnImage(None, NO_IMAGE_NAMED)
    return OwnImage(image)


def find(host: str) -> OwnImage:
    """Blindspot's own image as the Docker at `host` knows it."""
    if not host:
        return OwnImage(None, NOT_CONNECTED)
    if (known := _found.get(host)) is not None:
        return known
    if (ident := container_id()) is None:
        return OwnImage(None, NOT_IN_A_CONTAINER)
    path = f"/containers/{ident}/json"
    try:
        policy.check_call("GET", path, {})
        with _client(host) as client:
            answer = client.get(f"/{API_VERSION}{path}")
    except httpx2.HTTPError, ValueError:
        return OwnImage(None, UNREACHABLE)
    found = _image_in(answer)
    if found.reference is not None:
        _found[host] = found
    return found
