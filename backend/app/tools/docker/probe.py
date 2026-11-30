"""Is Docker there? A short look at the Docker address, with the answer in words.

This asks `GET /_ping` over a plain socket, so it can be used where nothing is awaited (the
settings page). It sends nothing but that one request and never runs anything.
"""

import socket

SOCKET_HELP = (
    "Mount Docker's socket into the container, or set BLINDSPOT_DOCKER_HOST "
    "(see the Docker how-to)."
)
UNIX = "unix://"
TCP = "tcp://"
MAX_ANSWER = 4096


def _connect(host: str, timeout: float) -> socket.socket:
    if host.startswith(UNIX):
        found = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        found.settimeout(timeout)
        try:
            found.connect(host.removeprefix(UNIX))
        except OSError:
            found.close()
            raise
        return found
    name, _, port = host.removeprefix(TCP).rpartition(":")
    return socket.create_connection((name, int(port)), timeout=timeout)


def _read(found: socket.socket) -> bytes:
    answer = b""
    while len(answer) < MAX_ANSWER and (piece := found.recv(MAX_ANSWER)):
        answer += piece
    return answer


def _ask(host: str, timeout: float) -> bytes:
    """What the Docker address answers to `GET /_ping`."""
    with _connect(host, timeout) as found:
        found.sendall(b"GET /_ping HTTP/1.0\r\nHost: docker\r\n\r\n")
        return _read(found)


def _problem(host: str) -> str | None:
    """What is wrong with the address itself, before anything is tried."""
    if not host:
        return f"Blindspot is not connected to Docker: no Docker address is set. {SOCKET_HELP}"
    if not host.startswith((UNIX, TCP)):
        return "The Docker address must start with unix:// or tcp://."
    return None


def check(host: str, timeout: float = 2.0) -> tuple[bool, str]:
    """Whether Docker answers at `host`, and if not, why in a sentence a person can act on."""
    if (problem := _problem(host)) is not None:
        return False, problem
    try:
        answer = _ask(host, timeout)
    except FileNotFoundError:
        return False, f"Docker's socket is not there ({host}). {SOCKET_HELP}"
    except PermissionError:
        return False, "Blindspot is not allowed to use Docker's socket (a permissions problem)."
    except OSError, ValueError:  # a refusal, a timeout, an unknown name, a port that is no number
        return False, f"Docker did not answer at {host}. Is it running?"
    if answer.startswith((b"HTTP/1.0 200", b"HTTP/1.1 200")) and answer.rstrip().endswith(b"OK"):
        return True, ""
    return False, f"Something answered at {host}, but it is not Docker."
