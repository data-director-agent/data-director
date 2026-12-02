"""Every MCP server with an image or a registry entry starts over stdio and lists its tools, as an
MCP client starts it: by the console script named after its distribution, with the arguments its
`server.json` gives (scripts/smoke_mcp_stdio.py, which the release workflow also runs)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import publishing as pub  # noqa: E402
import smoke_mcp_stdio as smoke  # noqa: E402

SERVERS = sorted(item.path for item in pub.publications() if "mcp-registry" in item.channels)


def _command(path: str) -> list[str]:
    entry = json.loads((ROOT / path / "server.json").read_text(encoding="utf-8"))
    package = next(p for p in entry["packages"] if p["registryType"] == "pypi")
    arguments = [
        argument.get("value", argument.get("default"))
        for argument in package.get("packageArguments", [])
        if argument["type"] == "positional"
    ]
    script = Path(sys.executable).parent / package["identifier"]
    return [str(script), *arguments]


@pytest.mark.parametrize("path", SERVERS)
def test_the_server_lists_its_tools_over_stdio(path: str, tmp_path: Path) -> None:
    assert smoke.listed_tools(_command(path), timeout=60.0)


def test_a_command_that_is_not_a_server_fails() -> None:
    with pytest.raises(RuntimeError):
        smoke.listed_tools([sys.executable, "-c", "print('not json-rpc')"], timeout=10.0)
