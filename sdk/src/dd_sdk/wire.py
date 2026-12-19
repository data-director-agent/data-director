"""How an `AgentResult` and an `AgentSpec` cross A2A between the harness and an agent
(docs/specs/agents.md).

Harness → agent: one A2A user message. Its single data part is the `InvocationRequest`
document; its `metadata` carries `dd.input_ref`, `dd.input_hash` and the W3C `traceparent` of the
conductor's `invoke_agent` span.

Agent → harness: a completed task whose single artifact, named `agent-result`, has one data
part `{"result": <AgentResult document>, "spans": [<span JSON>, ...]}`. Each span is the string
`ReadableSpan.to_json` produced, carried as a string so protobuf's `Struct` (which has only
floating-point numbers) cannot alter it. For the same reason, the result's `prompts` are JSON
strings keyed by digest (`dd_sdk.prompts`). The agent never returns an `Envelope`: the conductor
builds that.

The agent card declares the extension `EXTENSION_URI`, whose `params` are `describe(spec)`. The
harness's own card declares `MANIFEST_EXTENSION_URI`, whose `params` are `{"agents": [...]}`, one
`dd_sdk.manifest.manifest_entry(spec)` per registered agent: what a delegation agent may ask it to
invoke (docs/specs/orchestration.md). An entry carries the digest of the agent's schemas, not the
schemas, which the harness serves at `SCHEMAS_PATH`.

A delegation agent's request back to the harness (docs/specs/orchestration.md) carries
`dd.delegation_token` and a `traceparent` in its metadata, and is answered with an `envelope-json`
artifact.

Every A2A request carries `A2A-Version: 1.0` (`A2A_VERSION`), and both servers refuse another
major version. A card's `required` extensions must be requested in `A2A-Extensions`: the harness
requests `EXTENSION_URI` from an agent, and an agent refuses a message that does not, so a client
that cannot read an agent's spec fails at once rather than sending what the agent cannot answer.
`speaks_a2a` is how the harness and a delegation agent check a card before calling.

Both sides import this module, so the keys are spelt in one place.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from dd_sdk.agent_result import AgentResult
from dd_sdk.contract.models import (
    EvidenceItem,
    Grounded,
    ModelCall,
    OpenPayload,
    Outcome,
    to_document,
)
from dd_sdk.model_grant import META_MODEL_GRANT as META_MODEL_GRANT
from dd_sdk.tools import META_TOOLS_TOKEN as META_TOOLS_TOKEN
from dd_sdk.tools import META_TOOLS_URL as META_TOOLS_URL

# TODO(#3): a persistent identifier for the extension. The w3id namespace the problem types use is
# not yet registered either (contract/problem.py).
EXTENSION_URI = "https://w3id.org/data-director/a2a/agent-spec/v0"
MANIFEST_EXTENSION_URI = "https://w3id.org/data-director/a2a/manifest/v0"

# The A2A protocol version both sides speak, sent in the `A2A-Version` header and declared on each
# card's interface. A server accepts any minor version of the same major (docs/specs/transport.md).
A2A_VERSION = "1.0"
A2A_BINDING = "JSONRPC"

META_INPUT_REF = "dd.input_ref"
META_INPUT_HASH = "dd.input_hash"
META_TRACEPARENT = "traceparent"
# docs/specs/orchestration.md: sent by the harness only to an agent in grounding mode delegation.
# The URL is the harness's own A2A endpoint; the token is the grant a delegated request must
# present.
META_DELEGATE_URL = "dd.delegate_url"
META_DELEGATION_TOKEN = "dd.delegation_token"
# META_TOOLS_URL and META_TOOLS_TOKEN (imported above, docs/specs/agents.md): sent by the harness
# only to an agent its profile grants an MCP server. The URL is the harness's tool gateway; the
# token is the grant a call to it must present.
# META_MODEL_GRANT (imported above, docs/specs/model-accounts.md): the model grant for one
# invocation of a model-backed agent, minted by the conductor.
# The agent's settings for one invocation: the defaults its card declares, overlaid by the
# profile's `agent_settings` (docs/specs/policy-and-identity.md). A mapping of strings to strings.
META_SETTINGS = "dd.settings"

ARTIFACT_NAME = "agent-result"
# The harness's answer to a delegated request: one text part holding the envelope as the JSON
# string the conductor stored, so its dd-envelope-json-v1 hash survives the wire (a Struct would
# turn integers into floating-point numbers).
ENVELOPE_JSON_ARTIFACT = "envelope-json"
JSONRPC_PATH = "/a2a"
# The harness's tool gateway, an MCP endpoint, beside its A2A endpoint (docs/specs/agents.md).
GATEWAY_PATH = "/mcp"
CARD_PATH = "/.well-known/agent-card.json"
# One agent's class schemas, beside the harness's A2A endpoint (dd_sdk.manifest).
SCHEMAS_PATH = "/a2a/schemas/{agent_id}"
# The key of a manifest entry that names those schemas by digest.
SCHEMAS_DIGEST_KEY = "schemas_digest"


class WireError(Exception):
    """A document on the wire does not have the shape this module writes."""


def reply_to_document(result: AgentResult, spans: list[str]) -> dict[str, Any]:
    """The data part of the `agent-result` artifact: the result and the agent's spans."""
    return {"result": _result_to_document(result), "spans": spans}


def reply_from_document(body: dict[str, Any]) -> tuple[AgentResult, tuple[dict[str, Any], ...]]:
    """Rebuild the `AgentResult` and the span documents from the `agent-result` data part.

    The payload is held as an `OpenPayload`: whether it conforms to its class is the conductor's
    payload check, against the class schema the agent's card carries (docs/specs/contract.md).
    Raises `WireError` for a body the core contract does not admit.
    """
    spans = body.get("spans", [])
    if not isinstance(spans, list) or not all(isinstance(s, str) for s in spans):
        raise WireError("spans are not JSON strings")
    try:
        return _result_from_document(body.get("result") or {}), tuple(json.loads(s) for s in spans)
    except (KeyError, ValueError, TypeError) as exc:  # pydantic.ValidationError is a ValueError
        raise WireError(f"agent result does not conform to the contract: {exc}") from exc


def _result_to_document(result: AgentResult) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "outcome": to_document(result.outcome),
        "evidence": [to_document(e) for e in result.evidence],
    }
    if result.payload is not None:
        doc["payload"] = to_document(result.payload)
    for key in ("model_id", "input_tokens", "output_tokens"):
        value = getattr(result, key)
        if value is not None:
            doc[key] = value
    if result.model_calls:
        doc["model_calls"] = [to_document(c) for c in result.model_calls]
    if result.prompts:
        # As JSON strings, as spans are, so that Struct cannot turn an integer in a prompt into a
        # floating-point number and change its digest.
        doc["prompts"] = {
            digest: json.dumps(prompt, ensure_ascii=False)
            for digest, prompt in result.prompts.items()
        }
    return doc


def _result_from_document(doc: dict[str, Any]) -> AgentResult:
    payload: Grounded | None = (
        OpenPayload.model_validate(doc["payload"]) if "payload" in doc else None
    )
    return AgentResult(
        outcome=Outcome.model_validate(doc["outcome"]),
        payload=payload,
        evidence=[EvidenceItem.model_validate(e) for e in doc.get("evidence", [])],
        model_id=doc.get("model_id"),
        input_tokens=_int_or_none(doc.get("input_tokens")),
        output_tokens=_int_or_none(doc.get("output_tokens")),
        model_calls=tuple(ModelCall.model_validate(c) for c in doc.get("model_calls", [])),
        prompts=_prompts(doc.get("prompts", {})),
    )


def _prompts(value: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise TypeError("prompts are not JSON strings keyed by digest")
    prompts = {digest: json.loads(text) for digest, text in value.items()}
    if not all(isinstance(p, dict) for p in prompts.values()):
        raise TypeError("a prompt is not a JSON object")
    return prompts


def _int_or_none(value: Any) -> int | None:
    # Struct carries every number as a double; token counts are integers.
    return None if value is None else int(value)


def speaks_a2a(card: Mapping[str, Any]) -> bool:
    """Whether a card document offers the JSON-RPC binding at the major version of `A2A_VERSION`."""
    major = A2A_VERSION.split(".", 1)[0]
    return any(
        isinstance(i, Mapping)
        and i.get("protocolBinding") == A2A_BINDING
        and str(i.get("protocolVersion", "")).split(".", 1)[0] == major
        for i in card.get("supportedInterfaces") or ()
    )
