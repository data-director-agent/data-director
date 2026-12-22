"""An agent service runs as many invocations at once as `DD_AGENT_THREADS` allows (#1423).

Each invocation holds a worker thread until the agent returns, model calls included. With
asyncio's default pool, min(32, CPUs + 4) threads, a model-backed agent on a small machine answered
only a handful of conversations at a time, whatever the rest of the stack could take.
"""

from __future__ import annotations

import asyncio
import threading

import httpx
import pytest
from a2a.helpers import new_data_part
from a2a.types import Message as A2AMessage
from a2a.types import Role, SendMessageRequest, TaskState

from dd_sdk import serve
from dd_sdk.agent import AgentResult, AgentSpec, RunContext
from dd_sdk.contract.classes import ClassSchema
from dd_sdk.contract.models import (
    GroundingMode,
    InvocationRequest,
    Message,
    Outcome,
    OutcomeStatus,
    new_invocation_id,
)
from dd_sdk.credentials import ConfigError
from dd_sdk.delegate import a2a_client, parse_card
from dd_sdk.wire import EXTENSION_URI

BASE = "http://agent.test"
# More than asyncio's default pool gives a machine with up to 8 CPUs.
AT_ONCE = 13


class Gathering:
    """Returns only once `parties` runs are inside `run` together."""

    spec = AgentSpec(
        agent_id="test.gathering",
        version="0.0.0",
        description="An agent whose runs wait for one another.",
        action_class="advise",
        accepts=(ClassSchema.of(Message),),
        grounding_mode=GroundingMode.NONE,
        payload=None,
    )

    def __init__(self, parties: int) -> None:
        self.barrier = threading.Barrier(parties, timeout=10)

    def run(self, request: InvocationRequest, ctx: RunContext) -> AgentResult:
        self.barrier.wait()
        return AgentResult(outcome=Outcome(status=OutcomeStatus.SUCCEEDED, statement="Met."))


async def invoke_together(threads: int, count: int) -> list[str]:
    """The final task state of `count` invocations sent at once to a server of `threads`."""
    agent = Gathering(count)
    transport = httpx.ASGITransport(app=serve.app(agent, BASE, threads=threads))
    async with httpx.AsyncClient(transport=transport, base_url=BASE, timeout=30) as hc:
        card = parse_card((await hc.get("/.well-known/agent-card.json")).json())
        request = InvocationRequest(agent_id=agent.spec.agent_id, input=Message(message_text="Hi"))

        async def one() -> str:
            client = await a2a_client(BASE, hc, card, extensions=[EXTENSION_URI])
            message = A2AMessage(
                role=Role.ROLE_USER,
                parts=[new_data_part(request.model_dump(mode="json"))],
                message_id=new_invocation_id(),
            )
            last = None
            async for response in client.send_message(SendMessageRequest(message=message)):
                last = response
            assert last is not None
            state: str = TaskState.Name(last.task.status.state)
            return state

        return await asyncio.gather(*(one() for _ in range(count)))


def test_a_server_runs_more_invocations_at_once_than_asyncios_default_pool() -> None:
    states = asyncio.run(invoke_together(threads=AT_ONCE, count=AT_ONCE))
    assert set(states) == {"TASK_STATE_COMPLETED"}


def test_the_thread_count_comes_from_the_environment() -> None:
    assert serve.invocation_threads({}) == serve.DEFAULT_THREADS
    assert serve.invocation_threads({serve.THREADS_ENV: " 3 "}) == 3


@pytest.mark.parametrize("given", ["0", "-2", "many", "1.5"])
def test_a_thread_count_that_is_not_a_positive_whole_number_is_refused(given: str) -> None:
    with pytest.raises(ConfigError, match=serve.THREADS_ENV):
        serve.invocation_threads({serve.THREADS_ENV: given})


def test_serve_exits_with_a_configuration_error_for_a_bad_thread_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(serve.THREADS_ENV, "none")
    assert serve.main(lambda: Gathering(1), ["serve"]) == serve.EXIT_CONFIG
