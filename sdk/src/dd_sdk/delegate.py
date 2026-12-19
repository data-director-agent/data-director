"""Delegation: an agent asks the harness to invoke another agent (docs/specs/orchestration.md).

An agent in grounding mode `delegation` never calls another agent directly. It calls
`ctx.delegate(agent_id, input)`, which sends an `InvocationRequest` back to the harness's A2A
endpoint with the grant token the conductor issued for this invocation. The harness runs the
child as an ordinary governed invocation (policy gate, input check, linter, store), records it
against the parent, and answers with the child envelope as the JSON the conductor stored.

`Delegated` carries the envelope and, computed here rather than by the agent, the grounding
reference and evidence item that cite it (`invocation:<child_id>`, `dd-envelope-json-v1`), so
a relayed reply cannot mis-cite what it relays.

A `DelegationGrant` is transport, not agent context: the harness's `RemoteAgent` writes it into
the request metadata and `dd_sdk.serve` reads it back to bind the agent's `delegate`. The agent
itself never sees it.
"""

from __future__ import annotations

import asyncio
import copy
import json
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Self
from urllib.parse import quote

import httpx
from a2a.client import Client, ClientConfig, create_client
from a2a.client import ClientFactory as A2AClientFactory
from a2a.client.card_resolver import parse_agent_card
from a2a.extensions.common import HTTP_EXTENSION_HEADER
from a2a.helpers import get_data_parts, get_text_parts, new_data_part
from a2a.types import AgentCard, Message, Role, SendMessageRequest, TaskState
from a2a.utils.constants import VERSION_HEADER
from google.protobuf.json_format import ParseError
from opentelemetry.trace import Tracer
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from dd_sdk.contract.classes import schemas_digest
from dd_sdk.contract.models import (
    Envelope,
    EvidenceItem,
    Frozen,
    GroundingRef,
    InvocationRequest,
    invocation_source_id,
    new_invocation_id,
    to_document,
)
from dd_sdk.evidence import ENVELOPE_CANONICALISATION, HASH_ALGORITHM, envelope_hash
from dd_sdk.tracing import ATTR_CONTENT_HASH, ATTR_SOURCE_ID, delegate_span
from dd_sdk.wire import (
    A2A_VERSION,
    CARD_PATH,
    ENVELOPE_JSON_ARTIFACT,
    MANIFEST_EXTENSION_URI,
    META_DELEGATE_URL,
    META_DELEGATION_TOKEN,
    META_TRACEPARENT,
    SCHEMAS_DIGEST_KEY,
    SCHEMAS_PATH,
    speaks_a2a,
)

DEFAULT_TIMEOUT_S = 60.0

ClientFactory = Callable[[str, float], httpx.AsyncClient]


@dataclass(frozen=True)
class DelegationGrant:
    """Where and with what token an agent may ask the harness to invoke another.

    Issued by the conductor to an agent in grounding mode delegation, for one invocation only.
    """

    url: str
    token: str

    def metadata(self) -> dict[str, str]:
        """The A2A message metadata that carries this grant to the agent."""
        return {META_DELEGATE_URL: self.url, META_DELEGATION_TOKEN: self.token}

    @classmethod
    def from_metadata(cls, metadata: dict[str, Any]) -> Self | None:
        """The grant a request's metadata carries, or None unless it has both a URL and a token."""
        url, token = metadata.get(META_DELEGATE_URL), metadata.get(META_DELEGATION_TOKEN)
        return cls(url=str(url), token=str(token)) if url and token else None


class DelegationRefused(Exception):
    """The harness would not run the delegated invocation, or could not be reached.

    A refusal is not a child outcome: a child that ran and failed comes back as a `Delegated`
    whose envelope says so. This is raised when no child envelope exists at all.
    """


@dataclass(frozen=True)
class Delegated:
    envelope: Envelope
    ref: GroundingRef
    evidence: EvidenceItem


def default_client(base_url: str, timeout_s: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=timeout_s)


def parse_card(card: dict[str, Any]) -> AgentCard:
    """The A2A `AgentCard` of a card document, which is left as it is."""
    return parse_agent_card(copy.deepcopy(card))


async def a2a_client(
    url: str,
    hc: httpx.AsyncClient,
    card: AgentCard | None = None,
    extensions: Iterable[str] = (),
) -> Client:
    """A non-streaming A2A client for the agent at `url`. Given the agent's `card`, which the
    caller already holds, it is built from that; otherwise the card is fetched from `url`.

    Each request says which A2A version it speaks (`A2A-Version`) and requests `extensions`
    (`A2A-Extensions`), the card extensions the caller depends on (dd_sdk.wire)."""
    hc.headers[VERSION_HEADER] = A2A_VERSION
    if requested := sorted(set(extensions)):
        hc.headers[HTTP_EXTENSION_HEADER] = ",".join(requested)
    config = ClientConfig(streaming=False, httpx_client=hc)
    if card is None:
        return await create_client(agent=url, client_config=config)
    return A2AClientFactory(config).create(card)


@dataclass(frozen=True)
class _CachedCard:
    etag: str
    document: dict[str, Any]
    a2a_card: AgentCard


@dataclass(frozen=True)
class _CachedSchemas:
    digest: str
    document: dict[str, Any]


# The last card read from each harness URL, kept across grants (a grant covers one invocation) and
# revalidated with `If-None-Match`, so an unchanged card costs a `304` (#1423).
_CARDS: dict[str, _CachedCard] = {}
# Each agent's schemas by (harness URL, agent id), kept while the card names the same digest, so
# they are fetched once per change, not once per grant (#1590).
_SCHEMAS: dict[tuple[str, str], _CachedSchemas] = {}
_CARDS_LOCK = threading.Lock()


@dataclass
class HarnessDelegate:
    """The `Delegate` `dd_sdk.serve` hands a delegation agent, bound to one grant."""

    grant: DelegationGrant
    parent: InvocationRequest
    tracer: Tracer
    timeout_s: float = DEFAULT_TIMEOUT_S
    client_factory: ClientFactory = default_client
    _card_document: dict[str, Any] | None = field(default=None, init=False, repr=False)
    _a2a_card: AgentCard | None = field(default=None, init=False, repr=False)

    def manifest(self) -> list[dict[str, Any]]:
        """The agents the harness's card lists (`MANIFEST_EXTENSION_URI`), without schemas."""
        return _manifest_from_card(self._harness_card())

    def schemas_of(self, agent_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Each agent's class schemas, keyed by agent id, as the harness serves them at
        `SCHEMAS_PATH`. Only those whose digest on the card differs from the copy held are
        fetched, and each is checked against that digest."""
        entries = {str(e.get("agent_id")): e for e in self.manifest()}
        wanted: dict[str, str] = {}
        for agent_id in agent_ids:
            digest = (entries.get(agent_id) or {}).get(SCHEMAS_DIGEST_KEY)
            if not isinstance(digest, str):
                raise DelegationRefused(f"the harness card names no schemas for {agent_id!r}")
            wanted[agent_id] = digest
        with _CARDS_LOCK:
            held = {a: _SCHEMAS.get((self.grant.url, a)) for a in wanted}
        found = {a: c.document for a, c in held.items() if c is not None and c.digest == wanted[a]}
        missing = {a: d for a, d in wanted.items() if a not in found}
        if missing:
            try:
                found.update(asyncio.run(self._schemas(missing)))
            except (httpx.HTTPError, TimeoutError, ValueError) as exc:
                raise DelegationRefused(
                    f"cannot read agents' schemas from {self.grant.url}: {exc!r}"
                ) from exc
        return {a: found[a] for a in wanted}

    async def _schemas(self, wanted: dict[str, str]) -> dict[str, dict[str, Any]]:
        async with asyncio.timeout(self.timeout_s):
            async with self.client_factory(self.grant.url, self.timeout_s) as hc:
                documents = await asyncio.gather(
                    *(self._agent_schemas(hc, a, d) for a, d in wanted.items())
                )
        return dict(zip(wanted, documents, strict=True))

    async def _agent_schemas(
        self, hc: httpx.AsyncClient, agent_id: str, digest: str
    ) -> dict[str, Any]:
        response = await hc.get(SCHEMAS_PATH.format(agent_id=quote(agent_id, safe="")))
        response.raise_for_status()
        document = response.json()
        if not isinstance(document, dict) or schemas_digest(document) != digest:
            raise ValueError(f"the schemas of {agent_id!r} do not match the card's digest")
        with _CARDS_LOCK:
            _SCHEMAS[(self.grant.url, agent_id)] = _CachedSchemas(digest, document)
        return document

    def _harness_card(self) -> dict[str, Any]:
        """The harness's card, read once per grant and used for every call under it. Across grants
        the last copy is revalidated, not downloaded again, while the harness's ETag matches."""
        if self._card_document is None:
            try:
                cached = asyncio.run(self._card())
            except (httpx.HTTPError, TimeoutError, ValueError, ParseError) as exc:
                raise DelegationRefused(
                    f"cannot read the harness card at {self.grant.url}: {exc!r}"
                ) from exc
            if not speaks_a2a(cached.document):
                raise DelegationRefused(
                    f"the harness at {self.grant.url} offers no JSON-RPC interface "
                    f"for A2A {A2A_VERSION}"
                )
            self._a2a_card = cached.a2a_card
            self._card_document = cached.document
        return self._card_document

    async def _card(self) -> _CachedCard:
        with _CARDS_LOCK:
            known = _CARDS.get(self.grant.url)
        headers = {"If-None-Match": known.etag} if known else {}
        async with asyncio.timeout(self.timeout_s):
            async with self.client_factory(self.grant.url, self.timeout_s) as hc:
                response = await hc.get(CARD_PATH, headers=headers)
                if known is not None and response.status_code == httpx.codes.NOT_MODIFIED:
                    return known
                response.raise_for_status()
                card: dict[str, Any] = response.json()
        fresh = _CachedCard(
            etag=response.headers.get("etag", ""), document=card, a2a_card=parse_card(card)
        )
        if fresh.etag:
            with _CARDS_LOCK:
                _CARDS[self.grant.url] = fresh
        return fresh

    def __call__(self, agent_id: str, input: Frozen) -> Delegated:
        request = InvocationRequest(
            agent_id=agent_id,
            conversation_id=self.parent.conversation_id,
            input=input,
        )
        with delegate_span(self.tracer, agent_id) as span:
            carrier: dict[str, str] = {}
            TraceContextTextMapPropagator().inject(carrier)
            metadata = {
                META_DELEGATION_TOKEN: self.grant.token,
                META_TRACEPARENT: carrier.get(META_TRACEPARENT, ""),
            }
            self._harness_card()
            try:
                response = asyncio.run(self._send(to_document(request), metadata))
            except (httpx.HTTPError, TimeoutError) as exc:
                raise DelegationRefused(f"harness at {self.grant.url}: {exc!r}") from exc
            document = _envelope_document(response)
            content_hash = envelope_hash(document)
            source_id = invocation_source_id(str(document.get("invocation_id")))
            span.set_attribute(ATTR_SOURCE_ID, source_id)
            span.set_attribute(ATTR_CONTENT_HASH, content_hash)
        try:
            envelope = Envelope.model_validate(document)
        except ValueError as exc:
            raise DelegationRefused(f"the harness returned a malformed envelope: {exc}") from exc
        return Delegated(
            envelope=envelope,
            ref=GroundingRef(source_id=source_id, content_hash=content_hash),
            evidence=EvidenceItem(
                source_id=source_id,
                retrieved_at=datetime.now(UTC),
                hash_algorithm=HASH_ALGORITHM,
                canonicalisation=ENVELOPE_CANONICALISATION,
                content_hash=content_hash,
            ),
        )

    async def _send(self, request_doc: dict[str, Any], metadata: dict[str, str]) -> Any:
        async with asyncio.timeout(self.timeout_s):
            async with self.client_factory(self.grant.url, self.timeout_s) as hc:
                client = await a2a_client(self.grant.url, hc, self._a2a_card)
                message = Message(
                    role=Role.ROLE_USER,
                    parts=[new_data_part(request_doc)],
                    message_id=new_invocation_id(),
                    metadata=metadata,
                )
                last = None
                async for response in client.send_message(SendMessageRequest(message=message)):
                    last = response
                return last


def _manifest_from_card(card: dict[str, Any]) -> list[dict[str, Any]]:
    for ext in (card.get("capabilities") or {}).get("extensions") or []:
        if ext.get("uri") == MANIFEST_EXTENSION_URI:
            agents = (ext.get("params") or {}).get("agents")
            if isinstance(agents, list):
                return [a for a in agents if isinstance(a, dict)]
    raise DelegationRefused(f"the harness card does not declare {MANIFEST_EXTENSION_URI}")


def _envelope_document(response: Any) -> dict[str, Any]:
    task = getattr(response, "task", None)
    if task is None:
        raise DelegationRefused("the harness returned no task")
    if task.status.state != TaskState.TASK_STATE_COMPLETED:
        detail = _failure_detail(task) or TaskState.Name(task.status.state)
        raise DelegationRefused(f"the harness refused the delegation: {detail}")
    for artifact in task.artifacts:
        if artifact.name == ENVELOPE_JSON_ARTIFACT:
            texts = get_text_parts(artifact.parts)
            if len(texts) == 1:
                document: dict[str, Any] = json.loads(texts[0])
                return document
    raise DelegationRefused(f"the harness returned no {ENVELOPE_JSON_ARTIFACT} artifact")


def _failure_detail(task: Any) -> str | None:
    message = task.status.message if task.status.HasField("message") else None
    if message is None:
        return None
    for part in get_data_parts(message.parts):
        if isinstance(part, dict) and "error" in part:
            return str(part["error"])
    text = get_text_parts(message.parts)
    return " ".join(text) if text else None
