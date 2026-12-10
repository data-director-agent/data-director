"""The format descriptions MCP server over its two transports.

- HTTP (`create_app`): the ASGI application, with the server at `/fdd/mcp`, and `/healthz`.
- stdio (`run_stdio`): one connection on standard input and output, for a client that starts the
  server itself (`uvx data-director-mcp-fdd stdio`), with or without a build (`Unbuilt`).

MCP's streamable HTTP transport, stateless with JSON responses, through the MCP SDK's session
manager; DNS-rebinding protection admits only the host names given (loopback, and any the
deployment adds). Every call reads the build in memory, on the event loop. `/healthz` names the
build served. The application is one ASGI callable that dispatches on the path.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import anyio
import mcp_types
from mcp import server as mcp_server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager as Sessions
from mcp.server.transport_security import TransportSecuritySettings as Guard
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from dd_mcp_fdd.tools import Tools, Unbuilt

LOOPBACK = ("127.0.0.1", "localhost", "[::1]")


def _server(tools: Tools | Unbuilt) -> mcp_server.Server[Any]:
    """The MCP server answering `tools/list` and `tools/call` from `tools`, on any transport."""

    async def on_list(_ctx: Any, _params: Any) -> mcp_types.ListToolsResult:
        return mcp_types.ListToolsResult(tools=[*tools.listed])

    async def on_call(
        _ctx: Any, params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult:
        return tools.call(params.name, {**(params.arguments or {})})

    return mcp_server.Server(tools.name, on_list_tools=on_list, on_call_tool=on_call)


def _sessions(tools: Tools, hosts: Sequence[str]) -> Sessions:
    """The session manager serving `tools` over HTTP, for requests addressed to one of `hosts` on
    any port."""
    admitted = sorted({*hosts, *(h + ":*" for h in hosts)})
    return Sessions(
        app=_server(tools),
        json_response=True,
        stateless=True,
        security_settings=Guard(
            enable_dns_rebinding_protection=True,
            allowed_hosts=admitted,
            allowed_origins=["http://" + h + ":*" for h in hosts],
        ),
    )


def create_app(tools: Tools | None = None, hosts: Sequence[str] = LOOPBACK) -> ASGIApp:
    """The application serving `tools` (the build in the data directory by default) to `hosts`."""
    served = tools or Tools()
    sessions = _sessions(served, hosts)
    health = {"status": "ok", "server": served.name, "snapshot_ref": served.release.snapshot_ref}
    mcp_path = "/" + served.name + "/mcp"

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await receive()  # startup
            async with sessions.run():
                await send({"type": "lifespan.startup.complete"})
                await receive()  # shutdown
            await send({"type": "lifespan.shutdown.complete"})
            return
        path = scope.get("path")
        if path == mcp_path:
            await sessions.handle_request(scope, receive, send)
            return
        answer = JSONResponse(health) if path == "/healthz" else PlainTextResponse("", 404)
        await answer(scope, receive, send)

    return app


async def _stdio(tools: Tools | Unbuilt) -> None:
    served = _server(tools)
    async with stdio_server() as (reading, writing):
        await served.run(reading, writing, served.create_initialization_options())


def run_stdio(tools: Tools | Unbuilt) -> None:
    """Serve `tools` to one client on standard input and output, until it closes them."""
    anyio.run(_stdio, tools)
