"""How the API and the launcher talk: one request and one answer on a unix socket, each a 4-byte
length and a JSON document. Bytes (input and output) travel as base64, so the output a program wrote
is carried exactly as it was, whatever it contained."""

import base64
import json
import struct
from typing import Any, cast

from app.tools.runner.model import (
    MAX_OUTPUT_BYTES,
    BadRequestError,
    RunLimits,
    RunnerError,
    RunRequest,
    RunResult,
)

MAX_REQUEST_BYTES = 4 * 1024 * 1024
MAX_ANSWER_BYTES = 2 * (MAX_OUTPUT_BYTES * 4 // 3 + 64 * 1024)
_HEADER = struct.Struct(">I")


def frame(document: dict[str, Any]) -> bytes:
    body = json.dumps(document, separators=(",", ":")).encode()
    return _HEADER.pack(len(body)) + body


def frame_size(header: bytes, limit: int) -> int:
    """The length a 4-byte header announces, refused when it is more than `limit`."""
    (size,) = _HEADER.unpack(header)
    if size > limit:
        raise RunnerError("the message is too large")
    return size


HEADER_SIZE = _HEADER.size


def encode_request(request: RunRequest) -> dict[str, Any]:
    return {
        "argv": list(request.argv),
        "limits": request.limits.to_json(),
        "env": dict(request.env),
        "stdin": base64.b64encode(request.stdin).decode(),
    }


def operation(body: bytes) -> str:
    """What a message asks for: `run` (the default) or `kill_all`."""
    asked = _document(body).get("op", "run")
    return asked if isinstance(asked, str) else ""


def encode_kill_all() -> dict[str, Any]:
    return {"op": "kill_all"}


def encode_killed(count: int) -> dict[str, Any]:
    return {"ok": True, "killed": count}


def decode_killed(body: bytes) -> int:
    """How many runs the launcher stopped, or the error it gave."""
    document = _document(body)
    killed = document.get("killed")
    if document.get("ok") is not True or isinstance(killed, bool) or not isinstance(killed, int):
        error = document.get("error")
        raise RunnerError(error if isinstance(error, str) else "the launcher refused")
    return killed


def decode_request(body: bytes) -> RunRequest:
    """A request from the other side of the socket, checked as if it came from anyone."""
    document = _document(body)
    stdin = document.get("stdin")
    if not isinstance(stdin, str):
        raise BadRequestError("stdin must be text")
    return RunRequest(
        argv=tuple(_texts(document.get("argv"), "argv")),
        limits=RunLimits.from_json(document.get("limits", {})),
        env=_mapping(document.get("env")),
        stdin=_unbase64(stdin),
    )


def _texts(value: object, name: str) -> list[str]:
    if not isinstance(value, list):
        raise BadRequestError(f"{name} must be a list of text")
    items = cast("list[object]", value)
    texts = [item for item in items if isinstance(item, str)]
    if len(texts) != len(items):
        raise BadRequestError(f"{name} must be a list of text")
    return texts


def _mapping(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        raise BadRequestError("env must be an object of text")
    entries = cast("dict[object, object]", value)
    texts = {k: v for k, v in entries.items() if isinstance(k, str) and isinstance(v, str)}
    if len(texts) != len(entries):
        raise BadRequestError("env must be an object of text")
    return texts


def encode_result(result: RunResult) -> dict[str, Any]:
    return {
        "ok": True,
        "argv": list(result.argv),
        "executable": result.executable,
        "exit_code": result.exit_code,
        "signal": result.signal,
        "timed_out": result.timed_out,
        "truncated": result.truncated,
        "duration_s": result.duration_s,
        "stdout": base64.b64encode(result.stdout).decode(),
        "stderr": base64.b64encode(result.stderr).decode(),
        "runner": result.runner,
    }


def encode_error(message: str) -> dict[str, Any]:
    return {"ok": False, "error": message}


def decode_answer(body: bytes) -> RunResult:
    """The launcher's answer: a result, or the error it gave, raised as RunnerError."""
    document = _document(body)
    if document.get("ok") is not True:
        error = document.get("error")
        raise RunnerError(error if isinstance(error, str) else "the launcher refused the run")
    try:
        return RunResult(
            argv=tuple(document["argv"]),
            executable=str(document["executable"]),
            exit_code=_optional_int(document["exit_code"]),
            signal=_optional_int(document["signal"]),
            timed_out=document["timed_out"] is True,
            truncated=document["truncated"] is True,
            duration_s=float(document["duration_s"]),
            stdout=_unbase64(document["stdout"]),
            stderr=_unbase64(document["stderr"]),
            runner=str(document["runner"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise RunnerError("the launcher's answer was not understood") from error


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("not a number")
    return value


def _document(body: bytes) -> dict[str, Any]:
    try:
        document: object = json.loads(body)
    except ValueError as error:
        raise RunnerError("the message is not JSON") from error
    if not isinstance(document, dict):
        raise RunnerError("the message is not an object")
    return cast("dict[str, Any]", document)


def _unbase64(text: object) -> bytes:
    if not isinstance(text, str):
        raise ValueError("not text")
    try:
        return base64.b64decode(text, validate=True)
    except ValueError as error:  # binascii.Error is one
        raise BadRequestError("a field is not base64") from error
