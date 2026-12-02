"""A published record's registered metadata, resolved through the harness's tool gateway
(docs/specs/agents.md, Tools; #704).

The card declares the PID resolver's DOI tools (mcp-pid/README.md): `datacite.get_doi`, then
`crossref.get_doi`, since each agency holds only the DOIs it registered. Whether they may be called
is the deployment's choice: its tool configuration lists the servers and its profile grants them
to this agent.

A record found is mapped onto the fields the rule table checks (`registered`), so that each check
is made on what the registry holds, which is what others see, rather than on what the researcher
typed. A field the agency does not give at all (Crossref gives no subjects, formats or creator
identifiers) is taken from what was given, and each check says which it was made on. Where the
two disagree, the report lists it (`differences`).

Every way of not resolving is an outcome the report states, never an exception: no server
granted, an identifier that is not a DOI, a DOI neither agency holds, or a gateway or registry
that fails.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from dd_agent_advisor_fairness import offers
from dd_agent_advisor_fairness.classes import PublishedRecord
from dd_agent_advisor_fairness.rules import DOI
from dd_sdk.tools import ToolGatewayError, ToolRecord, Tools, ToolUse

TOOL = "get_doi"
SERVERS = ("datacite", "crossref")
USES = tuple(ToolUse(server, (TOOL,)) for server in SERVERS)
NAMES = {"datacite": "DataCite", "crossref": "Crossref"}
RESOLVER = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/")

# The fields of `PublishedRecord` that each agency's DOI record gives.
SHARED_FIELDS = frozenset(
    {"identifier", "title", "creators", "licence", "related_identifiers", "access_protocol"}
)
AGENCY_FIELDS = {
    "DataCite": SHARED_FIELDS | {"keywords", "formats", "creator_identifiers"},
    "Crossref": SHARED_FIELDS,
}
# Licence URIs a registry may give in place of an SPDX identifier, by their path.
LICENCE_URIS = {
    "creativecommons.org/licenses/by/4.0": "CC-BY-4.0",
    "creativecommons.org/licenses/by-sa/4.0": "CC-BY-SA-4.0",
    "creativecommons.org/publicdomain/zero/1.0": "CC0-1.0",
    "opendatacommons.org/licenses/by/1-0": "ODC-By-1.0",
    "opendatacommons.org/licenses/odbl/1-0": "ODbL-1.0",
    "opendatacommons.org/licenses/pddl/1-0": "PDDL-1.0",
}

NOT_ASKED = (
    "The identifier was not resolved: this deployment grants no DOI resolver, so only the "
    "metadata given here were checked."
)
NOT_DOI = (
    "The identifier was not resolved: only a DOI is looked up, so only the metadata given here "
    "were checked."
)
NOT_FOUND = (
    "The DOI was not found by {servers}, so only the metadata given here were checked: check it "
    "for a typing error."
)
NOT_REACHED = (
    "The DOI could not be looked up through {servers}, so only the metadata given here were "
    "checked."
)
RESOLVED = (
    "The checks were made on the record {agency} holds for the DOI, which is what others see. "
    "To change it, submit the change to the repository, which updates the registration."
)
PARTLY = (
    "{agency} gives no {fields}, so those checks were made on the metadata given here, which "
    "were not checked against the published record."
)


@dataclass(frozen=True)
class Resolved:
    """What resolving the identifier came to: the outcome, the registered record mapped onto the
    checked fields, which fields came from it, and the record cited."""

    outcome: str
    limitation: str
    record: PublishedRecord | None = None
    registered_fields: frozenset[str] = frozenset()
    differences: tuple[str, ...] = ()
    records: tuple[ToolRecord, ...] = field(default=())


def resolve(tools: Tools | None, given: PublishedRecord) -> Resolved:
    """`given` as the registry holds it, or why it could not be resolved."""
    doi = bare(given.identifier)
    if doi is None:
        return Resolved("not_doi", NOT_DOI)
    listed = offers.offered(tools)
    servers = tuple(s for s in SERVERS if (s, TOOL) in listed)
    if tools is None or not servers:
        return Resolved("not_asked", NOT_ASKED)
    failed = []
    for server in servers:
        try:
            outcome = tools.call(server, TOOL, {"doi": doi})
        except ToolGatewayError:
            failed.append(server)
            continue
        if outcome.is_error:
            failed.append(server)
            continue
        if outcome.records:
            return _found(given, outcome.records[0])
    if len(failed) == len(servers):
        return Resolved(
            "unavailable",
            NOT_REACHED.format(servers=_listed([NAMES.get(s, s) for s in failed], "and")),
        )
    return Resolved(
        "not_found", NOT_FOUND.format(servers=_listed([NAMES.get(s, s) for s in servers]))
    )


def bare(identifier: str | None) -> str | None:
    """`identifier` as a bare, lower-case DOI, or None if it is not one."""
    if identifier is None or not DOI.match(identifier.strip()):
        return None
    doi = identifier.strip()
    for prefix in (*RESOLVER, "doi:"):
        if doi.lower().startswith(prefix):
            doi = doi[len(prefix) :]
    return doi.strip().lower()


def _found(given: PublishedRecord, record: ToolRecord) -> Resolved:
    content = record.content
    agency = str(content.get("agency") or "the registry")
    fields = AGENCY_FIELDS.get(agency, SHARED_FIELDS)
    registered = registered_record(content)
    kept = {
        name: getattr(given, name) for name in PublishedRecord.model_fields if name not in fields
    }
    merged = registered.model_copy(update={k: v for k, v in kept.items() if k != "schema_class"})
    limitation = RESOLVED.format(agency=agency)
    if missing := sorted(AGENCY_FIELDS["DataCite"] - fields):
        limitation += " " + PARTLY.format(
            agency=agency, fields=_listed([f.replace("_", " ") for f in missing])
        )
    return Resolved(
        "resolved",
        limitation,
        merged,
        frozenset(fields),
        differences(given, registered, fields),
        (record,),
    )


def registered_record(content: Mapping[str, Any]) -> PublishedRecord:
    """A DOI record (mcp-pid's `DoiRecord`) as the fields the rule table checks."""
    url = _text(content.get("url"))
    return PublishedRecord(
        identifier=_text(content.get("doi")),
        title=_text(content.get("title")),
        licence=licence(_texts(content.get("licences"))),
        keywords=_texts(content.get("subjects")),
        creators=_texts(content.get("creators")),
        creator_identifiers=_texts(content.get("creator_identifiers")),
        formats=_texts(content.get("formats")),
        related_identifiers=[
            str(r["identifier"])
            for r in content.get("related") or []
            if isinstance(r, Mapping) and r.get("identifier")
        ],
        access_protocol=urlsplit(url).scheme or None if url else None,
    )


def licence(licences: list[str]) -> str | None:
    """The first licence, as an SPDX identifier where it is a licence URI this module knows."""
    if not licences:
        return None
    first = licences[0]
    parts = urlsplit(first)
    if parts.netloc:
        path = f"{parts.netloc.removeprefix('www.')}{parts.path}".rstrip("/")
        for known, spdx in LICENCE_URIS.items():
            if path == known or path.startswith(f"{known}/"):
                return spdx
    return first


def differences(
    given: PublishedRecord, registered: PublishedRecord, fields: frozenset[str]
) -> tuple[str, ...]:
    """The fields in which what the researcher gave and what the registry holds disagree: a title
    or licence that differs, or creators, keywords or formats given that the registered record
    does not hold. A field the researcher left empty, or the agency does not give, is not
    compared. The values themselves are in the records cited."""
    found: list[str] = []
    for name in ("title", "licence"):
        mine, theirs = getattr(given, name), getattr(registered, name)
        if name in fields and mine and _norm(mine) != _norm(theirs or ""):
            found.append(name)
    for name in ("creators", "keywords", "formats"):
        mine_items, theirs_items = getattr(given, name), getattr(registered, name)
        if name not in fields or not mine_items:
            continue
        key = _person if name == "creators" else _norm
        held = {key(v) for v in theirs_items}
        if any(key(v) not in held for v in mine_items):
            found.append(name)
    return tuple(found)


def _norm(value: str) -> str:
    return " ".join(value.split()).casefold()


def _person(name: str) -> str:
    """A person's name with its parts in order, so that "Doe, Jane" and "Jane Doe" match."""
    return " ".join(sorted(re.findall(r"\w+", name.casefold())))


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _texts(value: Any) -> list[str]:
    return [v.strip() for v in value or [] if isinstance(v, str) and v.strip()]


def _listed(items: Sequence[str], joiner: str = "or") -> str:
    """`items` in prose, the last joined by `joiner`: "a, b or c"."""
    *rest, last = items
    return f"{', '.join(rest)} {joiner} {last}" if rest else last
