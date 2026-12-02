"""A record's licence and formats, looked up through the harness's tool gateway
(docs/specs/agents.md, Tools).

The card declares two tools. `spdx.get_licence` (mcp-spdx/README.md) gives the SPDX licence list's
record for the licence, whose `isFsfLibre` and `isOsiApproved` flags let the `open_licence` rule
count a licence the rule table does not list, such as MIT for code (`rules.py`).
`fdd.find_format_descriptions` (mcp-fdd/README.md) gives the Library of Congress's sustainability
descriptions of each declared media type. They are prose, not a verdict on whether a format is
open, so they decide no check: the report names them and cites them, for the researcher to read.

Whether either may be called is the deployment's choice: its tool configuration lists the servers
and its profile grants them to this agent. Both read a local copy, so nothing leaves the machine.
Every way of not looking up is an outcome the report states, never an exception.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from dd_agent_advisor_fairness import offers
from dd_sdk.tools import ToolGatewayError, ToolRecord, Tools, ToolUse

SPDX, GET_LICENCE = "spdx", "get_licence"
FDD, FIND_FORMATS = "fdd", "find_format_descriptions"
USES = (ToolUse(SPDX, (GET_LICENCE,)), ToolUse(FDD, (FIND_FORMATS,)))

LICENCE_NOT_ASKED = (
    "The licence was not looked up in the SPDX licence list: this deployment grants no SPDX "
    "server, so only the licences the rule table lists count as open."
)
LICENCE_NOT_REACHED = (
    "The licence could not be looked up in the SPDX licence list, so only the licences the rule "
    "table lists count as open."
)
LICENCE_NOT_FOUND = (
    "The licence is not an identifier in the SPDX licence list: give it as one, such as "
    "CC-BY-4.0, so that others and their tools can read it."
)
LICENCE_FOUND = (
    "The licence was looked up in the SPDX licence list: one the Free Software Foundation counts "
    "as free or the Open Source Initiative approves counts as open."
)
FORMATS_DESCRIBED = (
    "The Library of Congress describes the sustainability of {described} of the formats declared; "
    "its descriptions are cited for you to read, and decide no check."
)


@dataclass(frozen=True)
class Openness:
    """What looking up the licences and formats came to: the licences SPDX counts as open, the
    format descriptions found, the outcome of the licence lookup and the records cited."""

    licence_outcome: str | None = None
    open_licences: frozenset[str] = frozenset()
    format_descriptions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    records: tuple[ToolRecord, ...] = field(default=())


def look_up(
    tools: Tools | None, licences: Iterable[str | None], formats: Iterable[str]
) -> Openness:
    """Look up `licences` (the first is the record's own, which the outcome is about) in SPDX and
    `formats` in the Library of Congress's descriptions, each where it is granted."""
    listed = offers.offered(tools)
    wanted = list(dict.fromkeys(lic.strip() for lic in licences if lic and lic.strip()))
    outcome, open_ids, licence_records, said = _licences(tools, listed, wanted)
    found, format_records = _formats(tools, listed, formats)
    limitations = [*said]
    if found:
        limitations.append(FORMATS_DESCRIBED.format(described=_some(found, formats)))
    return Openness(
        outcome,
        open_ids,
        tuple(dict.fromkeys(str(r.content.get("fdd_id")) for r in format_records)),
        tuple(limitations),
        (*licence_records, *_unique(format_records)),
    )


def _licences(
    tools: Tools | None, listed: frozenset[tuple[str, str]], wanted: list[str]
) -> tuple[str | None, frozenset[str], list[ToolRecord], list[str]]:
    """The outcome for the first licence, the licences found open, the records and what to say."""
    if not wanted:
        return None, frozenset(), [], []
    if tools is None or (SPDX, GET_LICENCE) not in listed:
        return "not_asked", frozenset(), [], [LICENCE_NOT_ASKED]
    outcomes: list[str] = []
    open_ids: set[str] = set()
    records: list[ToolRecord] = []
    for licence in wanted:
        try:
            answer = tools.call(SPDX, GET_LICENCE, {"id": licence})
        except ToolGatewayError:
            outcomes.append("unavailable")
            continue
        if answer.is_error:
            outcomes.append("unavailable")
        elif not answer.records:
            outcomes.append("not_found")
        else:
            record = answer.records[0]
            records.append(record)
            outcomes.append("found")
            if record.content.get("isFsfLibre") or record.content.get("isOsiApproved"):
                open_ids.update(
                    {licence.lower(), str(record.content.get("licenseId", licence)).lower()}
                )
    said = {"unavailable": LICENCE_NOT_REACHED, "not_found": LICENCE_NOT_FOUND}
    first = outcomes[0]
    return first, frozenset(open_ids), records, [said.get(first, LICENCE_FOUND)]


def _formats(
    tools: Tools | None, listed: frozenset[tuple[str, str]], formats: Iterable[str]
) -> tuple[list[str], list[ToolRecord]]:
    """The media types the Library of Congress describes, and its descriptions."""
    if tools is None or (FDD, FIND_FORMATS) not in listed:
        return [], []
    described: list[str] = []
    records: list[ToolRecord] = []
    for media_type in dict.fromkeys(f.strip().lower() for f in formats if f.strip()):
        try:
            answer = tools.call(FDD, FIND_FORMATS, {"media_type": media_type})
        except ToolGatewayError:
            continue
        if not answer.is_error and answer.records:
            described.append(media_type)
            records.extend(answer.records)
    return described, records


def _unique(records: list[ToolRecord]) -> list[ToolRecord]:
    """`records` without a repeat of the same identifier."""
    return list({r.source_id: r for r in records}.values())


def _some(found: list[str], formats: Iterable[str]) -> str:
    declared = {f.strip().lower() for f in formats if f.strip()}
    return "all" if len(found) == len(declared) else f"{len(found)} of {len(declared)}"
