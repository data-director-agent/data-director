"""`dd-mcp-fdd serve`: run the server (README.md).

It refuses to start until the descriptions are built (`dd-format-sustainability fetch`).
`DD_FDD_HOSTS`, from the environment, names the hosts clients reach the server by beyond
loopback, comma-separated (such as a container's service name).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

import uvicorn

from dd_format_sustainability import NotBuiltError
from dd_mcp_fdd.app import LOOPBACK, create_app
from dd_mcp_fdd.tools import Tools

DEFAULT_PORT = 8315


def main(argv: Sequence[str] | None = None) -> int:
    """Console script `dd-mcp-fdd`."""
    top = argparse.ArgumentParser(prog="dd-mcp-fdd", description=(__doc__ or "").split("\n")[0])
    serving = top.add_subparsers(dest="command", required=True).add_parser(
        "serve", help="serve the format descriptions MCP server over HTTP"
    )
    serving.add_argument("--host", default="127.0.0.1")
    serving.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = top.parse_args(argv)
    try:
        tools = Tools()
    except NotBuiltError as exc:
        sys.stderr.write(f"dd-mcp-fdd: {exc}\n")
        return 1
    extra = [h.strip() for h in os.environ.get("DD_FDD_HOSTS", "").split(",") if h.strip()]
    uvicorn.run(create_app(tools, hosts=[*LOOPBACK, *extra]), host=args.host, port=args.port)
    return 0
