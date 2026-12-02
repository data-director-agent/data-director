"""The server over its two transports.

- HTTP (`create_app`): the ASGI application at `/artefact-checks/mcp`, speaking MCP's
  streamable HTTP statelessly with JSON responses, and `/healthz`. DNS-rebinding protection admits
  only the host names clients reach it by. It offers `check_published_artefact` only.
- stdio (`run_stdio`): one connection on standard input and output, for a desktop client that
  starts the server itself. Only here may `check_folder` be offered.

A call downloads files, which blocks, so it runs on a worker thread rather than the event loop.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import anyio
import anyio.to_thread
import mcp_types as types
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import Receive, Scope, Send

from dd_mcp_artefact_checks.tools import Tools

LOOPBACK = ("127.0.0.1", "localhost", "[::1]")
type Context = ServerRequestContext[Any, Any]
type Paging = types.PaginatedRequestParams | None
type Answer = types.CallToolResult


class _Answers:
    """How the MCP server answers a listing and a call, on any transport."""

    def __init__(self, tools: Tools) -> None:
        self.tools = tools

    async def listing(self, _ctx: Context, _params: Paging) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[*self.tools.listed])

    async def calling(self, _ctx: Context, params: types.CallToolRequestParams) -> Answer:
        arguments = dict(params.arguments or {})
        return await anyio.to_thread.run_sync(self.tools.call, params.name, arguments)


def mcp_server(tools: Tools) -> Server[Any]:
    """The MCP server answering `tools`, whatever the transport."""
    answers = _Answers(tools)
    return Server(tools.name, on_list_tools=answers.listing, on_call_tool=answers.calling)


class ArtefactChecksApp:
    """The HTTP server for `tools`, reached under any of `hosts`."""

    def __init__(self, tools: Tools, hosts: Sequence[str]) -> None:
        if tools.local:
            raise ValueError("check_folder is offered over stdio only, never over HTTP")
        self.tools = tools
        self.path = f"/{tools.name}/mcp"
        allowed = [*hosts, *(f"{h}:*" for h in hosts)]
        self.manager = StreamableHTTPSessionManager(
            app=mcp_server(tools),
            json_response=True,
            stateless=True,
            security_settings=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=allowed,
                allowed_origins=[f"http://{h}:*" for h in hosts],
            ),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind == "lifespan":
            await receive()  # lifespan.startup
            async with self.manager.run():
                await send({"type": "lifespan.startup.complete"})
                await receive()  # lifespan.shutdown
            await send({"type": "lifespan.shutdown.complete"})
            return
        path = scope["path"]
        if path == self.path:
            await self.manager.handle_request(scope, receive, send)
            return
        if path == "/healthz" and kind == "http":
            status = {
                "status": "ok",
                "server": self.tools.name,
                "max_bytes": str(self.tools.max_bytes),
                "tools": [t.name for t in self.tools.listed],
            }
            await JSONResponse(status)(scope, receive, send)
            return
        await PlainTextResponse("Not Found", status_code=404)(scope, receive, send)


def create_app(tools: Tools | None = None, hosts: Sequence[str] = LOOPBACK) -> ArtefactChecksApp:
    """The HTTP application serving `tools`, reached under any of `hosts`."""
    return ArtefactChecksApp(tools or Tools(), hosts)


async def serve_stdio(tools: Tools) -> None:
    """Serve one connection on standard input and output until the client closes it."""
    server = mcp_server(tools)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def run_stdio(tools: Tools) -> None:
    anyio.run(serve_stdio, tools)
