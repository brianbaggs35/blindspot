"""The built-in tools: Python inside the app that reads pages through a fetcher and returns the
same `ToolResult` a parser makes. A manifest names its handler (`execution: builtin`).
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping

from app.tools.analyzers import (
    apis,
    browser,
    cryptoprobes,
    discovery,
    dnscheck,
    entropy,
    federation,
    headers,
    injection,
    jwt,
    oast,
    rawhttp,
    spider,
    staticscan,
    tlsaudit,
    webflows,
    wellknown,
)
from app.tools.analyzers.fetch import Fetched, Fetcher, FetchError
from app.tools.parsers.schema import ToolResult

Handler = Callable[[Mapping[str, object], Fetcher], Awaitable[ToolResult]]


def _offline(inspect: Callable[[Mapping[str, object]], ToolResult]) -> Handler:
    """A handler for a tool that reads nothing from the target, so it has no use for a fetcher."""

    async def handler(values: Mapping[str, object], _fetcher: Fetcher) -> ToolResult:
        return await asyncio.to_thread(inspect, values)

    return handler


HANDLERS: dict[str, Handler] = {
    "headers": headers.run,
    "jwt": _offline(jwt.run),
    "wellknown": wellknown.run,
    "spider": spider.run,
    "entropy": entropy.run,
    "dnscheck": dnscheck.run,
    "discovery": discovery.run,
    "tlsaudit": tlsaudit.run,
    "rawhttp": rawhttp.run,
    "browser": browser.run,
    "saml": _offline(federation.saml),
    "oidc": federation.oidc,
    "webauthn": _offline(federation.webauthn),
    "session": webflows.session,
    "csrf": webflows.csrf,
    "cache": webflows.cache,
    "race": webflows.race,
    "inject": injection.inject,
    "upload": injection.upload,
    "graphql": apis.graphql,
    "grpc": apis.grpc,
    "websocket": apis.websocket,
    "smuggle": apis.smuggle,
    "oracle": cryptoprobes.oracle,
    "redos": cryptoprobes.redos,
    "jsstatic": staticscan.jsstatic,
    "wasm": staticscan.wasm,
    "oast": oast.oast,
}

__all__ = ["HANDLERS", "FetchError", "Fetched", "Fetcher", "Handler"]
