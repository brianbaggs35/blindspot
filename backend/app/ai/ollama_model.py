"""A Pydantic AI model that talks to Ollama, local or cloud, through the official `ollama` SDK.

Anthropic and OpenAI models use their own SDKs; this is the same for Ollama, so agents get
tool calls, thinking, streaming and token counts from `/api/chat` instead of from a compatibility
layer (https://docs.ollama.com/api/chat). Ollama has no tool-call ids and cannot be told to call
a tool, so ids are made here and an answer that skips a required tool is sent back by Pydantic AI
as a retry.
"""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar

import httpx
import ollama
from pydantic_ai import ModelHTTPError, RunContext
from pydantic_ai._utils import generate_tool_call_id
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelTimeoutError,
    UserError,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ModelResponsePart,
    ModelResponseStreamEvent,
    SystemPromptPart,
    TextContent,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import (
    Model,
    ModelRequestParameters,
    StreamedResponse,
    _sendable_request_parts,  # pyright: ignore[reportPrivateUsage]
    check_allow_model_requests,
)
from pydantic_ai.profiles import ModelProfile, ModelProfileSpec
from pydantic_ai.settings import ModelSettingName, ModelSettings
from pydantic_ai.usage import RequestUsage

PROVIDER = "ollama"
# What Ollama says when it stops, in Pydantic AI's words.
FINISH_REASONS = {"stop": "stop", "length": "length", "load": "stop", "unload": "stop"}


def timestamp_of(response: ollama.ChatResponse) -> datetime:
    """When Ollama says it answered; now, if it says nothing or says it oddly."""
    try:
        return datetime.fromisoformat(response.created_at or "")
    except ValueError:
        return datetime.now(UTC)


def usage_of_response(response: ollama.ChatResponse) -> RequestUsage:
    """The tokens Ollama counted: the prompt it read and the tokens it wrote."""
    return RequestUsage(
        input_tokens=response.prompt_eval_count or 0, output_tokens=response.eval_count or 0
    )


def options_of(settings: ModelSettings) -> dict[str, Any]:
    """Ollama's names for the generic settings that were set."""
    names = {
        "temperature": "temperature",
        "top_p": "top_p",
        "top_k": "top_k",
        "seed": "seed",
        "max_tokens": "num_predict",
        "stop_sequences": "stop",
        "presence_penalty": "presence_penalty",
        "frequency_penalty": "frequency_penalty",
    }
    return {ours: settings[theirs] for theirs, ours in names.items() if theirs in settings}  # pyright: ignore[reportTypedDictNotRequiredAccess]


def tool_call_of(call: ollama.Message.ToolCall) -> ToolCallPart:
    """A tool call of the model, with an id made here."""
    return ToolCallPart(
        tool_name=call.function.name,
        args=dict(call.function.arguments),
        tool_call_id=generate_tool_call_id(),
    )


def parts_of(message: ollama.Message) -> list[ModelResponsePart]:
    """What the model wrote: its thinking, its text and its tool calls."""
    parts: list[ModelResponsePart] = []
    if message.thinking:
        parts.append(ThinkingPart(content=message.thinking))
    if message.content:
        parts.append(TextPart(content=message.content))
    parts.extend(tool_call_of(call) for call in message.tool_calls or [])
    return parts


def error_of(model_name: str, error: Exception) -> ModelAPIError:
    """The SDK's and the transport's errors, as Pydantic AI names them. Only the status and
    Ollama's own text are kept: a request is never echoed back, because it holds the prompt."""
    if isinstance(error, ollama.ResponseError):
        return ModelHTTPError(error.status_code, model_name, error.error)
    if isinstance(error, httpx.TimeoutException):
        return ModelTimeoutError(model_name, "Ollama did not answer in time.")
    return ModelConnectionError(model_name, "Ollama could not be reached.")


def text_of(part: UserPromptPart) -> str:
    """The text of a prompt. Only text is sent: a pentest platform has no use for pictures here,
    and a file Ollama cannot read should fail loudly, not vanish."""
    if isinstance(part.content, str):
        return part.content
    texts: list[str] = []
    for item in part.content:
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, TextContent):
            texts.append(item.content)
        else:
            raise UserError("Ollama models are given text only.")
    return "\n\n".join(texts)


def tool_definition(name: str, description: str | None, parameters: object) -> dict[str, Any]:
    """One tool, the way `/api/chat` takes it."""
    return {
        "type": "function",
        "function": {"name": name, "description": description or "", "parameters": parameters},
    }


@dataclass(init=False)
class OllamaChatModel(Model[ollama.AsyncClient]):
    """A model served by Ollama, called through the SDK's `AsyncClient`."""

    unsupported_settings: ClassVar[frozenset[ModelSettingName]] = frozenset(
        {
            "timeout",
            "max_retries",
            "parallel_tool_calls",
            "logit_bias",
            "extra_headers",
            "extra_body",
        }
    )

    _model_name: str = field(repr=False)
    _client: ollama.AsyncClient = field(repr=False)
    _url: str = field(repr=False)

    def __init__(
        self,
        model_name: str,
        client: ollama.AsyncClient,
        *,
        base_url: str,
        profile: ModelProfileSpec | None = None,
        settings: ModelSettings | None = None,
    ) -> None:
        self._model_name = model_name
        self._client = client
        self._url = base_url
        # Ollama enforces a JSON schema as a grammar on a server it runs itself.
        super().__init__(
            settings=settings,
            profile=profile or ModelProfile(supports_json_schema_output=True),
        )

    @property
    def client(self) -> ollama.AsyncClient:
        """The SDK client."""
        return self._client

    @property
    def model_name(self) -> str:
        """The model's name on the server."""
        return self._model_name

    @property
    def system(self) -> str:
        """The provider's name, for usage and traces."""
        return PROVIDER

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        check_allow_model_requests()
        settings, parameters = self.prepare_request(model_settings, model_request_parameters)
        try:
            answer = await self._client.chat(  # pyright: ignore[reportUnknownMemberType]
                **self._arguments(messages, settings or {}, parameters), stream=False
            )
        except (ollama.ResponseError, httpx.HTTPError, ConnectionError) as error:
            raise error_of(self._model_name, error) from None
        return ModelResponse(
            parts=parts_of(answer.message),
            usage=usage_of_response(answer),
            model_name=answer.model or self._model_name,
            timestamp=timestamp_of(answer),
            provider_name=PROVIDER,
            provider_url=self._url,
            finish_reason=FINISH_REASONS.get(answer.done_reason or ""),  # pyright: ignore[reportArgumentType]
        )

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,  # noqa: ARG002  # part of the interface
    ) -> AsyncGenerator[StreamedResponse]:
        check_allow_model_requests()
        settings, parameters = self.prepare_request(model_settings, model_request_parameters)
        # The SDK returns the stream before it asks the server: its errors surface in the events.
        chunks = await self._client.chat(  # pyright: ignore[reportUnknownMemberType]
            **self._arguments(messages, settings or {}, parameters), stream=True
        )
        yield OllamaStreamedResponse(
            model_request_parameters=parameters,
            _chunks=chunks,
            _model_name=self._model_name,
            _provider_url=self._url,
        )

    def _arguments(
        self,
        messages: list[ModelMessage],
        settings: ModelSettings,
        parameters: ModelRequestParameters,
    ) -> dict[str, Any]:
        """What `AsyncClient.chat` is called with (apart from `stream`)."""
        arguments: dict[str, Any] = {
            "model": self._model_name,
            "messages": self._map_messages(messages, parameters),
        }
        tools = [
            tool_definition(one.name, one.description, one.parameters_json_schema)
            for one in parameters.declared_tool_defs.values()
        ]
        if tools:
            arguments["tools"] = tools
        if parameters.output_mode == "native" and parameters.output_object is not None:
            arguments["format"] = parameters.output_object.json_schema
        if options := options_of(settings):
            arguments["options"] = options
        return arguments

    def _map_messages(
        self, messages: list[ModelMessage], parameters: ModelRequestParameters
    ) -> list[ollama.Message]:
        """The conversation, as Ollama's messages. The instructions come first."""
        mapped: list[ollama.Message] = [
            ollama.Message(role="system", content=part.content)
            for part in self._get_instruction_parts(messages, parameters) or []
        ]
        for message in messages:
            if isinstance(message, ModelRequest):
                mapped.extend(self._map_request(message))
            else:
                mapped.append(self._map_response(message))
        return mapped

    @staticmethod
    def _map_request(message: ModelRequest) -> list[ollama.Message]:
        mapped: list[ollama.Message] = []
        for part in _sendable_request_parts(message.parts):
            if isinstance(part, SystemPromptPart):
                mapped.append(ollama.Message(role="system", content=part.content))
            elif isinstance(part, UserPromptPart):
                mapped.append(ollama.Message(role="user", content=text_of(part)))
            elif isinstance(part, ToolReturnPart):
                mapped.append(
                    ollama.Message(
                        role="tool",
                        tool_name=part.tool_name,
                        content=part.model_response_str(),
                    )
                )
            else:
                raise UserError(f"Ollama models cannot be given a {type(part).__name__}.")
        return mapped

    @staticmethod
    def _map_response(message: ModelResponse) -> ollama.Message:
        texts: list[str] = []
        thoughts: list[str] = []
        calls: list[ollama.Message.ToolCall] = []
        for part in message.parts:
            if isinstance(part, TextPart):
                texts.append(part.content)
            elif isinstance(part, ThinkingPart):
                thoughts.append(part.content)
            elif isinstance(part, ToolCallPart):
                calls.append(
                    ollama.Message.ToolCall(
                        function=ollama.Message.ToolCall.Function(
                            name=part.tool_name, arguments=part.args_as_dict()
                        )
                    )
                )
            # Anything else (a file, a compaction note) is not something this model wrote.
        return ollama.Message(
            role="assistant",
            content="\n\n".join(texts) or None,
            thinking="\n\n".join(thoughts) or None,
            tool_calls=calls or None,
        )


@dataclass
class OllamaStreamedResponse(StreamedResponse):
    """The answer of `/api/chat` as it is written."""

    _chunks: AsyncIterator[ollama.ChatResponse]
    _model_name: str
    _provider_url: str
    _timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))

    async def _get_event_iterator(self) -> AsyncIterator[ModelResponseStreamEvent]:
        try:
            async for chunk in self._chunks:
                for event in self._map_chunk(chunk):
                    yield event
        except (ollama.ResponseError, httpx.HTTPError, ConnectionError) as error:
            raise error_of(self._model_name, error) from None

    def _map_chunk(self, chunk: ollama.ChatResponse) -> list[ModelResponseStreamEvent]:
        events: list[ModelResponseStreamEvent] = []
        message = chunk.message
        if message.thinking:
            events.extend(
                self._parts_manager.handle_thinking_delta(
                    vendor_part_id="thinking", content=message.thinking
                )
            )
        if message.content:
            events.extend(
                self._parts_manager.handle_text_delta(
                    vendor_part_id="content", content=message.content
                )
            )
        for number, call in enumerate(message.tool_calls or []):
            # A tool call arrives whole, and a later chunk may bring more of them.
            events.append(
                self._parts_manager.handle_tool_call_part(
                    vendor_part_id=f"tool-{len(self._parts_manager.get_parts())}-{number}",
                    tool_name=call.function.name,
                    args=dict(call.function.arguments),
                    tool_call_id=generate_tool_call_id(),
                )
            )
        if chunk.done:
            self._timestamp = timestamp_of(chunk)
            self.finish_reason = FINISH_REASONS.get(chunk.done_reason or "")  # pyright: ignore[reportAttributeAccessIssue]
            self._add_usage(usage_of_response(chunk), reported=chunk.eval_count is not None)
        return events

    @property
    def model_name(self) -> str:
        """The model's name on the server."""
        return self._model_name

    @property
    def provider_name(self) -> str:
        """The provider's name."""
        return PROVIDER

    @property
    def provider_url(self) -> str:
        """The server's address."""
        return self._provider_url

    @property
    def timestamp(self) -> datetime:
        """When the answer finished, as the server says."""
        return self._timestamp
