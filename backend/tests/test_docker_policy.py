"""What Blindspot may ask Docker for, and what a tool's container may look like."""

import copy
from typing import Any

import pytest
from tests.docker_helpers import LOCK, OTHER, REF

from app.tools.docker import policy
from app.tools.docker.policy import Refused, check_call, check_container, check_pull
from app.tools.docker.runner import spec_for
from app.tools.runner.model import RunRequest


def good_spec() -> dict[str, Any]:
    return spec_for(RunRequest(argv=("nmap", "-sV", "example.com"), image=REF), REF)


@pytest.mark.parametrize(
    ("method", "path", "query"),
    [
        ("GET", "/_ping", {}),
        ("GET", "/v1.45/version", {}),
        ("GET", f"/images/{REF.replace('/', '%2F')}/json", {}),
        ("POST", "/images/create", {"fromImage": REF}),
        ("POST", "/images/load", {"quiet": "1"}),
        ("POST", "/v1.45/containers/create", {"name": "blindspot-1"}),
        ("POST", "/containers/abc123/start", {}),
        ("POST", "/containers/abc123/wait", {"condition": "not-running"}),
        ("POST", "/containers/abc123/kill", {"signal": "SIGKILL"}),
        ("GET", "/containers/abc123/logs", {"stdout": "1", "follow": "1"}),
        ("GET", "/containers/abc123/json", {}),
        ("DELETE", "/containers/abc123", {"force": "1", "v": "1"}),
    ],
)
def test_the_calls_blindspot_needs_are_allowed(
    method: str, path: str, query: dict[str, str]
) -> None:
    check_call(method, path, query)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/containers/abc/exec"),
        ("POST", "/exec/abc/start"),
        ("POST", "/build"),
        ("POST", "/containers/abc/attach"),
        ("PUT", "/containers/abc/archive"),
        ("GET", "/containers/abc/archive"),
        ("POST", "/commit"),
        ("GET", "/info"),
        ("GET", "/containers/json"),
        ("POST", "/networks/create"),
        ("POST", "/volumes/create"),
        ("DELETE", "/images/x"),
        ("POST", "/containers/abc/update"),
        ("POST", "/containers/../exec"),
        ("DELETE", "/containers/abc/../../images/x"),
        ("GET", "/_ping/x"),
    ],
)
def test_every_other_call_is_refused(method: str, path: str) -> None:
    with pytest.raises(Refused, match="not allowed"):
        check_call(method, path)


def test_a_call_may_not_carry_a_query_it_was_not_given() -> None:
    with pytest.raises(Refused, match="may not carry"):
        check_call("POST", "/containers/create", {"name": "x", "privileged": "1"})


def test_the_version_prefix_is_ignored_once() -> None:
    assert policy.route_of("/v1.45/containers/x/start") == "/containers/x/start"
    with pytest.raises(Refused):
        check_call("POST", "/v1.45/v1.45/exec")


def test_a_pull_is_by_digest_from_the_lock_or_the_allow_list() -> None:
    assert check_pull({"fromImage": REF}, LOCK, frozenset()) == REF
    other = f"ghcr.io/blindspot/else@{OTHER}"
    assert check_pull({"fromImage": other}, LOCK, frozenset({other})) == other
    for query in (
        {"fromImage": other},
        {"fromImage": "ghcr.io/blindspot/tools-recon:latest"},
        {"fromImage": REF, "tag": "latest"},
        {"fromImage": REF, "platform": "x; rm"},
        {},
    ):
        with pytest.raises(Refused):
            check_pull(query, LOCK, frozenset())
    assert check_pull({"fromImage": REF, "platform": "linux/arm64/v8"}, LOCK, frozenset()) == REF


def test_the_container_blindspot_makes_is_accepted() -> None:
    spec = good_spec()
    check_container(spec, LOCK)
    assert spec["HostConfig"]["CapDrop"] == ["ALL"]
    assert spec["User"] == policy.RUN_AS
    assert all(mount["Type"] == "tmpfs" for mount in spec["HostConfig"]["Mounts"])


def change(spec: dict[str, Any], path: str, value: object) -> dict[str, Any]:
    changed = copy.deepcopy(spec)
    target = changed
    *parents, last = path.split(".")
    for name in parents:
        target = target[name]
    if value is DELETE:
        del target[last]
    else:
        target[last] = value
    return changed


DELETE = object()


@pytest.mark.parametrize(
    ("path", "value", "why"),
    [
        ("Image", "ghcr.io/blindspot/else:latest", "not in the lock"),
        ("Image", DELETE, "not in the lock"),
        ("HostConfig.Privileged", True, "privileged"),
        ("HostConfig.Binds", ["/:/host"], "Binds"),
        ("HostConfig.Devices", [{"PathOnHost": "/dev/mem"}], "Devices"),
        ("HostConfig.CapAdd", ["NET_ADMIN"], "CapAdd"),
        ("HostConfig.PortBindings", {"80/tcp": []}, "PortBindings"),
        ("HostConfig.Sysctls", {"a": "b"}, "Sysctls"),
        ("HostConfig.VolumesFrom", ["other"], "VolumesFrom"),
        ("HostConfig.NetworkMode", "host", "bridge or no network"),
        ("HostConfig.NetworkMode", "container:abc", "bridge or no network"),
        ("HostConfig.PidMode", "host", "PidMode"),
        ("HostConfig.IpcMode", "host", "IpcMode"),
        ("HostConfig.UsernsMode", "host", "UsernsMode"),
        ("HostConfig.Mounts", [{"Type": "bind", "Source": "/", "Target": "/h"}], "never the host"),
        ("HostConfig.Mounts", ["/etc"], "never the host"),
        ("HostConfig.ReadonlyRootfs", False, "read-only"),
        ("HostConfig.CapDrop", ["NET_RAW"], "every capability"),
        ("HostConfig.SecurityOpt", ["seccomp=unconfined"], "no-new-privileges"),
        ("HostConfig.AutoRemove", True, "removed by Blindspot"),
        ("HostConfig.Memory", 0, "memory limit"),
        ("HostConfig.PidsLimit", DELETE, "process limit"),
        ("HostConfig.NanoCpus", True, "CPU limit"),
        ("User", "0:0", "unprivileged"),
        ("User", DELETE, "unprivileged"),
        ("Tty", True, "terminal"),
        ("ExposedPorts", {"80/tcp": {}}, "ports"),
        ("Volumes", {"/data": {}}, "volumes"),
        ("OpenStdin", True, "input"),
    ],
)
def test_a_container_that_breaks_a_rule_is_refused(path: str, value: object, why: str) -> None:
    spec = change(good_spec(), path, value)
    with pytest.raises(Refused, match=why):
        check_container(spec, LOCK)


def test_a_spec_without_a_host_config_is_refused() -> None:
    with pytest.raises(Refused):
        check_container({"Image": REF, "User": policy.RUN_AS}, LOCK)


def test_the_allow_list_lets_an_image_the_lock_does_not_have_run() -> None:
    other = f"ghcr.io/blindspot/else@{OTHER}"
    spec = change(good_spec(), "Image", other)
    check_container(spec, LOCK, frozenset({other}))
