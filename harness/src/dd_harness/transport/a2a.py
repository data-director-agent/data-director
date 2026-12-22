"""A2A JSON-RPC binding (docs/specs/transport.md). The only importer of `a2a`
(docs/specs/dependencies.md).

The request is an `InvocationRequest` carried as a data part of the user message; the response is
the `Envelope` carried as a data part of the task's single artifact. Whom the invocation acts for
comes from the `Authenticator`, given the HTTP request's headers, never from the message
(docs/specs/policy-and-identity.md); a delegation callback acts for its parent's principal, whoever
sent it. Routes built without an authenticator accept delegation callbacks only, so a server that
exists to receive them (the app's, #129) is not also a way in for anyone else. `a2a-sdk` 1.x is
protobuf-based, so documents cross as `google.protobuf.Struct` values via the SDK helpers.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from a2a.helpers import (
    get_data_parts,
    new_data_part,
    new_task_from_user_message,
    new_text_part,
)
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers.response_helpers import agent_card_to_dict
from a2a.server.routes import create_jsonrpc_routes
from a2a.server.tasks import TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentInterface,
    AgentSkill,
)
from google.protobuf.json_format import MessageToDict
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute, Route

from dd_harness.conductor import Conductor, UnknownAgent
from dd_harness.identity import Authenticator, IdentityError, Unauthenticated, record_refusal
from dd_harness.policy import PolicyError
from dd_harness.registry import Registered
from dd_sdk.contract.models import InvocationRequest, to_document
from dd_sdk.contract.problem import unauthenticated
from dd_sdk.contract.validate import ContractViolation
from dd_sdk.manifest import manifest_entry, schemas_digest, schemas_document
from dd_sdk.serve import request_handler
from dd_sdk.wire import (
    A2A_BINDING,
    A2A_VERSION,
    ENVELOPE_JSON_ARTIFACT,
    MANIFEST_EXTENSION_URI,
    META_DELEGATION_TOKEN,
    META_TRACEPARENT,
    SCHEMAS_PATH,
)

AGENT_CARD_WELL_KNOWN_PATH = "/.well-known/agent-card.json"


def agent_card(conductor: Conductor, base_url: str) -> AgentCard:
    """The harness's card. One skill per registered agent, and the manifest extension that a
    delegation agent routes from: each agent's `manifest_entry(spec)`, which names its schemas by
    digest and leaves them to `schemas_route` (docs/specs/orchestration.md)."""
    manifest = [manifest_entry(registered.spec) for registered in _registered(conductor)]
    skills = [
        AgentSkill(
            id=entry["agent_id"],
            name=entry["agent_id"],
            description=entry["description"],
            tags=[
                "data-director",
                f"grounding:{entry['grounding_mode']}",
                *(f"accepts:{name}" for name in entry["accepts"]),
            ],
        )
        for entry in manifest
    ]
    return AgentCard(
        name="Data Director Harness",
        description=(
            "The harness of the reference implementation of the RDA Data Director Blueprint. "
            "Send an InvocationRequest "
            "as a data part; receive an Envelope as a data artifact. Every envelope requires "
            "human review."
        ),
        version="0.1.0",
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        capabilities=AgentCapabilities(
            # One reply per request, as for agents: the envelope is complete and checked before
            # it is sent. TODO(#159) covers streaming replies to the shell.
            streaming=False,
            extensions=[
                AgentExtension(
                    uri=MANIFEST_EXTENSION_URI,
                    description=(
                        "The agents this harness may invoke (dd_sdk.manifest.manifest_entry each); "
                        f"each agent's schemas are at {SCHEMAS_PATH}."
                    ),
                    params={"agents": manifest},
                    # Not required: a client may invoke an agent the card lists as a skill
                    # without reading the manifest. A delegation agent, which routes from it,
                    # depends on it and reads it from the card (dd_sdk.delegate).
                    required=False,
                )
            ],
        ),
        supported_interfaces=[
            AgentInterface(
                protocol_binding=A2A_BINDING,
                url=base_url.rstrip("/") + "/a2a",
                protocol_version=A2A_VERSION,
            )
        ],
        skills=skills,
    )


DELEGATED_ONLY = (
    "this endpoint accepts only a delegation agent's callback under a live grant "
    "(docs/specs/orchestration.md)"
)


class ConductorExecutor(AgentExecutor):
    """Runs one A2A request through the conductor. With no `authenticator`, a request that
    carries no delegation token is refused before the conductor sees it."""

    def __init__(self, conductor: Conductor, authenticator: Authenticator | None) -> None:
        self.conductor = conductor
        self.authenticator = authenticator

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        message = context.message
        if message is None:
            raise ValueError("A2A request carried no message")
        task = context.current_task or new_task_from_user_message(message)
        if not context.current_task:
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.start_work()

        inputs: list[Any] = get_data_parts(message.parts)
        if len(inputs) != 1:
            await updater.failed(
                updater.new_agent_message(
                    [new_data_part({"error": f"expected exactly one data part, got {len(inputs)}"})]
                )
            )
            return
        # Only the delegation token and the trace parent are read. A model grant a caller puts here
        # is ignored: the conductor mints every grant itself (docs/specs/model-accounts.md).
        metadata = MessageToDict(message.metadata) if message.HasField("metadata") else {}
        token = metadata.get(META_DELEGATION_TOKEN)
        try:
            request = InvocationRequest.model_validate(inputs[0])
            if token:
                # A delegation agent calling back under its grant (docs/specs/orchestration.md).
                envelope = await self.conductor.ainvoke_delegated(
                    request,
                    str(token),
                    str(metadata.get(META_TRACEPARENT, "")),
                )
            elif self.authenticator is None:
                raise ValueError(DELEGATED_ONLY)
            else:
                headers = (
                    context.call_context.state.get("headers") if context.call_context else None
                )
                # In a thread: verifying a token may fetch the issuer's keys.
                acting_for = await asyncio.to_thread(self.authenticator.principal_for, headers)
                envelope = await self.conductor.ainvoke(request, acting_for=acting_for)
        except Unauthenticated as exc:
            record_refusal(exc, transport="a2a")
            # Refused in the task, with the problem document docs/specs/policy-and-identity.md sets.
            # TODO(#17): answer the HTTP request itself with 401 and WWW-Authenticate, which needs
            # the credential checked before the JSON-RPC handler, where a delegation callback cannot
            # yet be told apart.
            refusal = {"error": str(exc), "problem": to_document(unauthenticated(str(exc)))}
            await updater.failed(updater.new_agent_message([new_data_part(refusal)]))
            return
        except (ContractViolation, ValueError, UnknownAgent, PolicyError, IdentityError) as exc:
            await updater.failed(updater.new_agent_message([new_data_part({"error": str(exc)})]))
            return
        document = envelope.to_document()
        await updater.add_artifact(
            [new_data_part(document, media_type="application/json")], name="envelope"
        )
        if token:
            # The stored JSON, as text, so the caller's hash of it matches the conductor's.
            await updater.add_artifact(
                [new_text_part(json.dumps(document))], name=ENVELOPE_JSON_ARTIFACT
            )
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError("invocations are synchronous; nothing to cancel")


@dataclass(frozen=True)
class _Fixed:
    """A JSON document serialised once, with its ETag."""

    body: bytes
    etag: str

    @classmethod
    def of(cls, document: dict[str, Any], digest: str | None = None) -> _Fixed:
        body = json.dumps(document, separators=(",", ":")).encode("utf-8")
        return cls(body, f'"{digest or hashlib.sha256(body).hexdigest()}"')

    def response(self, request: Request) -> Response:
        """The body, or a `304` with none where `If-None-Match` selects its ETag."""
        headers = {"ETag": self.etag}
        sent = request.headers.get("if-none-match")
        if sent and _etag_matches(sent, self.etag):
            return Response(status_code=304, headers=headers)
        return Response(self.body, media_type="application/json", headers=headers)


def card_route(card: AgentCard, path: str = AGENT_CARD_WELL_KNOWN_PATH) -> Route:
    """`GET` of the card at `path`, serialised once, here, when the route is built.

    The a2a library's own card route serialises the card and hashes it again on every request,
    on the event loop, which was most of the loop's time under load when the card carried every
    agent's schemas (#1423). The body and its ETag are bytes held here, and `If-None-Match` is
    answered with a `304` and no body, as the library's route does.
    """
    fixed = _Fixed.of(agent_card_to_dict(card))

    async def serve(request: Request) -> Response:
        return fixed.response(request)

    return Route(path, serve, methods=["GET"])


def schemas_route(conductor: Conductor) -> Route:
    """`GET` of one agent's class schemas at `SCHEMAS_PATH`, each serialised once, when the route
    is built. The ETag is the `schemas_digest` the card names, so a delegation agent that holds
    the digest holds the document (docs/specs/orchestration.md)."""
    documents: dict[str, _Fixed] = {}
    for registered in _registered(conductor):
        document = schemas_document(registered.spec)
        documents[registered.spec.agent_id] = _Fixed.of(document, schemas_digest(document))

    async def serve(request: Request) -> Response:
        fixed = documents.get(request.path_params["agent_id"])
        if fixed is None:
            return Response(status_code=404)
        return fixed.response(request)

    return Route(SCHEMAS_PATH, serve, methods=["GET"])


def _registered(conductor: Conductor) -> list[Registered]:
    """The registered agents, in the order of their ids."""
    return [conductor.registry.agents[agent_id] for agent_id in conductor.registry.ids()]


def _etag_matches(header: str, etag: str) -> bool:
    """Whether an `If-None-Match` header selects `etag` (weak comparison, RFC 9110 8.2.2)."""
    candidates = [c.strip().removeprefix("W/") for c in header.split(",")]
    return "*" in candidates or etag in candidates


def a2a_routes(
    conductor: Conductor, authenticator: Authenticator | None, base_url: str
) -> tuple[AgentCard, list[BaseRoute]]:
    """The agent card at `/.well-known/agent-card.json` and the JSON-RPC endpoint at `/a2a`.

    With `authenticator` None the endpoint accepts delegation callbacks only (`DELEGATED_ONLY`).
    """
    card = agent_card(conductor, base_url)
    # `message/send` alone: no task is kept for any caller to read back (dd_sdk.serve).
    handler = request_handler(ConductorExecutor(conductor, authenticator), card)
    routes: list[BaseRoute] = [
        card_route(card),
        schemas_route(conductor),
        *create_jsonrpc_routes(handler, "/a2a"),
    ]
    return card, routes
