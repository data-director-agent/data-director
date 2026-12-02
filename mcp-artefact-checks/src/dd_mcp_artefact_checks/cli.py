"""`dd-mcp-artefact-checks serve` and `dd-mcp-artefact-checks stdio` (README.md).

Settings, from the environment:

- `DD_ARTEFACT_CHECKS_HOSTS`: comma-separated names clients reach the HTTP server by, beyond
  loopback (such as a container's service name).
- `DD_ARTEFACT_CHECKS_MAX_BYTES`: the most an artefact may hold, in bytes (default 50 MiB);
  `--max-bytes` overrides it.
- `DD_REGISTRY_CONTACT`: the operators' address, sent to the hosts as `mailto:` in the
  User-Agent. Never a person's own address.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Mapping, Sequence

import uvicorn

from dd_artefact_fetch import Client
from dd_mcp_artefact_checks.app import LOOPBACK, create_app, run_stdio
from dd_mcp_artefact_checks.tools import DEFAULT_MAX_BYTES, Tools

DEFAULT_PORT = 8315


def hosts(env: Mapping[str, str]) -> list[str]:
    extra = [h.strip() for h in env.get("DD_ARTEFACT_CHECKS_HOSTS", "").split(",") if h.strip()]
    return [*LOOPBACK, *extra]


def max_bytes(env: Mapping[str, str], given: int | None) -> int:
    value = given if given is not None else int(env.get("DD_ARTEFACT_CHECKS_MAX_BYTES") or 0)
    return value if value > 0 else DEFAULT_MAX_BYTES


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(
        prog="dd-mcp-artefact-checks", description=(__doc__ or "").split("\n")[0]
    )
    sub = found.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="serve check_published_artefact over HTTP")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    stdio = sub.add_parser("stdio", help="serve one client on standard input and output")
    stdio.add_argument(
        "--local", action="store_true", help="also offer check_folder, for this computer's folders"
    )
    for command in (serve, stdio):
        command.add_argument("--max-bytes", type=int, help="the most an artefact may hold")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    """Console script `dd-mcp-artefact-checks`."""
    args = parser().parse_args(argv)
    env = os.environ
    client = Client(contact=env.get("DD_REGISTRY_CONTACT") or None)
    tools = Tools(
        local=args.command == "stdio" and args.local,
        client=client,
        max_bytes=max_bytes(env, args.max_bytes),
    )
    try:
        if args.command == "serve":
            uvicorn.run(create_app(tools, hosts(env)), host=args.host, port=args.port)
        else:
            run_stdio(tools)
    finally:
        tools.close()
    return 0
