"""Agents behind A2A (docs/specs/agents.md): what crosses the wire, and what the conductor does with
it.

Every harness test already reaches its agent through `dd_harness.testing.in_process`, so the wire
is exercised throughout. The tests here pin what is specific to an agent running elsewhere: its
spans join the conductor's trace, a span outside the invocation or carrying a conductor
attribute is a grounding violation, and a slow or unreachable agent is a failed envelope.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
from a2a.extensions.common import HTTP_EXTENSION_HEADER
from a2a.utils.constants import VERSION_HEADER
from a2a.utils.errors import (
    JSON_RPC_ERROR_CODE_MAP,
    ExtensionSupportRequiredError,
    VersionNotSupportedError,
)
from opentelemetry import context as otel_context

from dd_harness.conductor import Conductor
from dd_harness.policy import load_profile
from dd_harness.registry import Registry
from dd_harness.remote import RemoteAgent, spec_from_card
from dd_harness.store import RunStore
from dd_harness.testing import (
    PERMISSIVE,
    SOURCE_A,
    TEST_PRINCIPAL,
    ScriptedAgent,
    claim,
    fact_check_over,
    in_process,
    make_conductor,
    request,
    review_of_input,
)
from dd_sdk import serve
from dd_sdk.agent import AgentResult, RunContext, SpecError
from dd_sdk.contract.models import (
    GroundingMode,
    InvocationRequest,
    Outcome,
    OutcomeStatus,
    ReasonCode,
    to_document,
)
from dd_sdk.tracing import ATTR_GROUNDING_MODE, ATTR_INPUT_HASH, records_from_jsonl
from dd_sdk.wire import (
    A2A_VERSION,
    CARD_PATH,
    EXTENSION_URI,
    JSONRPC_PATH,
    WireError,
    reply_from_document,
    reply_to_document,
)


def spans_of(runs_dir: Path, invocation_id: str) -> list[dict[str, object]]:
    path = runs_dir / invocation_id / "spans.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.mark.requirement("DD-REMOTE-AGENT", "DD-GROUNDING")
def test_agent_spans_join_the_conductors_trace_under_invoke_agent(runs_dir: Path) -> None:
    agent = ScriptedAgent(GroundingMode.RETRIEVAL, fact_check_over(SOURCE_A), steps=[SOURCE_A])
    req = request(agent.spec.agent_id, claim())
    env = make_conductor(runs_dir, agent).invoke(req, acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement

    records = records_from_jsonl(spans_of(runs_dir, req.invocation_id))
    (root,) = [r for r in records if r.name == "invoke_agent"]
    (retrieval,) = [r for r in records if r.name == "retrieval"]
    assert retrieval.trace_id == root.trace_id == env.telemetry.trace_id
    assert retrieval.parent_id == root.span_id  # parented through the traceparent sent


def _spoofing(attribute: str, value: str) -> ScriptedAgent:
    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        with ctx.tracer.start_as_current_span("chat") as span:
            span.set_attribute(attribute, value)
        return review_of_input(req, ctx)

    return ScriptedAgent(GroundingMode.INPUT_ONLY, behaviour)


@pytest.mark.requirement("DD-REMOTE-AGENT", "DD-GROUNDING-MODE")
@pytest.mark.parametrize(
    ("attribute", "value"), [(ATTR_GROUNDING_MODE, "none"), (ATTR_INPUT_HASH, "0" * 64)]
)
def test_a_span_carrying_a_conductor_attribute_is_withheld(
    runs_dir: Path, attribute: str, value: str
) -> None:
    agent = _spoofing(attribute, value)
    env = make_conductor(runs_dir, agent).invoke(
        request(agent.spec.agent_id), acting_for=TEST_PRINCIPAL
    )
    assert env.outcome.status == OutcomeStatus.FAILED
    assert env.problem is not None and env.problem.type.endswith("/grounding-violation")
    assert attribute in env.outcome.statement


@pytest.mark.requirement("DD-REMOTE-AGENT", "DD-GROUNDING-MODE")
def test_a_span_outside_the_invocations_trace_is_withheld(runs_dir: Path) -> None:
    """A `none` agent that hides its model call in a trace of its own does not escape N1."""

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        token = otel_context.attach(otel_context.Context())  # no parent: a new trace
        try:
            with ctx.tracer.start_as_current_span("chat"):
                pass
        finally:
            otel_context.detach(token)
        return review_of_input(req, ctx)

    agent = ScriptedAgent(GroundingMode.NONE, behaviour)
    env = make_conductor(runs_dir, agent).invoke(
        request(agent.spec.agent_id), acting_for=TEST_PRINCIPAL
    )
    assert env.outcome.status == OutcomeStatus.FAILED
    assert env.problem is not None and env.problem.type.endswith("/grounding-violation")
    assert "not the invocation's trace" in env.outcome.statement


@pytest.mark.requirement("DD-REMOTE-AGENT", "DD-OUTCOME")
def test_an_agent_that_exceeds_its_timeout_is_a_failed_envelope(runs_dir: Path) -> None:
    def slow(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        time.sleep(0.5)
        return review_of_input(req, ctx)

    remote = in_process(ScriptedAgent(GroundingMode.NONE, slow), timeout_s=0.1)
    conductor = Conductor(
        registry=Registry.from_agents([remote]),
        store=RunStore(runs_dir),
        profile=load_profile(PERMISSIVE),
        write_crate=False,
    )
    env = conductor.invoke(request(remote.spec.agent_id), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.FAILED
    # Over HTTP the client's deadline raises TimeoutError; in process the A2A handler absorbs the
    # cancellation and returns the task still working. Either way the envelope is agent-error.
    assert env.problem is not None and env.problem.type.endswith("/agent-error")


@pytest.mark.requirement("DD-REMOTE-AGENT", "DD-OUTCOME")
def test_an_agent_that_goes_away_after_registration_is_a_failed_envelope(runs_dir: Path) -> None:
    registered = in_process(ScriptedAgent(GroundingMode.NONE, review_of_input))

    def refused(base_url: str, timeout_s: float) -> httpx.AsyncClient:
        raise httpx.ConnectError(f"connection refused: {base_url}")

    gone = RemoteAgent(spec=registered.spec, url=registered.url, client_factory=refused)
    conductor = Conductor(
        registry=Registry.from_agents([gone]),
        store=RunStore(runs_dir),
        profile=load_profile(PERMISSIVE),
        write_crate=False,
    )
    env = conductor.invoke(request(gone.spec.agent_id), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.FAILED
    assert env.problem is not None and "connection refused" in (env.problem.detail or "")


def test_a_call_is_made_from_the_card_read_at_registration(runs_dir: Path) -> None:
    """Each call reaches the agent without reading its card again."""
    registered = in_process(ScriptedAgent(GroundingMode.NONE, review_of_input))
    paths: list[str] = []

    async def record(sent: httpx.Request) -> None:
        paths.append(sent.url.path)

    def recording(base_url: str, timeout_s: float) -> httpx.AsyncClient:
        client = registered.client_factory(base_url, timeout_s)
        client.event_hooks["request"].append(record)
        return client

    agent = RemoteAgent(
        spec=registered.spec, url=registered.url, card=registered.card, client_factory=recording
    )
    conductor = Conductor(
        registry=Registry.from_agents([agent]),
        store=RunStore(runs_dir),
        profile=load_profile(PERMISSIVE),
        write_crate=False,
    )
    for _ in range(2):
        env = conductor.invoke(request(agent.spec.agent_id), acting_for=TEST_PRINCIPAL)
        assert env.outcome.status != OutcomeStatus.FAILED
    assert paths and CARD_PATH not in paths


def test_an_in_process_agent_and_its_remote_twin_produce_the_same_outcome(runs_dir: Path) -> None:
    """The wire adds nothing and loses nothing a harness test can see."""
    result = AgentResult(
        outcome=Outcome(
            status=OutcomeStatus.ABSTAINED,
            reason_code=ReasonCode.CAPABILITY_NOT_IMPLEMENTED,
            statement="Nothing.",
        )
    )
    agent = ScriptedAgent(GroundingMode.NONE, result)
    direct = make_conductor(runs_dir / "direct", agent, remote=False).invoke(
        request(agent.spec.agent_id), acting_for=TEST_PRINCIPAL
    )
    wired = make_conductor(runs_dir / "wired", agent).invoke(
        request(agent.spec.agent_id), acting_for=TEST_PRINCIPAL
    )
    assert direct.outcome == wired.outcome
    assert direct.grounding_mode == wired.grounding_mode
    assert agent.calls == 2


@pytest.mark.requirement("DD-REMOTE-AGENT")
def test_the_reply_carries_the_spans_beside_the_result_and_refuses_malformed_ones() -> None:
    result = AgentResult(outcome=Outcome(status=OutcomeStatus.SUCCEEDED, statement="Done."))
    span = {"name": "retrieval", "context": {"trace_id": "0x01", "span_id": "0x02"}}
    body = reply_to_document(result, [json.dumps(span)])
    assert reply_from_document(body) == (result, (span,))
    with pytest.raises(WireError, match="not JSON strings"):
        reply_from_document({**body, "spans": [span]})


@pytest.mark.requirement("DD-REMOTE-AGENT")
def test_each_call_states_its_a2a_version_and_requests_the_agents_spec_extension(
    runs_dir: Path,
) -> None:
    registered = in_process(ScriptedAgent(GroundingMode.NONE, review_of_input))
    sent: list[httpx.Headers] = []

    async def record(request_sent: httpx.Request) -> None:
        if request_sent.method == "POST":
            sent.append(request_sent.headers)

    def recording(base_url: str, timeout_s: float) -> httpx.AsyncClient:
        client = registered.client_factory(base_url, timeout_s)
        client.event_hooks["request"].append(record)
        return client

    agent = RemoteAgent(
        spec=registered.spec, url=registered.url, card=registered.card, client_factory=recording
    )
    conductor = Conductor(
        registry=Registry.from_agents([agent]),
        store=RunStore(runs_dir),
        profile=load_profile(PERMISSIVE),
        write_crate=False,
    )
    env = conductor.invoke(request(agent.spec.agent_id), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status != OutcomeStatus.FAILED
    assert sent
    for headers in sent:
        assert headers[VERSION_HEADER] == A2A_VERSION
        assert EXTENSION_URI in headers[HTTP_EXTENSION_HEADER].split(",")


def _send_to_agent(headers: dict[str, str]) -> dict[str, object]:
    app = serve.app(ScriptedAgent(GroundingMode.NONE, review_of_input), base_url="http://agent")
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "m-1",
                "role": "ROLE_USER",
                "parts": [{"data": to_document(request("fake.none"))}],
            }
        },
    }

    async def go() -> dict[str, object]:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://agent"
        ) as hc:
            answered: dict[str, object] = (
                await hc.post(JSONRPC_PATH, json=body, headers=headers)
            ).json()
            return answered

    return asyncio.run(go())


@pytest.mark.requirement("DD-REMOTE-AGENT")
@pytest.mark.parametrize(
    ("headers", "error"),
    [
        # A client that does not ask for the spec extension cannot read the agent's card.
        ({VERSION_HEADER: A2A_VERSION}, ExtensionSupportRequiredError),
        # Another major version of A2A, or none (read as 0.3).
        ({VERSION_HEADER: "2.0", HTTP_EXTENSION_HEADER: EXTENSION_URI}, VersionNotSupportedError),
        ({HTTP_EXTENSION_HEADER: EXTENSION_URI}, VersionNotSupportedError),
    ],
)
def test_an_agent_refuses_a_message_without_its_version_or_its_required_extension(
    headers: dict[str, str], error: type[Exception]
) -> None:
    answer = _send_to_agent(headers)
    assert "result" not in answer
    assert isinstance(answer.get("error"), dict)
    assert answer["error"]["code"] == JSON_RPC_ERROR_CODE_MAP[error]  # type: ignore[index]


@pytest.mark.requirement("DD-REMOTE-AGENT")
def test_an_agent_answers_a_message_with_its_version_and_required_extension() -> None:
    answer = _send_to_agent({VERSION_HEADER: A2A_VERSION, HTTP_EXTENSION_HEADER: EXTENSION_URI})
    assert "error" not in answer and "result" in answer


@pytest.mark.requirement("DD-REMOTE-AGENT")
@pytest.mark.parametrize("version", ["0.3", "2.0", None])
def test_a_card_offering_no_interface_at_the_harness_a2a_version_is_refused(
    version: str | None,
) -> None:
    card = dict(in_process(ScriptedAgent(GroundingMode.NONE, review_of_input)).card or {})
    assert spec_from_card(card).agent_id
    interfaces = (
        [] if version is None else [{**card["supportedInterfaces"][0], "protocolVersion": version}]
    )
    with pytest.raises(SpecError, match="A2A"):
        spec_from_card({**card, "supportedInterfaces": interfaces})
