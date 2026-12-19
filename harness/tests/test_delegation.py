"""Delegation through the conductor (docs/specs/orchestration.md): a delegation agent's call back to
the harness, over the in-memory A2A wire, runs a governed and stored child invocation that the
parent records.
"""

from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from a2a.helpers import get_data_parts
from a2a.types import TaskState
from starlette.applications import Starlette

from dd_harness import grounding
from dd_harness.conductor import DelegationError, DuplicateInvocation
from dd_harness.testing import (
    TEST_PRINCIPAL,
    ScriptedAgent,
    grant_token,
    make_conductor,
    message,
    record,
    reply_over,
    request,
    review_of_input,
    send_to_harness,
)
from dd_harness.testing.serving import HARNESS_INTERFACE
from dd_harness.transport.a2a import DELEGATED_ONLY, a2a_routes
from dd_sdk.agent import AgentResult, RunContext
from dd_sdk.contract.models import (
    Envelope,
    GroundingMode,
    InvocationRequest,
    Outcome,
    OutcomeStatus,
    Principal,
    ReasonCode,
    new_invocation_id,
    to_document,
)
from dd_sdk.delegate import DelegationRefused
from dd_sdk.evidence import envelope_hash
from dd_sdk.tracing import records_from_jsonl
from dd_sdk.wire import MANIFEST_EXTENSION_URI, META_DELEGATION_TOKEN


def child_agent(**overrides: Any) -> ScriptedAgent:
    return ScriptedAgent(GroundingMode.NONE, review_of_input, **overrides)


def delegating(*targets: str) -> ScriptedAgent:
    """A delegation agent that delegates `record()` to each target and relays the results."""

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        assert ctx.delegate is not None
        return reply_over(ctx, *(ctx.delegate(t, record()) for t in targets))

    return ScriptedAgent(GroundingMode.DELEGATION, behaviour)


def abstain(statement: str) -> AgentResult:
    return AgentResult(
        outcome=Outcome(
            status=OutcomeStatus.ABSTAINED,
            reason_code=ReasonCode.OUTSIDE_AGENT_SCOPE,
            statement=statement,
        )
    )


def error_of(task: Any) -> str:
    """The error a failed A2A task reports."""
    return str(get_data_parts(task.status.message.parts)[0]["error"])


def lint_stored(runs: Path, invocation_id: str) -> grounding.GroundingReport:
    run_dir = runs / invocation_id
    spans = [json.loads(line) for line in (run_dir / "spans.jsonl").read_text().splitlines()]
    envelope = json.loads((run_dir / "envelope.json").read_text())
    return grounding.lint(records_from_jsonl(spans), envelope)


@pytest.mark.requirement("DD-DELEGATION")
@pytest.mark.requirement("C13.1")
def test_a_delegated_child_is_stored_with_its_lineage_and_recorded_by_the_parent(
    tmp_path: Path,
) -> None:
    conductor = make_conductor(tmp_path, delegating("fake.none"), child_agent())
    conversation = new_invocation_id()
    parent_request = request("fake.delegation", message()).model_copy(
        update={"conversation_id": conversation}
    )
    parent = conductor.invoke(parent_request, acting_for=TEST_PRINCIPAL)

    assert parent.outcome.status == OutcomeStatus.SUCCEEDED, parent.outcome.statement
    assert parent.conversation_id == conversation
    [delegation] = parent.delegations
    assert (delegation.delegated_agent_id, delegation.delegated_agent_version) == ("fake.none", "0")
    assert delegation.delegated_status == OutcomeStatus.SUCCEEDED

    child = conductor.store.get(delegation.delegated_invocation_id)
    assert child is not None
    assert child["parent_invocation_id"] == parent.invocation_id
    assert child["conversation_id"] == conversation
    stored = json.loads((tmp_path / child["invocation_id"] / "envelope.json").read_text())
    assert envelope_hash(stored) == delegation.content_hash  # DD-EVIDENCE: reproducible

    # Children are stored before their parent, each in a trace of its own, and both lint clean.
    order = [e["invocation_id"] for e in conductor.store.iter_envelopes()]
    assert order == [child["invocation_id"], parent.invocation_id]
    assert child["telemetry"]["trace_id"] != parent.telemetry.trace_id
    assert lint_stored(tmp_path, parent.invocation_id).passed
    assert lint_stored(tmp_path, child["invocation_id"]).passed


@pytest.mark.requirement("DD-DELEGATION")
def test_async_callers_run_parents_side_by_side_and_their_children_never_wait_on_them(
    tmp_path: Path,
) -> None:
    conductor = make_conductor(tmp_path, delegating("fake.none"), child_agent())
    # As many parent threads as parents: if a child needed one, it would wait for ever.
    conductor._parents = ThreadPoolExecutor(max_workers=2)
    requests = [
        request("fake.delegation", message()),
        request("fake.delegation", message()),
        request("fake.none", record()),
    ]

    async def run_all() -> list[Envelope]:
        return await asyncio.gather(
            *(conductor.ainvoke(r, acting_for=TEST_PRINCIPAL) for r in requests)
        )

    # Bounded from a thread of its own: a timeout inside the loop would cancel only the awaiting
    # coroutines and leave the parents blocked, so a deadlock would hang the run, not fail it.
    envelopes: list[Envelope] = []
    runner = threading.Thread(target=lambda: envelopes.extend(asyncio.run(run_all())), daemon=True)
    runner.start()
    runner.join(timeout=30)
    if runner.is_alive():
        conductor._parents.shutdown(wait=False, cancel_futures=True)
        pytest.fail("a child waited on its parents' threads")
    conductor.close()

    assert [e.outcome.status for e in envelopes] == [OutcomeStatus.SUCCEEDED] * 3
    assert [len(e.delegations) for e in envelopes] == [1, 1, 0]
    assert len(list(conductor.store.iter_envelopes())) == 5


@pytest.mark.requirement("DD-DELEGATION")
def test_only_a_delegation_agent_is_given_a_grant(tmp_path: Path) -> None:
    seen: list[RunContext] = []

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        seen.append(ctx)
        return review_of_input(req, ctx)

    conductor = make_conductor(tmp_path, ScriptedAgent(GroundingMode.NONE, behaviour))
    conductor.invoke(request("fake.none"), acting_for=TEST_PRINCIPAL)
    assert seen[0].delegate is None


@pytest.mark.requirement("DD-DELEGATION")
def test_a_caller_may_not_set_lineage_or_use_an_unknown_or_expired_token(tmp_path: Path) -> None:
    tokens: list[str] = []

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        tokens.append(grant_token(ctx))
        return abstain("Kept the token.")

    conductor = make_conductor(tmp_path, ScriptedAgent(GroundingMode.DELEGATION, behaviour))
    forged = request("fake.delegation", message()).model_copy(
        update={"parent_invocation_id": new_invocation_id()}
    )
    with pytest.raises(DelegationError, match="set by the conductor"):
        conductor.invoke(forged, acting_for=TEST_PRINCIPAL)
    with pytest.raises(DelegationError, match="unknown or expired"):
        conductor.invoke_delegated(request("fake.none"), "not-a-token")

    conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    with pytest.raises(DelegationError, match="unknown or expired"):
        conductor.invoke_delegated(request("fake.none"), tokens[0])  # the parent has finished


@pytest.mark.requirement("DD-DELEGATION")
def test_self_delegation_and_a_second_level_are_refused(tmp_path: Path) -> None:
    def to_self(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        assert ctx.delegate is not None
        try:
            ctx.delegate("fake.delegation", message())
        except DelegationRefused as exc:
            return abstain(str(exc))
        raise AssertionError("self-delegation was not refused")

    conductor = make_conductor(tmp_path, ScriptedAgent(GroundingMode.DELEGATION, to_self))
    env = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.ABSTAINED
    assert "may not delegate to itself" in env.outcome.statement

    def second_level(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        if ctx.delegate is None:
            return abstain("No grant at depth 1.")
        return reply_over(ctx, ctx.delegate("fake.inner", message()))

    outer = ScriptedAgent(GroundingMode.DELEGATION, second_level)
    inner = ScriptedAgent(GroundingMode.DELEGATION, second_level, agent_id="fake.inner")
    conductor = make_conductor(tmp_path / "depth", outer, inner)
    env = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED
    child = conductor.store.get(env.delegations[0].delegated_invocation_id)
    assert child is not None
    assert child["outcome"]["statement"] == "No grant at depth 1."


@pytest.mark.requirement("DD-DELEGATION")
def test_a_child_may_not_reuse_its_parents_invocation_id(tmp_path: Path) -> None:
    def reuse_parent_id(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        child = request("fake.none").model_copy(update={"invocation_id": req.invocation_id})
        with pytest.raises(DuplicateInvocation):
            conductor.invoke_delegated(child, grant_token(ctx))
        return abstain("The child was refused.")

    conductor = make_conductor(
        tmp_path, ScriptedAgent(GroundingMode.DELEGATION, reuse_parent_id), child_agent()
    )
    parent = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    assert parent.outcome.statement == "The child was refused."
    assert parent.delegations == []
    stored = conductor.store.get(parent.invocation_id)
    assert stored is not None and stored["agent_id"] == "fake.delegation"
    assert [e["invocation_id"] for e in conductor.store.iter_envelopes()] == [parent.invocation_id]


@pytest.mark.requirement("DD-DELEGATION", "DD-ACTS-FOR")
def test_a_child_acts_for_its_parents_principal_not_its_callers(tmp_path: Path) -> None:
    # The callback reaches the conductor's own A2A routes, which assert TEST_PRINCIPAL for any
    # caller.
    # The parent acts for someone else; the child must act for them too.
    other = Principal(principal_id="mailto:steward@example.org", name="A. Steward")
    conductor = make_conductor(tmp_path, delegating("fake.none"), child_agent())
    parent = conductor.invoke(request("fake.delegation", message()), acting_for=other)
    assert parent.acting_for == other
    child = conductor.store.get(parent.delegations[0].delegated_invocation_id)
    assert child is not None and child["acting_for"] == to_document(other)


@pytest.mark.requirement("DD-DELEGATION")
@pytest.mark.requirement("DD-POLICY", "DD-POLICY-OWNER")
def test_a_child_refused_by_policy_is_recorded_and_relayed(tmp_path: Path) -> None:
    conductor = make_conductor(
        tmp_path, delegating("fake.disabled"), child_agent(agent_id="fake.disabled")
    )
    env = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED
    assert env.delegations[0].delegated_status == OutcomeStatus.FAILED
    child = conductor.store.get(env.delegations[0].delegated_invocation_id)
    assert child is not None and "not enabled" in child["outcome"]["statement"]
    # The child is held to the conductor's profile, the one its parent was held to.
    assert child["policy_bundle_ref"] == env.policy_bundle_ref == conductor.profile.ref
    assert child["policy_digest"] == env.policy_digest


@pytest.mark.requirement("DD-DELEGATION")
def test_delegations_are_kept_when_the_parent_fails_after_delegating(tmp_path: Path) -> None:
    def then_raise(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        assert ctx.delegate is not None
        ctx.delegate("fake.none", record())
        raise RuntimeError("after delegating")

    def then_misground(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        assert ctx.delegate is not None
        done = ctx.delegate("fake.none", record())
        forged = done.ref.model_copy(update={"content_hash": "0" * 64})
        result = reply_over(ctx, done)
        assert result.payload is not None
        return AgentResult(
            outcome=result.outcome,
            payload=result.payload.model_copy(update={"grounded_on": [forged]}),
            evidence=result.evidence,
        )

    def then_break_the_contract(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        assert ctx.delegate is not None
        ctx.delegate("fake.none", record())
        return AgentResult(outcome=Outcome(status=OutcomeStatus.ABSTAINED, statement="No reason."))

    for behaviour, status in (
        (then_raise, "failed"),
        (then_misground, "failed"),
        (then_break_the_contract, "failed"),
    ):
        conductor = make_conductor(
            tmp_path / behaviour.__name__,
            ScriptedAgent(GroundingMode.DELEGATION, behaviour),
            child_agent(),
        )
        env = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
        assert env.outcome.status == status
        assert len(env.delegations) == 1
        assert conductor.store.get(env.invocation_id) is not None
        assert conductor.store.get(env.delegations[0].delegated_invocation_id) is not None


def test_a_child_that_finishes_after_its_parent_is_still_recorded(tmp_path: Path) -> None:
    """The parent does not wait for its child (as when its delegate call times out). The child
    is stored with the parent's id, so the parent's envelope must still list it."""
    admitted, release = threading.Event(), threading.Event()

    def slow_review(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        admitted.set()
        release.wait(timeout=5)
        return review_of_input(req, ctx)

    def fire_and_forget(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        child = request("fake.none", record())
        threading.Thread(target=conductor.invoke_delegated, args=(child, grant_token(ctx))).start()
        admitted.wait(timeout=5)
        # Released only after the parent has returned and reached revocation.
        threading.Timer(0.2, release.set).start()
        return abstain("Did not wait for the child.")

    conductor = make_conductor(
        tmp_path,
        ScriptedAgent(GroundingMode.DELEGATION, fire_and_forget),
        ScriptedAgent(GroundingMode.NONE, slow_review),
    )
    env = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    [delegation] = env.delegations
    stored = conductor.store.get(delegation.delegated_invocation_id)
    assert stored is not None and stored["parent_invocation_id"] == env.invocation_id


def test_a_delegation_agent_run_without_a_callback_gets_no_delegate(tmp_path: Path) -> None:
    seen: list[RunContext] = []

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        seen.append(ctx)
        return abstain("No callback.")

    conductor = make_conductor(tmp_path, ScriptedAgent(GroundingMode.DELEGATION, behaviour))
    conductor.harness_url = None  # as under `workbench invoke`
    conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    assert seen[0].delegate is None


@pytest.mark.requirement("DD-DELEGATION")
def test_routes_without_an_authenticator_accept_only_a_live_grant(tmp_path: Path) -> None:
    url = "http://callback.test"
    served: dict[str, Any] = {}

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        token = {META_DELEGATION_TOKEN: grant_token(ctx)}
        served["task"] = send_to_harness(served["app"], url, request("fake.none"), token)
        return abstain("Called back by hand.")

    conductor = make_conductor(
        tmp_path, ScriptedAgent(GroundingMode.DELEGATION, behaviour), child_agent()
    )
    served["app"] = Starlette(routes=a2a_routes(conductor, None, url)[1])

    refused = send_to_harness(served["app"], url, request("fake.none"))
    assert refused.status.state == TaskState.TASK_STATE_FAILED
    assert error_of(refused) == DELEGATED_ONLY
    forged = send_to_harness(
        served["app"], url, request("fake.none"), {META_DELEGATION_TOKEN: "not-a-token"}
    )
    assert "unknown or expired" in error_of(forged)
    assert list(conductor.store.iter_envelopes()) == []

    env = conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    assert served["task"].status.state == TaskState.TASK_STATE_COMPLETED
    assert [d.delegated_agent_id for d in env.delegations] == ["fake.none"]


@pytest.mark.requirement("DD-DELEGATION")
def test_a_delegation_agent_reads_what_it_may_invoke_from_the_harness_card(
    tmp_path: Path,
) -> None:
    seen: list[list[dict[str, Any]]] = []
    schemas: list[dict[str, dict[str, Any]]] = []

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        assert ctx.delegate is not None
        seen.append(ctx.delegate.manifest())
        schemas.append(ctx.delegate.schemas_of(["fake.none"]))
        return abstain("only looking")

    conductor = make_conductor(
        tmp_path, ScriptedAgent(GroundingMode.DELEGATION, behaviour), child_agent()
    )
    conductor.invoke(request("fake.delegation", message()), acting_for=TEST_PRINCIPAL)
    [manifest] = seen
    by_id = {entry["agent_id"]: entry for entry in manifest}
    assert set(by_id) == {"fake.delegation", "fake.none"}
    # Each entry is the agent's own description; the schemas a caller builds an input from are
    # served beside the card, named on it by digest.
    assert "ProbeRecord" in by_id["fake.none"]["accepts"]
    assert "schemas" not in by_id["fake.none"]
    [served] = schemas
    assert "json_schema" in served["fake.none"]["ProbeRecord"]


def test_a_card_without_the_manifest_is_a_refusal() -> None:
    from dd_sdk.delegate import _manifest_from_card

    with pytest.raises(DelegationRefused, match="manifest"):
        _manifest_from_card({"name": "not a harness", "capabilities": {}})


def test_the_harness_card_is_serialised_once_and_revalidated_with_a_304(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from a2a.server.request_handlers import response_helpers as a2a_helpers
    from starlette.testclient import TestClient

    from dd_harness.transport import a2a

    conductor = make_conductor(tmp_path, child_agent())
    calls: list[int] = []
    real = a2a_helpers.agent_card_to_dict

    def counted(card: Any) -> dict[str, Any]:
        calls.append(1)
        return real(card)

    monkeypatch.setattr(a2a, "agent_card_to_dict", counted)
    client = TestClient(Starlette(routes=a2a_routes(conductor, None, "http://harness.test")[1]))

    first = client.get("/.well-known/agent-card.json")
    second = client.get("/.well-known/agent-card.json")
    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert calls == [1]
    etag = first.headers["etag"]
    assert second.headers["etag"] == etag
    unchanged = client.get("/.well-known/agent-card.json", headers={"If-None-Match": etag})
    assert unchanged.status_code == 304
    assert unchanged.content == b""
    stale = client.get("/.well-known/agent-card.json", headers={"If-None-Match": '"other"'})
    assert stale.status_code == 200


def test_a_second_grant_on_the_same_harness_revalidates_the_card_without_downloading_it() -> None:
    import httpx

    from dd_sdk import delegate
    from dd_sdk.delegate import DelegationGrant, HarnessDelegate

    card = {
        "name": "h",
        "supportedInterfaces": [HARNESS_INTERFACE],
        "capabilities": {"extensions": [{"uri": MANIFEST_EXTENSION_URI, "params": {"agents": []}}]},
    }
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent = request.headers.get("if-none-match")
        seen.append(sent)
        if sent == '"v1"':
            return httpx.Response(304, headers={"ETag": '"v1"'})
        return httpx.Response(200, json=card, headers={"ETag": '"v1"'})

    def factory(base_url: str, timeout_s: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=base_url, transport=httpx.MockTransport(handler), timeout=timeout_s
        )

    delegate._CARDS.clear()

    def grant_delegate() -> HarnessDelegate:
        return HarnessDelegate(
            grant=DelegationGrant(url="http://harness.test", token="t"),
            parent=request("fake.delegation"),
            tracer=None,  # type: ignore[arg-type]
            client_factory=factory,
        )

    assert grant_delegate().manifest() == []
    assert grant_delegate().manifest() == []
    assert seen == [None, '"v1"']
    delegate._CARDS.clear()


def test_a_harness_card_without_an_a2a_1_interface_is_a_refusal() -> None:
    import httpx

    from dd_sdk.delegate import DelegationGrant, HarnessDelegate

    card = {
        "name": "h",
        "supportedInterfaces": [{**HARNESS_INTERFACE, "protocolVersion": "0.3"}],
        "capabilities": {"extensions": [{"uri": MANIFEST_EXTENSION_URI, "params": {"agents": []}}]},
    }

    def factory(base_url: str, timeout_s: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=base_url,
            transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=card)),
            timeout=timeout_s,
        )

    refusing = HarnessDelegate(
        grant=DelegationGrant(url="http://old-harness.test", token="t"),
        parent=request("fake.delegation"),
        tracer=None,  # type: ignore[arg-type]
        client_factory=factory,
    )
    with pytest.raises(DelegationRefused, match="A2A"):
        refusing.manifest()
