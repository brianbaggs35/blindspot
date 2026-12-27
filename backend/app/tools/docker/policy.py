"""What Blindspot may ask Docker for, and what a tool's container may look like.

Every call goes through `check_call` and every container through `check_container` before it is
sent, so a bug elsewhere in the app cannot make Blindspot start a privileged container, mount the
host, join the host network, run a command in someone else's container or build an image. The
rules are an allow-list: anything not named here is refused. If the Docker address is a socket
proxy (docs/how-to/docker.md), it should enforce the same list a second time.
"""

import re
from collections.abc import Mapping
from typing import Any, Final, cast

from app.tools.docker.lock import ImagesLock

PLATFORM = re.compile(r"(?:linux/[a-z0-9]+(?:/v\d+)?)?", re.ASCII)
NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
CONTAINER_ID = rf"(?P<id>{NAME})"
# `/v1.54/containers/x/start` and `/containers/x/start` are the same call.
_VERSION = re.compile(r"/v\d+\.\d+(?=/)", re.ASCII)

# (method, path pattern, query names that may be present)
_ALLOWED: Final[tuple[tuple[str, re.Pattern[str], frozenset[str]], ...]] = tuple(
    (method, re.compile(pattern, re.ASCII), frozenset(query))
    for method, pattern, query in (
        ("GET", r"/_ping", ()),
        ("GET", r"/version", ()),
        ("GET", r"/images/[^/?]+/json", ()),
        ("GET", r"/distribution/[^/?]+/json", ()),
        ("POST", r"/images/create", ("fromImage", "tag", "platform")),
        ("POST", r"/images/load", ("quiet",)),
        ("POST", r"/containers/create", ("name", "platform")),
        ("POST", rf"/containers/{CONTAINER_ID}/start", ()),
        ("POST", rf"/containers/{CONTAINER_ID}/wait", ("condition",)),
        ("POST", rf"/containers/{CONTAINER_ID}/kill", ("signal",)),
        ("GET", rf"/containers/{CONTAINER_ID}/logs", ("stdout", "stderr", "follow", "tail")),
        ("GET", rf"/containers/{CONTAINER_ID}/json", ()),
        ("DELETE", rf"/containers/{CONTAINER_ID}", ("force", "v")),
    )
)

# The networks a tool's container may join. Joining the host's, or another container's, would
# put the tool inside the machine it is testing from.
NETWORKS: Final = frozenset({"bridge", "none"})
# What a tool runs as: never root, never an id that could match a host user by accident.
RUN_AS: Final = "65532:65532"
SAFE_SECURITY_OPT: Final = frozenset({"no-new-privileges:true", "no-new-privileges"})
REFUSED_HOST_KEYS: Final = (
    "Binds",
    "Devices",
    "DeviceCgroupRules",
    "DeviceRequests",
    "CapAdd",
    "Links",
    "PortBindings",
    "Sysctls",
    "VolumesFrom",
    "ExtraHosts",
    "Cgroup",
    "CgroupParent",
    "Runtime",
    "GroupAdd",
)
REFUSED_NAMESPACES: Final = ("PidMode", "IpcMode", "UTSMode", "UsernsMode", "CgroupnsMode")


class Refused(Exception):  # noqa: N818  # reads as a sentence at the call sites
    """Blindspot will not make this call or start this container. The message says why and is safe
    to show."""


def route_of(path: str) -> str:
    """The path without the API version prefix."""
    return _VERSION.sub("", path, count=1)


def check_call(method: str, path: str, query: Mapping[str, str] | None = None) -> None:
    """Refuse a call that is not on the allow-list: `exec`, `build`, `attach`, archives, commits,
    networks, volumes, `docker info`, and every other method or path."""
    route = route_of(path)
    for allowed_method, pattern, names in _ALLOWED:
        if method == allowed_method and pattern.fullmatch(route):
            extra = set(query or {}) - names
            if extra:
                raise Refused(f"the Docker call {route} may not carry {min(extra)}")
            return
    raise Refused(f"the Docker call {method} {route} is not allowed")


def check_pull(query: Mapping[str, str], lock: ImagesLock, allow_list: frozenset[str]) -> str:
    """The reference a pull asks for, if it is by digest and allowed; otherwise it is refused."""
    reference = query.get("fromImage", "")
    if "tag" in query:
        raise Refused("an image is pulled by digest, never by tag")
    if not PLATFORM.fullmatch(query.get("platform", "")):
        raise Refused("the platform is not valid")
    if not lock.allows(reference, allow_list):
        raise Refused("that image is not in the lock file or the allow-list")
    return reference


def _nested(spec: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = spec.get(name)
    return cast("Mapping[str, Any]", value) if isinstance(value, dict) else {}


def _check_mounts(host: Mapping[str, Any]) -> None:
    for mount in cast("list[Any]", host.get("Mounts") or []):
        if not isinstance(mount, dict) or cast("dict[str, Any]", mount).get("Type") != "tmpfs":
            raise Refused("only temporary memory-backed folders may be mounted, never the host")


def _check_limits(host: Mapping[str, Any]) -> None:
    for name, label in (("Memory", "memory"), ("PidsLimit", "process"), ("NanoCpus", "CPU")):
        value = host.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise Refused(f"a container must have a {label} limit")


def _check_host(host: Mapping[str, Any]) -> None:
    if host.get("Privileged"):
        raise Refused("a privileged container is never started")
    for key in REFUSED_HOST_KEYS:
        if host.get(key):
            raise Refused(f"a container may not set {key}")
    for key in REFUSED_NAMESPACES:
        if host.get(key):
            raise Refused(f"a container may not share the host's {key}")
    _check_mounts(host)
    if host.get("NetworkMode") not in NETWORKS:
        raise Refused("a container may only use the bridge or no network")
    if host.get("ReadonlyRootfs") is not True:
        raise Refused("a container's root file system must be read-only")
    if host.get("CapDrop") != ["ALL"]:
        raise Refused("a container must drop every capability")
    if not set(cast("list[str]", host.get("SecurityOpt") or [])) <= SAFE_SECURITY_OPT:
        raise Refused("a container may only add no-new-privileges as a security option")
    if host.get("AutoRemove") is True:
        raise Refused("a container is removed by Blindspot after its logs are read")
    _check_limits(host)


def check_container(
    spec: Mapping[str, Any], lock: ImagesLock, allow_list: frozenset[str] = frozenset()
) -> None:
    """Refuse a container that is not an ephemeral, unprivileged, resource-limited tool run from
    an image the lock allows."""
    image = spec.get("Image")
    if not isinstance(image, str) or not lock.allows(image, allow_list):
        raise Refused("that image is not in the lock file or the allow-list")
    _check_host(_nested(spec, "HostConfig"))
    if spec.get("User") != RUN_AS:
        raise Refused("a container must run as the unprivileged tool user")
    if spec.get("Tty") or spec.get("ExposedPorts") or spec.get("Volumes"):
        raise Refused("a container may not have a terminal, ports or volumes")
    if spec.get("OpenStdin") or spec.get("AttachStdin"):
        raise Refused("a container is not given input")
