"""The Ollama adapter and its SDK client, with the network replaced by a fake transport."""

import json
from collections.abc import Callable

import httpx
import ollama
import pytest

from app.ai.adapters.ollama import (
    OllamaAdapter,
    client_for,
    context_length,
    describe,
    is_text_model,
)
from app.ai.adapters.types import DiscoveredModel, Failure, UpstreamError

Handler = Callable[[httpx.Request], httpx.Response]
SECRET = "sk-secret-0123456789abcdefghijklmnop"
BASE = "http://ollama.test:11434"


def ollama_adapter(handler: Handler, key: str | None = None) -> OllamaAdapter:
    return OllamaAdapter(client_for(BASE, key, transport=httpx.MockTransport(handler)))


def ollama_server(
    shown: dict[str, object], tags: list[str], seen: list[httpx.Request] | None = None
) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": name, "model": name} for name in tags]}
            )
        name = json.loads(request.content)["model"]
        answer = shown[name]
        if isinstance(answer, int):
            return httpx.Response(answer)
        return httpx.Response(200, json=answer)

    return handler


async def test_ollama_lists_models_with_what_show_says_and_skips_embedding_models() -> None:
    seen: list[httpx.Request] = []
    shown: dict[str, object] = {
        "qwen3:32b": {
            "capabilities": ["completion", "tools", "thinking", "insert"],
            "model_info": {"general.architecture": "qwen3", "qwen3.context_length": 40960},
        },
        "llava:13b": {"capabilities": ["completion", "vision"], "model_info": {}},
        "nomic-embed-text": {"capabilities": ["embedding"], "model_info": {}},
        "broken": 500,
        "old": {"model_info": {"llama.context_length": 8192}},
        "garbled": {"capabilities": "oops", "model_info": {}},
    }
    handler = ollama_server(
        shown, ["qwen3:32b", "llava:13b", "nomic-embed-text", "broken", "old", "garbled"], seen
    )
    found = await ollama_adapter(handler, "k").list_models()
    assert found == [
        DiscoveredModel("broken", "broken"),
        DiscoveredModel("garbled", "garbled"),
        DiscoveredModel("llava:13b", "llava:13b", None, None, ("vision",)),
        DiscoveredModel("old", "old", 8192, None, ()),
        DiscoveredModel("qwen3:32b", "qwen3:32b", 40960, None, ("tools", "thinking")),
    ]
    assert {request.headers["authorization"] for request in seen} == {"Bearer k"}


async def test_local_ollama_sends_no_authorization(monkeypatch: pytest.MonkeyPatch) -> None:
    # Even when the SDK could take a key from the environment, a provider saved without one
    # never sends one.
    monkeypatch.setenv("OLLAMA_API_KEY", SECRET)
    seen: list[httpx.Request] = []
    await ollama_adapter(ollama_server({}, [], seen)).list_models()
    assert "authorization" not in seen[0].headers


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (401, Failure.KEY_REJECTED),
        (403, Failure.KEY_REJECTED),
        (404, Failure.NOT_FOUND),
        (429, Failure.RATE_LIMITED),
        (500, Failure.PROVIDER_ERROR),
    ],
)
async def test_ollama_failures_are_named(status: int, failure: Failure) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=SECRET)

    adapter = ollama_adapter(handler)
    with pytest.raises(UpstreamError) as raised:
        await adapter.list_models()
    assert raised.value.failure is failure
    assert SECRET not in raised.value.detail


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={"models": "none"}),
        httpx.Response(200, json=["a"]),
    ],
)
async def test_ollama_answering_nonsense_is_a_bad_response(answer: httpx.Response) -> None:
    adapter = ollama_adapter(lambda _request: answer)
    with pytest.raises(UpstreamError) as raised:
        await adapter.list_models()
    assert raised.value.failure is Failure.BAD_RESPONSE


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_ollama_that_cannot_be_reached(error: httpx.TransportError) -> None:
    def down(_request: httpx.Request) -> httpx.Response:
        raise error

    adapter = ollama_adapter(down)
    with pytest.raises(UpstreamError) as raised:
        await adapter.list_models()
    assert raised.value.failure is Failure.UNREACHABLE


async def test_the_sdk_client_never_follows_redirects() -> None:
    def moved(request: httpx.Request) -> httpx.Response:
        return httpx.Response(307, headers={"location": "http://169.254.169.254/"}, request=request)

    adapter = ollama_adapter(moved, SECRET)
    with pytest.raises(UpstreamError) as raised:
        await adapter.list_models()
    assert raised.value.failure is Failure.PROVIDER_ERROR
    await adapter.aclose()


def test_the_context_window_is_found_under_any_architecture() -> None:
    assert context_length({"x.context_length": 4096}) == 4096
    assert context_length({"x.context_length": 0}) is None
    assert context_length({"x.context_length": "big"}) is None
    assert context_length({}) is None


def test_a_model_without_details_is_not_one_without_capabilities() -> None:
    assert describe("m", None) == DiscoveredModel("m", "m")
    assert is_text_model(None)
    bare = ollama.ShowResponse.model_validate({"model_info": None})
    assert describe("m", bare) == DiscoveredModel("m", "m", None, None, ())
    assert is_text_model(bare)
