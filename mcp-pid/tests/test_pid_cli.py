"""The PID resolver's command line: `stdio` serves one registry by the name its HTTP path uses."""

from __future__ import annotations

import pytest

from dd_mcp_pid.cli import REGISTRIES, registries


def test_stdio_offers_every_registry_the_server_serves() -> None:
    assert set(REGISTRIES) == {registry.name for registry in registries({})}


def test_stdio_refuses_a_registry_it_does_not_serve() -> None:
    from dd_mcp_pid.cli import main

    with pytest.raises(SystemExit):
        main(["stdio", "nowhere"])
