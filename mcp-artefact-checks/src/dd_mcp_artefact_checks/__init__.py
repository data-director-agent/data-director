"""An MCP server that checks a published artefact, or a local folder, for the basics of reuse."""

from dd_mcp_artefact_checks.app import create_app, run_stdio
from dd_mcp_artefact_checks.tools import Tools

__all__ = ["Tools", "create_app", "run_stdio"]
