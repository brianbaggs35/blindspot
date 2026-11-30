"""Is Docker there? Answered by a real socket, so the words are checked against real failures."""

import socket
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.tools.docker import probe
from app.tools.settings import DockerState, SystemProbe


def serve(listener: socket.socket, answer: bytes) -> threading.Thread:
    def once() -> None:
        connection, _ = listener.accept()
        with connection:
            connection.recv(1024)
            connection.sendall(answer)

    thread = threading.Thread(target=once, daemon=True)
    thread.start()
    return thread


@pytest.fixture
def unix(tmp_path: Path) -> Iterator[tuple[socket.socket, str]]:
    path = tmp_path / "docker.sock"
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen(1)
    yield listener, f"unix://{path}"
    listener.close()


def test_docker_answering_on_a_unix_socket_is_reachable(unix: tuple[socket.socket, str]) -> None:
    listener, host = unix
    thread = serve(listener, b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK")
    assert probe.check(host) == (True, "")
    thread.join(2)


def test_docker_answering_on_a_tcp_address_is_reachable() -> None:
    listener = socket.create_server(("127.0.0.1", 0))
    thread = serve(listener, b"HTTP/1.0 200 OK\r\n\r\nOK\n")
    assert probe.check(f"tcp://127.0.0.1:{listener.getsockname()[1]}") == (True, "")
    thread.join(2)
    listener.close()


def test_something_that_is_not_docker_is_said_so(unix: tuple[socket.socket, str]) -> None:
    listener, host = unix
    thread = serve(listener, b"HTTP/1.1 404 Not Found\r\n\r\nnope")
    reachable, note = probe.check(host)
    assert (reachable, "not Docker" in note) == (False, True)
    thread.join(2)


def test_a_socket_that_is_not_there_says_how_to_fix_it(tmp_path: Path) -> None:
    reachable, note = probe.check(f"unix://{tmp_path}/none.sock")
    assert not reachable
    assert "is not there" in note
    assert "BLINDSPOT_DOCKER_HOST" in note


def test_nothing_set_and_a_badly_written_address_are_told_apart() -> None:
    assert "no Docker address is set" in probe.check("")[1]
    assert "unix:// or tcp://" in probe.check("http://docker")[1]


def test_a_refusal_a_timeout_and_a_bad_port_are_not_running() -> None:
    free = socket.create_server(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    for host in (f"tcp://127.0.0.1:{port}", "tcp://127.0.0.1:notaport"):
        reachable, note = probe.check(host, timeout=0.5)
        assert (reachable, "Is it running" in note) == (False, True)


def test_a_socket_that_may_not_be_used_is_a_permissions_problem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_host: str, _timeout: float) -> socket.socket:
        raise PermissionError

    monkeypatch.setattr(probe, "_connect", refuse)
    assert "permissions" in probe.check("unix:///var/run/docker.sock")[1]


def test_a_connection_that_breaks_after_it_opened_is_not_running(
    unix: tuple[socket.socket, str],
) -> None:
    listener, host = unix

    def close_at_once() -> None:
        connection, _ = listener.accept()
        connection.close()

    thread = threading.Thread(target=close_at_once, daemon=True)
    thread.start()
    reachable, note = probe.check(host)
    assert (reachable, "not Docker" in note or "Is it running" in note) == (False, True)
    thread.join(2)


def test_the_system_probe_asks_the_address_it_was_given() -> None:
    assert SystemProbe().docker() == DockerState(False, probe.check("")[1])
    assert SystemProbe("unix:///no/such.sock").docker().reachable is False
