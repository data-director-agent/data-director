"""Which tools the harness's tool gateway lists for an invocation (docs/specs/agents.md, Tools)."""

from __future__ import annotations

from dd_sdk.tools import ToolGatewayError, Tools, split_name


def offered(tools: Tools | None) -> frozenset[tuple[str, str]]:
    """Each `(server, tool)` the gateway lists for this invocation; none without a gateway or
    when it cannot be asked."""
    if tools is None:
        return frozenset()
    try:
        listed = tools.listed()
    except ToolGatewayError:
        return frozenset()
    found = set()
    for tool in listed:
        try:
            found.add(split_name(str(tool.get("name"))))
        except ValueError:
            continue
    return frozenset(found)
