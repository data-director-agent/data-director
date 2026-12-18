"""The FAIR Assessor checks a published record's files through the tool gateway, with the real
artefact checks server served in process over a mocked network."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from dd_agent_advisor_fairness.agent import DECLARED_FORMATS, FairAssessor
from dd_agent_advisor_fairness.artefacts import SERVER, TOOL
from dd_agent_advisor_fairness.classes import AssessedFrom, FairnessReport, PublishedRecord
from dd_artefact_fetch import Client
from dd_harness.gateway.config import ToolServer, tools_digest
from dd_harness.testing import TEST_PRINCIPAL, make_conductor, request
from dd_harness.testing.tools import fake_gateway, tools_profile
from dd_mcp_artefact_checks.app import mcp_server
from dd_mcp_artefact_checks.tools import Tools
from dd_sdk.contract.models import Envelope, OutcomeStatus
from dd_sdk.evidence import DOCUMENT_CANONICALISATION

DOI = "10.5281/zenodo.123"
RECORD = "https://zenodo.org/api/records/123"
FILES = {
    "README.md": b"# Data\n",
    "run.py": b"open('/home/someone/data.csv')\n",
    "spectra.csv": b"leaf,wavelength (nm),reflectance\nA,400,0.1\nB,410,0.2\n",
    "codebook.md": b"leaf: the leaf sampled\n",
}


def md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def zenodo(status: int | None = None) -> Client:
    """A client whose network is a Zenodo record holding FILES, or answers `status`."""
    listing = {
        "files": [
            {
                "key": name,
                "size": len(data),
                "checksum": f"md5:{md5(data)}",
                "links": {"self": f"{RECORD}/files/{name}/content"},
            }
            for name, data in FILES.items()
        ]
    }

    def answer(req: httpx.Request) -> httpx.Response:
        if status is not None:
            return httpx.Response(status)
        if str(req.url) == RECORD:
            return httpx.Response(200, json=listing)
        for name, data in FILES.items():
            if str(req.url) == f"{RECORD}/files/{name}/content":
                return httpx.Response(200, content=data)
        return httpx.Response(404)

    return Client(transport=httpx.MockTransport(answer), waits=(), sleep=lambda _: None)


def listed_server(tools: Tools) -> ToolServer:
    listed = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools.listed]
    return ToolServer(
        name=SERVER,
        url=f"http://127.0.0.1:8315/{SERVER}/mcp",
        id_field="identifier",
        canonicalisation=DOCUMENT_CANONICALISATION,
        tools_sha256=tools_digest(listed),
    )


def run(
    tmp_path: Path,
    identifier: str | None = DOI,
    *,
    granted: bool = True,
    client: Callable[[], Client] = zenodo,
) -> Envelope:
    tools = Tools(client=client())
    serve: Callable[[ToolServer], Any] = lambda _server: mcp_server(tools)  # noqa: E731
    conductor = make_conductor(
        tmp_path / "runs",
        FairAssessor(),
        profile=tools_profile(tmp_path, {"advisor.fairness": [SERVER] if granted else []}),
        gateway=fake_gateway(listed_server(tools), serve=serve),
    )
    record = PublishedRecord(identifier=identifier, title="Leaf spectra")
    env = conductor.invoke(request("advisor.fairness", record), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement
    assert conductor.grounding_reports[env.invocation_id].passed
    return env


def test_the_card_declares_the_artefact_checks_tool() -> None:
    declared = {(use.server, tool) for use in FairAssessor.spec.tools for tool in use.tools}
    assert (SERVER, TOOL) in declared


def test_a_granted_server_checks_the_files_and_the_report_cites_its_record(tmp_path: Path) -> None:
    env = run(tmp_path)
    payload = env.payload_as(FairnessReport)
    assert payload.artefact_fetch_outcome == "fetched"
    statuses = {c.artefact_check: c.artefact_status for c in payload.artefact_checks}
    assert statuses["readme"] == "met" and statuses["relative_paths"] == "not_met"
    where = {c.artefact_check: c.artefact_evidence for c in payload.artefact_checks}
    assert where["relative_paths"] == ["run.py:1"]
    assert f"tool:{SERVER}/{DOI}" in {ref.source_id for ref in payload.grounded_on}
    assert any(ref.source_id == f"tool:{SERVER}/{DOI}" for ref in env.tool_retrievals)


def test_without_a_grant_the_files_are_not_asked_about(tmp_path: Path) -> None:
    payload = run(tmp_path, granted=False).payload_as(FairnessReport)
    assert payload.artefact_fetch_outcome == "not_asked"
    assert payload.artefact_checks == []
    assert payload.checks  # the metadata checks are made as before


def test_an_identifier_no_rule_reads_is_said_so(tmp_path: Path) -> None:
    payload = run(tmp_path, "10.1000/journal.1").payload_as(FairnessReport)
    assert (payload.artefact_fetch_outcome, payload.artefact_checks) == ("unsupported", [])


def test_a_record_the_host_lacks_is_cited_with_its_outcome(tmp_path: Path) -> None:
    payload = run(tmp_path, client=lambda: zenodo(status=404)).payload_as(FairnessReport)
    assert (payload.artefact_fetch_outcome, payload.artefact_checks) == ("not_found", [])
    assert f"tool:{SERVER}/{DOI}" in {ref.source_id for ref in payload.grounded_on}


def test_a_host_that_fails_leaves_the_files_unchecked(tmp_path: Path) -> None:
    payload = run(tmp_path, client=lambda: zenodo(status=503)).payload_as(FairnessReport)
    assert (payload.artefact_fetch_outcome, payload.artefact_checks) == ("unavailable", [])


def test_a_record_without_an_identifier_is_not_looked_up(tmp_path: Path) -> None:
    payload = run(tmp_path, None).payload_as(FairnessReport)
    assert payload.artefact_fetch_outcome is None and payload.artefact_checks == []


def test_the_files_decide_the_open_format_and_the_stars(tmp_path: Path) -> None:
    payload = run(tmp_path).payload_as(FairnessReport)
    checks = {c.check: c for c in payload.checks}
    assert checks["open-format"].met
    assert checks["open-format"].assessed_from == AssessedFrom.files
    assert checks["data-dictionary"].met
    assert checks["data-dictionary"].assessed_from == AssessedFrom.files
    assert "tables-well-formed" in checks
    assert payload.open_data_stars_from == AssessedFrom.files


def test_without_files_the_declared_formats_decide_and_it_is_said(tmp_path: Path) -> None:
    payload = run(tmp_path, granted=False).payload_as(FairnessReport)
    checks = {c.check for c in payload.checks}
    assert not checks & {"data-dictionary", "tables-well-formed", "units-given"}
    assert payload.open_data_stars_from == AssessedFrom.given
    assert DECLARED_FORMATS in payload.limitations
