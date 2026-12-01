"""advisor.repository reads FAIRsharing's database records through the tool gateway
(docs/specs/agents.md, Tools; #1619): with a grant it cites the records the conductor recorded,
with none it reads the committed snapshot and says so, and when the server fails the snapshot
answers marked stale. The FAIRsharing server is the real `mcp-fairsharing`, served in process over
a mocked FAIRsharing; no network, no key."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from re3data_fixture import session_registry

from dd_agent_advisor_repository import gateway
from dd_agent_advisor_repository.agent import RepositoryAgent
from dd_agent_advisor_repository.classes import RepositoryNeeds, RepositoryOptions, RepositoryRef
from dd_agent_advisor_repository.records import from_fairsharing_json
from dd_agent_advisor_repository.snapshot import FairsharingSnapshot, Re3dataRegistry
from dd_harness.gateway.config import ToolServer, tools_digest
from dd_harness.testing import TEST_PRINCIPAL, make_conductor, request
from dd_harness.testing.tools import fake_gateway, tools_profile
from dd_mcp_fairsharing.app import server
from dd_mcp_fairsharing.client import Fairsharing
from dd_mcp_fairsharing.http import Http
from dd_mcp_fairsharing.tools import Tools
from dd_sdk.contract.models import Envelope, OutcomeStatus
from dd_sdk.evidence import DOCUMENT_CANONICALISATION

UKDS = "r3d100010230"
UKDS_DB = "FAIRsharing.1ky0cs"
GRANTED = {"advisor.repository": [gateway.SERVER]}
MANDATED = RepositoryNeeds(mandated=[RepositoryRef(name="UK Data Service")])
# FAIRsharing's public record route for UKDS, shaped as it answers (made up where it is silent).
UKDS_JSON = {
    "id": 2502,
    "name": "UK Data Service",
    "registry": "Database",
    "type": "repository",
    "metadata": {
        "doi": "10.25504/FAIRsharing.1ky0cs",
        "name": "UK Data Service",
        "abbreviation": "UKDS",
        "status": "ready",
        "data_access_condition": {"type": "partially open", "notes": "Open or controlled."},
        "data_deposition_condition": {"type": "open", "notes": "Mainly for ESRC researchers."},
        "data_curation": {"type": "manual"},
        "cross_references": [{"portal": "re3data", "name": "re3data:r3d100010230"}],
    },
    "tags": {"subjects": [{"label": "Economics"}, {"label": "Demographics"}]},
}


@pytest.fixture(scope="session")
def re3data(tmp_path_factory: pytest.TempPathFactory) -> Re3dataRegistry:
    return session_registry(tmp_path_factory)


def answering(request: httpx.Request) -> httpx.Response:
    if request.url.host == "fairsharing.org" and request.url.path.strip("/") == UKDS_DB:
        return httpx.Response(200, json=UKDS_JSON)
    return httpx.Response(404)


def failing(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503)


def fairsharing(handler: Callable[[httpx.Request], httpx.Response]) -> Tools:
    http = Http(transport=httpx.MockTransport(handler), sleep=lambda _s: None)
    return Tools(Fairsharing(http, "", ""))


def tool_server(tools: Tools) -> ToolServer:
    listed = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools.listed]
    return ToolServer(
        name=tools.name,
        url=f"http://127.0.0.1:8311/{tools.name}/mcp",
        id_field="id",
        canonicalisation=DOCUMENT_CANONICALISATION,
        tools_sha256=tools_digest(listed),
    )


def run(
    tmp_path: Path,
    re3data: Re3dataRegistry,
    *,
    grant: bool = True,
    handler: Callable[[httpx.Request], httpx.Response] = answering,
) -> Envelope:
    tools = fairsharing(handler)
    serve: Callable[[ToolServer], Any] = lambda _s: server(tools)  # noqa: E731
    conductor = make_conductor(
        tmp_path / "runs",
        RepositoryAgent(re3data, FairsharingSnapshot()),
        profile=tools_profile(tmp_path, GRANTED if grant else {}),
        gateway=fake_gateway(tool_server(tools), serve=serve),
    )
    env = conductor.invoke(request("advisor.repository", MANDATED), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement
    assert conductor.grounding_reports[env.invocation_id].passed
    return env


def database_refs(env: Envelope) -> list[str]:
    [candidate] = env.payload_as(RepositoryOptions).candidates
    return [g.source_id for g in candidate.grounded_on if g.source_id != UKDS]


def test_the_card_declares_the_fairsharing_server() -> None:
    assert [(u.server, u.tools) for u in RepositoryAgent.spec.tools] == [
        (gateway.SERVER, (gateway.TOOL,))
    ]


@pytest.mark.requirement("DD-TOOL-GATEWAY")
def test_with_a_grant_the_record_the_gateway_returned_is_cited(
    tmp_path: Path, re3data: Re3dataRegistry
) -> None:
    env = run(tmp_path, re3data)
    cited = f"tool:{gateway.SERVER}/{UKDS_DB}"
    assert database_refs(env) == [cited]
    assert [r.source_id for r in env.tool_retrievals] == [cited]
    assert cited in {e.source_id for e in env.evidence}
    [candidate] = env.payload_as(RepositoryOptions).candidates
    assert any("FAIRsharing on deposits" in n for n in candidate.notes)
    assert env.outcome.statement is not None
    assert gateway.NOT_GRANTED not in env.outcome.statement


@pytest.mark.requirement("DD-TOOL-GATEWAY")
def test_with_no_grant_the_snapshot_answers_and_the_statement_says_so(
    tmp_path: Path, re3data: Re3dataRegistry
) -> None:
    env = run(tmp_path, re3data, grant=False)
    assert env.tool_retrievals == []
    assert database_refs(env) == [UKDS_DB]
    refs = {e.source_id: e.snapshot_ref for e in env.evidence}
    assert not (refs[UKDS_DB] or "").endswith("(stale)")
    assert env.outcome.statement is not None
    assert gateway.NOT_GRANTED in env.outcome.statement


@pytest.mark.requirement("DD-TOOL-GATEWAY")
def test_a_failing_server_leaves_the_snapshot_to_answer_marked_stale(
    tmp_path: Path, re3data: Re3dataRegistry
) -> None:
    env = run(tmp_path, re3data, handler=failing)
    assert env.tool_retrievals == []
    assert database_refs(env) == [UKDS_DB]
    refs = {e.source_id: e.snapshot_ref for e in env.evidence}
    assert (refs[UKDS_DB] or "").endswith("(stale)")


def test_the_server_record_reads_as_the_public_route_does() -> None:
    answer = fairsharing(answering).call("get_record", {"id": UKDS_DB}).structured_content
    assert answer is not None
    [found] = answer["records"]
    assert gateway.database(found) == from_fairsharing_json(UKDS_JSON)
