"""An agent that runs in another process, reached over A2A (docs/specs/agents.md).

`RemoteAgent.call` sends the `InvocationRequest` with the conductor's `input_ref`, `input_hash`,
`traceparent` and, for a delegation agent, its `DelegationGrant` (docs/specs/orchestration.md),
waits for the task to finish, and returns `Received`: the agent's `AgentResult` and, beside it, the
spans the agent recorded. The conductor imports those spans into its trace before linting.
`RemoteAgent` deliberately has no `Agent.run`, so there is no way to take the result and leave the
spans behind. Nothing here decides whether the result is acceptable; the conductor's input check,
payload check and grounding linter do.

`from_url` reads the agent card and rebuilds the `AgentSpec` from the Data Director extension:
the class schemas it carries, pinned by digest, and the contract version (docs/specs/contract.md).
Each call is made from that card, so the card is read once, not once per call.

Each call opens its own event loop (`asyncio.run`): the conductor is synchronous, and every
transport already calls it from a worker thread. `client_factory` gives the httpx client for one
call; tests pass one bound to an in-process ASGI app, so the A2A wire is exercised without a
network.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from a2a.helpers import get_data_parts, get_text_parts, new_data_part
from a2a.types import AgentCard, Message, Role, SendMessageRequest, TaskState
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from dd_sdk.agent import AgentResult, AgentSpec, RunContext, SpecError, spec_from_description
from dd_sdk.contract.models import InvocationRequest, new_invocation_id, to_document
from dd_sdk.delegate import DelegationGrant, a2a_client, parse_card
from dd_sdk.tools import ToolsGrant
from dd_sdk.tracing import records_from_jsonl
from dd_sdk.wire import (
    A2A_BINDING,
    A2A_VERSION,
    ARTIFACT_NAME,
    CARD_PATH,
    EXTENSION_URI,
    META_INPUT_HASH,
    META_INPUT_REF,
    META_MODEL_GRANT,
    META_SETTINGS,
    META_TRACEPARENT,
    WireError,
    reply_from_document,
    speaks_a2a,
)

DEFAULT_TIMEOUT_S = 60.0

ClientFactory = Callable[[str, float], httpx.AsyncClient]


class RemoteAgentError(Exception):
    """The agent could not be reached, failed its task, or answered outside the contract."""


def default_client(base_url: str, timeout_s: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=timeout_s)


@dataclass(frozen=True)
class Received:
    """What came back from one invocation: the agent's result and the spans it recorded, as
    `ReadableSpan.to_json` documents. An in-process agent's spans are already in the conductor's
    trace, so it has none here."""

    result: AgentResult
    spans: tuple[dict[str, Any], ...] = ()


def spec_from_card(card: dict[str, Any]) -> AgentSpec:
    """The `AgentSpec` an agent card declares through the Data Director extension. A card that
    offers no JSON-RPC interface at the A2A version the harness speaks (`A2A_VERSION`) is refused
    here, when the registry is read, rather than at the agent's first call."""
    extensions = (card.get("capabilities") or {}).get("extensions") or []
    declared = next((ext for ext in extensions if ext.get("uri") == EXTENSION_URI), None)
    if declared is None:
        raise SpecError(f"agent card {card.get('name')!r} does not declare {EXTENSION_URI}")
    if not speaks_a2a(card):
        raise SpecError(
            f"agent card {card.get('name')!r} offers no {A2A_BINDING} interface "
            f"for A2A {A2A_VERSION}"
        )
    return spec_from_description(declared.get("params") or {})


@dataclass
class RemoteAgent:
    spec: AgentSpec
    url: str
    timeout_s: float = DEFAULT_TIMEOUT_S
    client_factory: ClientFactory = default_client
    card: dict[str, Any] | None = None
    # Whether the operator states that this agent calls its models through the model broker
    # (`model_broker` in `agents.yaml`, docs/specs/model-accounts.md, invariant 14). Never read
    # from the agent's card: the agent's own claim does not decide who pays.
    model_broker: bool = False
    # `card` as A2A reads it, parsed on first use: each call is built from it rather than
    # fetching the card again.
    _a2a_card: AgentCard | None = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def from_url(
        cls,
        url: str,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        client_factory: ClientFactory = default_client,
        *,
        model_broker: bool = False,
    ) -> RemoteAgent:
        """Read the card at `url`. Raises `RemoteAgentError` if it cannot be read, `SpecError`
        if it does not describe a Data Director agent this contract admits. `model_broker` is the
        operator's statement that the agent calls its models through the model broker."""

        async def fetch() -> dict[str, Any]:
            async with client_factory(url, timeout_s) as hc:
                response = await hc.get(CARD_PATH)
                response.raise_for_status()
                card: dict[str, Any] = response.json()
                return card

        try:
            card = asyncio.run(fetch())
        except (httpx.HTTPError, ValueError) as exc:
            raise RemoteAgentError(f"cannot read the agent card at {url}: {exc}") from exc
        return cls(
            spec=spec_from_card(card),
            url=url,
            timeout_s=timeout_s,
            client_factory=client_factory,
            card=card,
            model_broker=model_broker,
        )

    def call(
        self,
        request: InvocationRequest,
        ctx: RunContext,
        grant: DelegationGrant | None = None,
        *,
        model_grant: str | None = None,
        tools_grant: ToolsGrant | None = None,
    ) -> Received:
        """Send `request` to the agent. `grant` is a delegation agent's callback; `model_grant` the
        grant for its model calls (docs/specs/model-accounts.md); `tools_grant` its way to the
        tool gateway (docs/specs/agents.md). Each travels only in the A2A message's metadata."""
        carrier: dict[str, str] = {}
        TraceContextTextMapPropagator().inject(carrier)  # the conductor's current span
        metadata: dict[str, Any] = {
            META_INPUT_REF: ctx.input_ref,
            META_INPUT_HASH: ctx.input_hash,
            META_TRACEPARENT: carrier.get(META_TRACEPARENT, ""),
        }
        if grant is not None:  # a delegation agent's callback (docs/specs/orchestration.md)
            metadata |= grant.metadata()
        if tools_grant is not None:
            metadata |= tools_grant.metadata()
        if model_grant is not None:
            metadata[META_MODEL_GRANT] = model_grant
        # The agent's settings under the profile (docs/specs/policy-and-identity.md).
        if ctx.settings:
            metadata[META_SETTINGS] = dict(ctx.settings)
        try:
            body = asyncio.run(self._send(to_document(request), metadata))
        except (httpx.HTTPError, TimeoutError) as exc:
            raise RemoteAgentError(f"{self.spec.agent_id} at {self.url}: {exc!r}") from exc
        return self._parse(body)

    async def _send(self, request_doc: dict[str, Any], metadata: dict[str, Any]) -> Any:
        async with asyncio.timeout(self.timeout_s):
            async with self.client_factory(self.url, self.timeout_s) as hc:
                # Not streamed: the policy gate, grounding linter and source check judge the
                # whole envelope, so the conductor waits for the agent's finished reply and
                # nothing reaches a person before those checks have run. Streaming text to the
                # shell is a separate matter, TODO(#159).
                client = await a2a_client(
                    self.url, hc, self._parsed_card(), extensions=[EXTENSION_URI]
                )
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

    def _parsed_card(self) -> AgentCard | None:
        if self._a2a_card is None and self.card is not None:
            self._a2a_card = parse_card(self.card)
        return self._a2a_card

    def _parse(self, response: Any) -> Received:
        agent_id = self.spec.agent_id
        task = getattr(response, "task", None)
        if task is None:
            raise RemoteAgentError(f"{agent_id} returned no task")
        if task.status.state != TaskState.TASK_STATE_COMPLETED:
            state = TaskState.Name(task.status.state)
            raise RemoteAgentError(
                _failure_detail(task) or f"{agent_id} task ended in {state}, not completed"
            )
        artifacts = [a for a in task.artifacts if a.name == ARTIFACT_NAME]
        if len(artifacts) != 1:
            raise RemoteAgentError(
                f"{agent_id} returned {len(artifacts)} {ARTIFACT_NAME} artifacts"
            )
        parts = get_data_parts(artifacts[0].parts)
        if len(parts) != 1 or not isinstance(parts[0], dict):
            raise RemoteAgentError(f"{agent_id} returned a malformed {ARTIFACT_NAME} artifact")
        try:
            result, spans = reply_from_document(parts[0])
            records_from_jsonl(list(spans))  # every span must be readable by the linter
        except (WireError, KeyError, ValueError, TypeError) as exc:
            raise RemoteAgentError(f"{agent_id}: {exc}") from exc
        return Received(result, spans)


def _failure_detail(task: Any) -> str | None:
    message = task.status.message if task.status.HasField("message") else None
    if message is None:
        return None
    for part in get_data_parts(message.parts):
        if isinstance(part, dict) and "error" in part:
            return str(part["error"])
    text = get_text_parts(message.parts)
    return " ".join(text) if text else None
