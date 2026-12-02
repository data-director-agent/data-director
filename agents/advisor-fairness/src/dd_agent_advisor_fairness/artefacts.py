"""A published record's files, checked through the harness's tool gateway (docs/specs/agents.md,
Tools).

The card declares one tool, `artefact-checks.check_published_artefact`, the artefact checks
server's (mcp-artefact-checks/README.md). Whether it may be called is the deployment's choice: its
tool configuration lists the server and its profile grants it to this agent. Called with the
record's identifier, it downloads the files (a Zenodo or figshare record, or a GitHub repository),
checks them for the basics of reuse and answers one record, or none when no rule reads the
identifier.

Every way of not getting checks is an outcome the report states, never an exception: no server
granted, the gateway or the host failing, an identifier no rule reads, or files that could not be
fetched (not found, too large, an unsafe archive).

Where the server has its data checks, the record also lists each file's format as identified from
its content, and whether it is open and structured (`formats`). Those formats then decide the
open format check and the open data stars, rather than the media types the metadata declare
(`formats.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dd_agent_advisor_fairness import offers
from dd_agent_advisor_fairness.classes import ArtefactCheck, ArtefactStatus
from dd_agent_advisor_fairness.formats import Kind
from dd_sdk.tools import ToolGatewayError, ToolRecord, Tools, ToolUse

SERVER = "artefact-checks"
TOOL = "check_published_artefact"
USES = (ToolUse(SERVER, (TOOL,)),)

NOT_ASKED = "The record's files were not checked: this deployment grants no artefact checks server."
NOT_REACHED = "The record's files were not checked: the artefact checks server could not be asked."
UNSUPPORTED = (
    "The record's files were not checked: its identifier is not a Zenodo or figshare DOI or URL, "
    "or a GitHub URL, which are the only hosts read."
)
NOT_FETCHED = "The record's files were not checked: they could not be fetched ({outcome}{detail})."
CHECKED = (
    "The record's files were downloaded from {source} and checked for the basics of reuse: "
    "whether each is present, never whether it is adequate."
)


@dataclass(frozen=True)
class FilesChecked:
    """What checking a record's files came to: the outcome, the checks, and the record cited."""

    outcome: str
    limitation: str
    checks: tuple[ArtefactCheck, ...] = ()
    records: tuple[ToolRecord, ...] = field(default=())
    formats: tuple[Kind, ...] = ()
    """Each file's format, as identified from its content, where the server identified them."""

    def status(self, check: str) -> ArtefactStatus | None:
        """The answer to one of the files' checks, or None if it was not made."""
        return next((c.artefact_status for c in self.checks if c.artefact_check == check), None)

    @property
    def decide_formats(self) -> bool:
        """Whether the formats identified in the files decide, rather than those declared."""
        return self.outcome == "fetched" and bool(self.formats)


def offered(tools: Tools | None) -> bool:
    """Whether the gateway lists the artefact checks tool for this invocation."""
    return (SERVER, TOOL) in offers.offered(tools)


def check_files(tools: Tools | None, identifier: str) -> FilesChecked:
    """The checks of the files `identifier` names, or why there are none."""
    if tools is None or not offered(tools):
        return FilesChecked("not_asked", NOT_ASKED)
    try:
        outcome = tools.call(SERVER, TOOL, {"identifier": identifier})
    except ToolGatewayError:
        return FilesChecked("unavailable", NOT_REACHED)
    if outcome.is_error:
        return FilesChecked("unavailable", NOT_REACHED)
    if not outcome.records:
        return FilesChecked("unsupported", UNSUPPORTED)
    record = outcome.records[0]
    content = record.content
    fetched = str(content.get("fetch_outcome") or "unknown")
    if fetched != "fetched":
        detail = f": {content['fetch_detail']}" if content.get("fetch_detail") else ""
        return FilesChecked(
            fetched, NOT_FETCHED.format(outcome=fetched, detail=detail), records=(record,)
        )
    source = str(content.get("source") or identifier)
    return FilesChecked(
        fetched,
        CHECKED.format(source=source),
        tuple(_check(c) for c in content.get("checks") or []),
        (record,),
        tuple(_kind(f) for f in content.get("formats") or [] if isinstance(f, dict)),
    )


def _kind(identified: dict[str, Any]) -> Kind:
    def flag(name: str) -> bool | None:
        value = identified.get(name)
        return value if isinstance(value, bool) else None

    return Kind(flag("open"), flag("structured"))


def _check(answered: dict[str, Any]) -> ArtefactCheck:
    return ArtefactCheck(
        artefact_check=str(answered["check"]),
        artefact_status=ArtefactStatus(answered["status"]),
        artefact_evidence=[_where(e) for e in answered.get("evidence") or []],
    )


def _where(evidence: dict[str, Any]) -> str:
    """A path, with `:line` where the check names a line."""
    path = str(evidence.get("path", ""))
    return f"{path}:{evidence['line']}" if evidence.get("line") else path
