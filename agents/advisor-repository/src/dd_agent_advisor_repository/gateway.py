"""Where FAIRsharing's database records come from: the FAIRsharing tool server through the
harness's tool gateway, or the committed snapshot (docs/specs/agents.md, Tools; #1619).

The agent never asks FAIRsharing itself. When the deployment grants it the `fairsharing` server
(the profile's `tool_servers`), each record re3data cross-references is read with
`get_record` through the gateway, and the candidate cites the record the conductor recorded
(`tool:fairsharing/<id>`, `dd_sdk.tools.ToolRecord`), with no span of the agent's own. With no
grant, the committed snapshot answers, under a `retrieval` span as before, and the statement says
so. When the server fails, the snapshot answers for the rest of the run, marked stale, and the
statement says why. A record the server does not have is a miss, not a failure.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from dd_agent_advisor_repository.records import FAIRSHARING_DOI_PREFIX, DatabaseRecord
from dd_agent_advisor_repository.retrieve import Databases
from dd_sdk.agent import RunContext
from dd_sdk.contract.models import EvidenceItem, GroundingRef
from dd_sdk.evidence import DOCUMENT_CANONICALISATION, HASH_ALGORITHM
from dd_sdk.registry import RegistryUnavailable, SnapshotRef
from dd_sdk.tools import ToolGatewayError, ToolRecord, Tools, ToolUse
from dd_sdk.tracing import retrieval_span

SERVER = "fairsharing"
TOOL = "get_record"
USES = (ToolUse(SERVER, (TOOL,)),)
# How the statement names a record read through the gateway, beside the registries' copies.
GATEWAY_REF = SnapshotRef(label="tool:fairsharing")

NOT_GRANTED = (
    " FAIRsharing's records are from its committed snapshot, not FAIRsharing itself: this "
    "deployment grants the adviser no FAIRsharing tool server."
)
FALLBACK = (
    " FAIRsharing could not be asked through the tool gateway ({why}), so its records are from "
    "the committed snapshot, marked stale."
)


def offered(tools: Tools | None) -> bool:
    """Whether the gateway lists FAIRsharing's `get_record` for this run."""
    if tools is None:
        return False
    try:
        listed = tools.listed()
    except ToolGatewayError:
        return False
    return f"{SERVER}.{TOOL}" in {str(t.get("name")) for t in listed}


def _text(content: dict[str, Any], key: str) -> str | None:
    value = content.get(key)
    return value if isinstance(value, str) and value else None


def _texts(content: dict[str, Any], key: str) -> list[str]:
    value = content.get(key)
    return [str(v) for v in value] if isinstance(value, list) else []


def database(content: dict[str, Any]) -> DatabaseRecord | None:
    """The server's record (`get_record`'s `records[0]`) as the agent assesses it. None for one
    with no FAIRsharing DOI, which is no database record re3data could cross-reference."""
    doi = _text(content, "doi")
    name = _text(content, "name")
    if not name or not doi or not doi.startswith(FAIRSHARING_DOI_PREFIX):
        return None
    return DatabaseRecord(
        fairsharing_id=str(content["id"]),
        doi=doi,
        name=name,
        abbreviation=_text(content, "abbreviation"),
        status=_text(content, "status"),
        homepage=_text(content, "homepage"),
        subjects=_texts(content, "subjects"),
        access_condition=_text(content, "access_condition"),
        access_notes=_text(content, "access_notes"),
        deposition_condition=_text(content, "deposition_condition"),
        deposition_notes=_text(content, "deposition_notes"),
        curation=_text(content, "curation"),
        pre_publication_review=_text(content, "pre_publication_review"),
        re3data_ids=_texts(content, "re3data_ids"),
    )


class Found:
    """The FAIRsharing records one run read, and the route each came by."""

    def __init__(self, snapshot: Databases | None, tools: Tools | None) -> None:
        self.snapshot = snapshot
        self.tools = tools if offered(tools) else None
        self.granted = self.tools is not None
        # Each record with the copy that answered for it, keyed by the identifier as re3data
        # wrote it, which may differ in case from the record's own (#741).
        self.records: dict[str, tuple[DatabaseRecord, SnapshotRef]] = {}
        # The gateway's record for each record it answered, by the record's own identifier.
        self.recorded: dict[str, ToolRecord] = {}
        self.failed: str | None = None
        self.snapshot_down = False

    def fetch(self, fairsharing_id: str) -> None:
        """Read the record for `fairsharing_id`, if not yet read: from the gateway when it is
        granted and has not failed, else from the snapshot."""
        if fairsharing_id in self.records:
            return
        if self.tools is not None:
            records, self.failed = self._call(self.tools, fairsharing_id)
            if self.failed is None:
                self._keep(fairsharing_id, records)
                return
            self.tools = None  # the snapshot answers for the rest of the run
        self._from_snapshot(fairsharing_id)

    @staticmethod
    def _call(tools: Tools, fairsharing_id: str) -> tuple[tuple[ToolRecord, ...], str | None]:
        """The records the server returned, or why it could not be asked."""
        try:
            outcome = tools.call(SERVER, TOOL, {"id": fairsharing_id})
        except ToolGatewayError as error:
            return (), f"the gateway refused the call: {error}"
        if outcome.is_error:
            return (), "the server answered with an error"
        return outcome.records, None

    def _keep(self, fairsharing_id: str, records: tuple[ToolRecord, ...]) -> None:
        for record in records[:1]:
            found = database(dict(record.content))
            if found is not None:
                self.records[fairsharing_id] = (found, GATEWAY_REF)
                self.recorded[found.fairsharing_id] = record

    def _from_snapshot(self, fairsharing_id: str) -> None:
        if self.snapshot is None or self.snapshot_down:
            return
        try:
            found = self.snapshot.fetch(fairsharing_id)
        except RegistryUnavailable:
            self.snapshot_down = True
            return
        if found is not None:
            ref = self.snapshot.snapshot_ref()
            stale = self.failed is not None
            self.records[fairsharing_id] = (found, SnapshotRef(label=ref.label, stale=stale))

    def get(self, fairsharing_id: str | None) -> DatabaseRecord | None:
        pair = self.records.get(fairsharing_id or "")
        return pair[0] if pair else None

    def refs(self) -> set[str]:
        return {ref.as_string() for _, ref in self.records.values()}

    def spans(self, ctx: RunContext) -> None:
        """A retrieval span for each record read from the snapshot. A record the gateway returned
        is recorded by the conductor, and a span of the agent's own would count for nothing
        (docs/specs/grounding.md, invariant 15)."""
        for found, _ in self.records.values():
            if found.fairsharing_id not in self.recorded:
                with retrieval_span(ctx.tracer, found.fairsharing_id, found.content_hash()):
                    pass

    def ref(self, found: DatabaseRecord) -> GroundingRef:
        if (record := self.recorded.get(found.fairsharing_id)) is not None:
            return record.ref()
        return GroundingRef(source_id=found.fairsharing_id, content_hash=found.content_hash())

    def evidence(self, cited: set[str], now: datetime) -> list[EvidenceItem]:
        """The evidence for each record a candidate cites, once each."""
        out: dict[str, EvidenceItem] = {}
        for _, (found, ref) in sorted(self.records.items()):
            item = self._evidence(found, ref, now)
            if item.source_id in cited:
                out.setdefault(item.source_id, item)
        return list(out.values())

    def _evidence(self, found: DatabaseRecord, ref: SnapshotRef, now: datetime) -> EvidenceItem:
        if (record := self.recorded.get(found.fairsharing_id)) is not None:
            return record.evidence()
        return EvidenceItem(
            source_id=found.fairsharing_id,
            source_uri=found.source_uri,
            retrieved_at=ref.retrieved_at or now,
            snapshot_ref=ref.as_string(),
            hash_algorithm=HASH_ALGORITHM,
            canonicalisation=DOCUMENT_CANONICALISATION,
            content_hash=found.content_hash(),
            content=found.document(),
        )

    def said(self) -> str:
        """What the statement says of the route, when a record was read from the snapshot."""
        if not any(f.fairsharing_id not in self.recorded for f, _ in self.records.values()):
            return ""
        if self.failed is not None:
            return FALLBACK.format(why=self.failed)
        return "" if self.granted else NOT_GRANTED
