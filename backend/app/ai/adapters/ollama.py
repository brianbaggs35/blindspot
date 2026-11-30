"""Ollama, local or cloud, through the official `ollama` SDK: `list` shows the models and `show`
says what each can do (https://docs.ollama.com/api/tags and
https://docs.ollama.com/api-reference/show-model-details)."""

import asyncio
from collections.abc import Mapping
from typing import cast

import httpx
import ollama
from pydantic import ValidationError

from app.ai.adapters.types import DiscoveredModel, Failure, UpstreamError

SHOWN_AT_ONCE = 8
OUR_NAMES = {"tools": "tools", "thinking": "thinking", "vision": "vision"}
BAD = "Ollama answered with something unexpected."
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10)
# A request for a model run waits for it to load and to write; only the connection is quick.
RUN_TIMEOUT = httpx.Timeout(600.0, connect=10.0)


def client_for(
    base_url: str,
    api_key: str | None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: httpx.Timeout = TIMEOUT,
) -> ollama.AsyncClient:
    """An SDK client. It never follows redirects (a server that answers with one could send the
    key where the address guard never looked), and it sends `Authorization` only with the key it
    was given, not with one the SDK finds in the environment (`OLLAMA_API_KEY`)."""
    client = ollama.AsyncClient(
        host=base_url,
        headers={"Authorization": f"Bearer {api_key}"} if api_key else None,
        follow_redirects=False,
        timeout=timeout,
        limits=LIMITS,
        transport=transport,
    )
    if not api_key:
        http = cast("httpx.AsyncClient", client._client)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
        http.headers.pop("authorization", None)
    return client


def context_length(info: Mapping[str, object]) -> int | None:
    """The context window, which Ollama files under `<architecture>.context_length`."""
    for name, value in info.items():
        if name.endswith(".context_length") and isinstance(value, int) and value > 0:
            return value
    return None


def describe(name: str, shown: ollama.ShowResponse | None) -> DiscoveredModel:
    """One model. Without `show` the capabilities are not known, which is not the same as having
    none."""
    if shown is None:
        return DiscoveredModel(model_id=name, display_name=name)
    return DiscoveredModel(
        model_id=name,
        display_name=name,
        context_tokens=context_length(shown.modelinfo or {}),
        capabilities=tuple(OUR_NAMES[one] for one in shown.capabilities or [] if one in OUR_NAMES),
    )


def is_text_model(shown: ollama.ShowResponse | None) -> bool:
    """Embedding-only models cannot run an agent."""
    return shown is None or not shown.capabilities or "completion" in shown.capabilities


def translate(error: ollama.ResponseError) -> UpstreamError:
    """The SDK's error as ours; only the status is passed on, never what the server said."""
    if error.status_code in (401, 403):
        return UpstreamError(Failure.KEY_REJECTED, "Ollama did not accept the key.")
    if error.status_code == 404:
        return UpstreamError(Failure.NOT_FOUND, "That address does not look like an Ollama server.")
    if error.status_code == 429:
        return UpstreamError(Failure.RATE_LIMITED, "Ollama is limiting requests; try again soon.")
    return UpstreamError(
        Failure.PROVIDER_ERROR, f"Ollama answered with status {error.status_code}."
    )


class OllamaAdapter:
    """Lists the models of an Ollama server."""

    def __init__(self, client: ollama.AsyncClient) -> None:
        self._client = client

    async def aclose(self) -> None:
        """Close the SDK's connections."""
        await self._client.close()

    async def _show(self, name: str, gate: asyncio.Semaphore) -> ollama.ShowResponse | None:
        async with gate:
            try:
                return await self._client.show(name)
            except ollama.ResponseError, httpx.HTTPError, ConnectionError, ValidationError:
                return None  # one model's details are not worth failing the whole list for

    async def list_models(self) -> list[DiscoveredModel]:
        """Every model, with what `show` says about it."""
        try:
            tags = await self._client.list()
        except ollama.ResponseError as error:
            raise translate(error) from None
        except httpx.HTTPError, ConnectionError:
            raise UpstreamError(Failure.UNREACHABLE, "Ollama could not be reached.") from None
        except ValidationError, ValueError, TypeError:
            # TypeError: the SDK unpacks the answer, so a JSON answer that is no object breaks it.
            raise UpstreamError(Failure.BAD_RESPONSE, BAD) from None
        gate = asyncio.Semaphore(SHOWN_AT_ONCE)
        names = sorted(one.model for one in tags.models if one.model)
        shown = await asyncio.gather(*(self._show(name, gate) for name in names))
        return [
            describe(name, one)
            for name, one in zip(names, shown, strict=True)
            if is_text_model(one)
        ]
