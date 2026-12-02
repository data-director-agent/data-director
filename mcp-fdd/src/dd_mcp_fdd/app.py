"""The ASGI application: the format descriptions MCP server at `/fdd/mcp`, and `/healthz`.

MCP's streamable HTTP transport, stateless with JSON responses, through the MCP SDK's session
manager; DNS-rebinding protection admits only the host names given (loopback, and any the
deployment adds). Every call reads the build in memory, on the event loop. `/healthz` names the
build served. The application is one ASGI callable that dispatches on the path.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import mcp_types
from mcp import server as mcp_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager as Sessions
from mcp.server.transport_security import TransportSecuritySettings as Guard
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from dd_mcp_fdd.tools import Tools

LOOPBACK = ("127.0.0.1", "localhost", "[::1]")


def _sessions(tools: Tools, hosts: Sequence[str]) -> Sessions:
    """The session manager answering `tools/list` and `tools/call` from `tools`, for requests
    addressed to one of `hosts` on any port."""

    async def on_list(_ctx: Any, _params: Any) -> mcp_types.ListToolsResult:
        return mcp_types.ListToolsResult(tools=[*tools.listed])

    async def on_call(
        _ctx: Any, params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult:
        return tools.call(params.name, {**(params.arguments or {})})

    admitted = sorted({*hosts, *(h + ":*" for h in hosts)})
    return Sessions(
        app=mcp_server.Server(tools.name, on_list_tools=on_list, on_call_tool=on_call),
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
