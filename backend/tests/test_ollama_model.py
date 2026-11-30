"""The Ollama model for Pydantic AI, run through real agents with the network replaced by a fake
Ollama server that speaks `/api/chat`."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import httpx2
import pytest
from pydantic import BaseModel
from pydantic_ai import Agent, BinaryContent, ModelHTTPError, ModelRetry, TextContent
from pydantic_ai.exceptions import ModelConnectionError, ModelTimeoutError, UserError
from pydantic_ai.messages import (
    FilePart,
    InstructionDeltaPart,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.output import NativeOutput

from app.ai.adapters.ollama import client_for
from app.ai.engine import build_model, close_model
from app.ai.kinds import KINDS, ProviderKind
from app.ai.ollama_model import OllamaChatModel, options_of, timestamp_of
from app.db.models import AiProvider

BASE = "http://ollama.test:11434"
Handler = Callable[[httpx.Request], httpx.Response]


def reply(message: dict[str, Any], **extra: Any) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "qwen3:32b",
            "created_at": "2026-11-30T10:00:00.5Z",
            "message": {"role": "assistant", **message},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 11,
            "eval_count": 7,
            **extra,
        },
    )


def lines(*chunks: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, content="\n".join(json.dumps(one) for one in chunks).encode())


def served(handler: Handler, key: str | None = None) -> OllamaChatModel:
    client = client_for(BASE, key, transport=httpx.MockTransport(handler))
    return OllamaChatModel("qwen3:32b", client, base_url=BASE)


class Sent:
    """What the fake server was asked, one body per request."""

    def __init__(self, *answers: httpx.Response) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self._answers = list(answers)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.bodies.append(json.loads(request.content))
        return self._answers.pop(0)


async def test_an_agent_gets_text_usage_and_the_instructions_as_a_system_message() -> None:
    sent = Sent(reply({"content": "hello"}))
    agent = Agent(served(sent, "k"), instructions="Be exact.", system_prompt="You are a tester.")
    result = await agent.run(
        "Say hi", model_settings={"temperature": 0.2, "max_tokens": 50, "stop_sequences": ["x"]}
    )
    assert result.output == "hello"
    assert (result.usage.input_tokens, result.usage.output_tokens) == (11, 7)
    assert sent.requests[0].url == f"{BASE}/api/chat"
    assert sent.requests[0].headers["authorization"] == "Bearer k"
    body = sent.bodies[0]
    assert body["model"] == "qwen3:32b"
    assert body["stream"] is False
    assert [(one["role"], one["content"]) for one in body["messages"]] == [
        ("system", "Be exact."),
        ("system", "You are a tester."),
        ("user", "Say hi"),
    ]
    assert body["options"] == {"temperature": 0.2, "num_predict": 50, "stop": ["x"]}
    response = result.all_messages()[-1]
    assert isinstance(response, ModelResponse)
    assert (response.provider_name, response.provider_url, response.finish_reason) == (
        "ollama",
        BASE,
        "stop",
    )
    assert response.model_name == "qwen3:32b"


async def test_tools_are_declared_called_and_answered_by_name() -> None:
    sent = Sent(
        reply(
            {
                "content": "",
                "thinking": "I should look it up.",
                "tool_calls": [{"function": {"name": "lookup", "arguments": {"host": "a.test"}}}],
            }
        ),
        reply({"content": "a.test is up"}),
    )
    agent = Agent(served(sent))

    @agent.tool_plain
    def lookup(host: str) -> str:
        """Look a host up."""
        return f"{host}: 200"

    result = await agent.run("is a.test up?")
    assert result.output == "a.test is up"
    declared = sent.bodies[0]["tools"][0]["function"]
    assert (declared["name"], declared["description"]) == ("lookup", "Look a host up.")
    assert declared["parameters"]["properties"]["host"]["type"] == "string"
    second = sent.bodies[1]["messages"]
    assert second[1]["thinking"] == "I should look it up."
    call = second[1]["tool_calls"][0]["function"]
    assert (call["name"], call["arguments"]) == ("lookup", {"host": "a.test"})
    assert (second[2]["role"], second[2]["tool_name"], second[2]["content"]) == (
        "tool",
        "lookup",
        "a.test: 200",
    )


class Verdict(BaseModel):
    ok: bool


async def test_a_structured_answer_comes_as_a_tool_call_and_a_bad_one_is_retried() -> None:
    sent = Sent(
        reply({"tool_calls": [{"function": {"name": "final_result", "arguments": {"ok": "x"}}}]}),
        reply({"tool_calls": [{"function": {"name": "final_result", "arguments": {"ok": True}}}]}),
    )
    result = await Agent(served(sent), output_type=Verdict).run("judge")
    assert result.output == Verdict(ok=True)
    assert sent.bodies[0]["tools"][0]["function"]["name"] == "final_result"
    retry = sent.bodies[1]["messages"][-1]
    assert (retry["role"], retry["tool_name"]) == ("tool", "final_result")
    assert "valid boolean" in retry["content"]


async def test_a_tool_that_asks_for_a_retry_is_told_why() -> None:
    sent = Sent(
        reply({"tool_calls": [{"function": {"name": "pick", "arguments": {"n": 1}}}]}),
        reply({"content": "done"}),
    )
    agent = Agent(served(sent))

    @agent.tool_plain
    def pick(n: int) -> str:
        """Pick."""
        raise ModelRetry(f"{n} is taken")

    assert (await agent.run("go")).output == "done"
    assert "1 is taken" in sent.bodies[1]["messages"][-1]["content"]


async def test_a_native_output_asks_for_the_schema_as_the_format() -> None:
    sent = Sent(reply({"content": '{"ok": true}'}))
    result = await Agent(served(sent), output_type=NativeOutput(Verdict)).run("judge")
    assert result.output == Verdict(ok=True)
    assert sent.bodies[0]["format"]["properties"]["ok"]["type"] == "boolean"


async def test_a_streamed_answer_arrives_in_pieces_with_its_usage() -> None:
    sent = Sent(
        lines(
            {"message": {"role": "assistant", "thinking": "hm", "content": ""}, "done": False},
            {"message": {"role": "assistant", "content": "Hel"}, "done": False},
            {"message": {"role": "assistant", "content": "lo"}, "done": False},
            {
                "model": "qwen3:32b",
                "created_at": "2026-11-30T10:00:00Z",
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": "length",
                "prompt_eval_count": 5,
                "eval_count": 3,
            },
        )
    )
    agent = Agent(served(sent))
    async with agent.run_stream("hi") as streamed:
        pieces = [one async for one in streamed.stream_text(delta=True, debounce_by=None)]
        assert "".join(pieces) == "Hello"
        assert await streamed.get_output() == "Hello"
        usage = streamed.usage
    assert sent.bodies[0]["stream"] is True
    assert (usage.input_tokens, usage.output_tokens) == (5, 3)
    assert streamed.timestamp.year == 2026
    assert streamed.response.finish_reason == "length"


async def test_a_streamed_tool_call_is_made_whole() -> None:
    sent = Sent(
        lines(
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "lookup", "arguments": {"host": "b"}}}],
                },
                "done": False,
            },
            {"message": {"role": "assistant", "content": ""}, "done": True},
        ),
        lines({"message": {"role": "assistant", "content": "b is up"}, "done": True}),
    )
    agent = Agent(served(sent))

    @agent.tool_plain
    def lookup(host: str) -> str:
        """Look a host up."""
        return host

    async with agent.run_stream("go") as streamed:
        assert await streamed.get_output() == "b is up"


@pytest.mark.parametrize(
    ("status", "error"),
    [(500, ModelHTTPError), (404, ModelHTTPError)],
)
async def test_an_error_status_is_a_model_http_error_without_the_prompt(
    status: int, error: type[Exception]
) -> None:
    agent = Agent(served(Sent(httpx.Response(status, json={"error": "model not found"}))))
    with pytest.raises(error) as raised:
        await agent.run("secret prompt text")
    assert isinstance(raised.value, ModelHTTPError)
    assert raised.value.status_code == status
    assert "secret prompt text" not in str(raised.value)


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (httpx.ConnectError("refused"), ModelConnectionError),
        (httpx.ReadTimeout("slow"), ModelTimeoutError),
    ],
)
async def test_a_server_that_is_down_or_slow_is_a_connection_error(
    failure: httpx.TransportError, error: type[Exception]
) -> None:
    def down(_request: httpx.Request) -> httpx.Response:
        raise failure

    agent = Agent(served(down))
    with pytest.raises(error):
        await agent.run("hi")
    with pytest.raises(error):
        await streamed_output(agent)


async def streamed_output(agent: Agent[None, str]) -> str:
    async with agent.run_stream("hi") as streamed:
        return await streamed.get_output()


async def test_an_error_in_the_middle_of_a_stream_is_a_model_error() -> None:
    sent = Sent(
        lines(
            {"message": {"role": "assistant", "content": "partial"}, "done": False},
            {"error": "out of memory"},
        )
    )
    agent = Agent(served(sent))
    with pytest.raises(ModelHTTPError):
        await streamed_output(agent)


async def test_only_text_is_sent() -> None:
    agent = Agent(served(Sent()))
    prompt = ["look", BinaryContent(b"png", media_type="image/png")]
    with pytest.raises(UserError, match="text only"):
        await agent.run(prompt)


async def test_text_pieces_of_a_prompt_are_joined() -> None:
    sent = Sent(reply({"content": "ok"}))
    await Agent(served(sent)).run(["first", TextContent("second")])
    assert sent.bodies[0]["messages"][-1]["content"] == "first\n\nsecond"


async def test_what_the_model_did_not_write_is_not_sent_back() -> None:
    sent = Sent(reply({"content": "ok"}))
    history = [
        ModelRequest.user_text_prompt("hi"),
        ModelResponse(parts=[FilePart(BinaryContent(b"x", media_type="image/png")), TextPart("t")]),
    ]
    await served(sent).request(history, None, ModelRequestParameters())
    assert sent.bodies[0]["messages"][1]["content"] == "t"


async def test_a_part_the_model_cannot_be_given_is_refused() -> None:
    part = InstructionDeltaPart(id="x", content="more")  # pyright: ignore[reportArgumentType]
    odd = ModelRequest(parts=[part])
    model = served(Sent())
    with pytest.raises(UserError, match="InstructionDeltaPart"):
        await model.request([odd], None, ModelRequestParameters())


async def test_the_model_can_be_driven_directly_with_history() -> None:
    sent = Sent(reply({"content": "again"}))
    model = served(sent)
    history = [
        ModelRequest.user_text_prompt("hi"),
        ModelResponse(parts=[TextPart("hello"), TextPart("there")]),
        ModelRequest(parts=[SystemPromptPart("be brief")]),
    ]
    answer = await model.request(history, None, ModelRequestParameters())
    assert answer.parts[0] == TextPart("again")
    sent_messages = sent.bodies[0]["messages"]
    assert [(one["role"], one["content"]) for one in sent_messages] == [
        ("user", "hi"),
        ("assistant", "hello\n\nthere"),
        ("system", "be brief"),
    ]


def test_the_settings_are_named_the_way_ollama_names_them() -> None:
    assert options_of({}) == {}
    assert options_of({"seed": 4, "top_p": 0.5, "presence_penalty": 0.1}) == {
        "seed": 4,
        "top_p": 0.5,
        "presence_penalty": 0.1,
    }


def test_a_time_ollama_wrote_oddly_is_now() -> None:
    from ollama import ChatResponse, Message  # noqa: PLC0415

    odd = ChatResponse(message=Message(role="assistant"), created_at="yesterday-ish")
    assert timestamp_of(odd).year >= 2026
    assert timestamp_of(ChatResponse(message=Message(role="assistant"))).year >= 2026


async def test_build_model_gives_ollama_its_own_sdk_model_and_it_can_be_closed() -> None:
    http = httpx2.AsyncClient()
    for kind, key in ((ProviderKind.OLLAMA_LOCAL, None), (ProviderKind.OLLAMA_CLOUD, "cloud-key")):
        stored = AiProvider(
            kind=kind.value, name="o", base_url=KINDS[kind].default_base_url, api_key=key
        )
        model = build_model(stored, "m", http)
        assert isinstance(model, OllamaChatModel)
        assert model.system == "ollama"
        assert model.model_name == "m"
        await close_model(model)
    await http.aclose()
