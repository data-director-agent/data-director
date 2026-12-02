"""The MCP server over the subjects tools, for any transport: `app.py` serves it over HTTP, and
`run_stdio` over standard input and output for a client that starts it itself."""

from __future__ import annotations

from typing import Any

import anyio
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp_types import CallToolRequestParams, CallToolResult, ListToolsResult, PaginatedRequestParams

from dd_mcp_subjects.tools import Tools


def server(tools: Tools) -> Server[Any]:
    """The MCP server that lists `tools` and answers their calls."""

    async def listed(
        _ctx: ServerRequestContext[Any, Any], _params: PaginatedRequestParams | None
    ) -> ListToolsResult:
        return ListToolsResult(tools=list(tools.listed))

    async def called(
        _ctx: ServerRequestContext[Any, Any], params: CallToolRequestParams
    ) -> CallToolResult:
        return tools.call(params.name, dict(params.arguments or {}))

    return Server(tools.name, on_list_tools=listed, on_call_tool=called)


async def serve_stdio(tools: Tools) -> None:
    """Serve one connection on standard input and output until the client closes it."""
    served = server(tools)
    async with stdio_server() as (read_stream, write_stream):
        await served.run(read_stream, write_stream, served.create_initialization_options())


def run_stdio(tools: Tools | None = None) -> None:
    """Serve `tools` (the packaged schemes by default) over stdio."""
    anyio.run(serve_stdio, tools or Tools())
