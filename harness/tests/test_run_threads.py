"""A conductor runs more top-level runs at once than Python's default pool would allow (#1423).

Each run holds a thread until its agent answers. With the default pool, min(32, CPUs + 4) threads,
a 4-core machine ran only 8 turns at a time across the whole deployment, however many people were
waiting and however idle the machine was.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

from dd_harness.testing import (
    TEST_PRINCIPAL,
    ScriptedAgent,
    make_conductor,
    record,
    request,
    review_of_input,
)
from dd_sdk.agent import AgentResult, RunContext
from dd_sdk.contract.models import Envelope, GroundingMode, InvocationRequest, OutcomeStatus

# More than the default pool gives a machine with up to 8 CPUs.
AT_ONCE = 13


def test_a_conductor_runs_more_runs_at_once_than_the_default_pool(tmp_path: Path) -> None:
    # Each run answers only once every run is inside its agent together.
    together = threading.Barrier(AT_ONCE, timeout=10)

    def behaviour(req: InvocationRequest, ctx: RunContext) -> AgentResult:
        together.wait()
        return review_of_input(req, ctx)

    conductor = make_conductor(tmp_path, ScriptedAgent(GroundingMode.NONE, behaviour))
    conductor.threads = AT_ONCE

    async def run_all() -> list[Envelope]:
        return await asyncio.gather(
            *(
                conductor.ainvoke(request("fake.none", record()), acting_for=TEST_PRINCIPAL)
                for _ in range(AT_ONCE)
            )
        )

    try:
        envelopes = asyncio.run(run_all())
    finally:
        conductor.close()
    assert {e.outcome.status for e in envelopes} == {OutcomeStatus.SUCCEEDED}
