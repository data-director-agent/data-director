"""Start an MCP server over stdio and check that it lists at least one tool.

    uv run --no-project --python 3.14 scripts/smoke_mcp_stdio.py -- uvx data-director-mcp-spdx stdio
    uv run --no-project --python 3.14 scripts/smoke_mcp_stdio.py -- docker run -i --rm IMAGE

It runs the command after `--`, sends `initialize`, `notifications/initialized` and `tools/list`
as newline-delimited JSON-RPC on its standard input (MCP's stdio transport), and prints the tools
the server lists. It exits 1 if the server does not answer in time, answers with an error or
lists no tool. The release workflow runs it on what it published: the package from PyPI and the
image from GHCR (RELEASING.md). Standard library only, so it needs no environment of its own.
"""

from __future__ import annotations

import argparse
import json
import queue
import subprocess
import sys
import threading
from typing import IO, Any

PROTOCOL_VERSION = "2025-06-18"
CLIENT = {"name": "data-director-smoke", "version": "1"}


def _reader(stream: IO[str], lines: queue.Queue[str | None]) -> None:
    for line in stream:
        lines.put(line)
    lines.put(None)


class Session:
    """One server process, spoken to over its standard input and output."""

    def __init__(self, command: list[str], timeout: float) -> None:
        self.timeout = timeout
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.lines: queue.Queue[str | None] = queue.Queue()
        assert self.process.stdout is not None
        self.reader = threading.Thread(
            target=_reader, args=(self.process.stdout, self.lines), daemon=True
        )
        self.reader.start()

    def send(self, message: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def answer(self, request_id: int) -> dict[str, Any]:
        """The response to `request_id`, skipping notifications and log lines."""
        while True:
            try:
                line = self.lines.get(timeout=self.timeout)
            except queue.Empty:
                raise TimeoutError(
                    f"no answer to request {request_id} in {self.timeout}s"
                ) from None
            if line is None:
                raise EOFError("the server closed its output")
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id:
                return message

    def request(self, request_id: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        message = self.answer(request_id)
        if "error" in message:
            raise RuntimeError(f"{method} failed: {message['error']}")
        result = message.get("result")
        if not isinstance(result, dict):
            raise RuntimeError(f"{method} answered no result: {message}")
        return result

    def close(self) -> str:
        """Stop the server, close its streams and give what it wrote to standard error."""
        if self.process.stdin is not None:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=5)
        errors = ""
        if self.process.stderr is not None:
            errors = self.process.stderr.read()
            self.process.stderr.close()
        if self.process.stdout is not None:
            self.process.stdout.close()
        return errors


def listed_tools(command: list[str], timeout: float = 60.0) -> list[str]:
    """The names of the tools the server that `command` starts lists over stdio."""
    session = Session(command, timeout)
    try:
        session.request(
            1,
            "initialize",
            {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT},
        )
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        result = session.request(2, "tools/list", {})
    except (TimeoutError, EOFError, RuntimeError) as exc:
        raise RuntimeError(f"{exc}\n{session.close().strip()}") from exc
    session.close()
    return [str(tool.get("name")) for tool in result.get("tools", [])]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds to wait per answer")
    parser.add_argument("command", nargs="+", help="the command that starts the server")
    args = parser.parse_args(argv)
    try:
        tools = listed_tools(args.command, args.timeout)
    except (OSError, RuntimeError) as exc:
        print(f"FAIL    {' '.join(args.command)}\n{exc}", file=sys.stderr)
        return 1
    if not tools:
        print(f"FAIL    {' '.join(args.command)}: lists no tool", file=sys.stderr)
        return 1
    print(f"ok      {' '.join(args.command)}: {', '.join(tools)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
