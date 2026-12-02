"""The FAIR Assessor resolves a published record's DOI through the tool gateway and checks the
registered record, with the PID resolver's own servers (`dd_mcp_pid`) served in process and the
registries' HTTP replaced by canned answers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from dd_agent_advisor_fairness.agent import FairAssessor
from dd_agent_advisor_fairness.classes import FairnessReport, PublishedRecord
from dd_agent_advisor_fairness.resolve import bare, licence, registered_record
from dd_harness.gateway.config import ToolServer, tools_digest
from dd_harness.testing import TEST_PRINCIPAL, make_conductor, request
from dd_harness.testing.tools import fake_gateway, tools_profile
from dd_mcp_pid.app import mcp_server
from dd_mcp_pid.dois import Crossref, DataCite
from dd_mcp_pid.http import Http
from dd_mcp_pid.tools import Registry, doi_registry
from dd_sdk.contract.models import Envelope, OutcomeStatus
from dd_sdk.evidence import DOCUMENT_CANONICALISATION

DATASET = "10.5281/zenodo.123"
ARTICLE = "10.1038/sdata.2016.18"
BROKEN = "10.1000/broken"
ORCID = "https://orcid.org/0000-0002-1825-0097"
ANSWERS: dict[str, Any] = {
    f"/dois/{DATASET}": {
        "data": {
            "attributes": {
                "doi": DATASET,
                "titles": [{"title": "Leaf spectra of upland grasses"}],
                "creators": [
                    {"name": "Doe, Jane", "nameIdentifiers": [{"nameIdentifier": ORCID}]},
                    {"name": "Roe, Richard"},
                ],
                "subjects": [{"subject": "Botany"}],
                "formats": ["text/csv"],
                "rightsList": [{"rightsIdentifier": "cc-by-4.0", "rightsIdentifierScheme": "SPDX"}],
                "url": "https://zenodo.org/records/123",
            }
        }
    },
    f"/works/{ARTICLE}": {
        "message": {
            "DOI": ARTICLE,
            "title": ["The FAIR Guiding Principles"],
            "author": [{"given": "Mark", "family": "Wilkinson"}],
            "URL": "https://doi.org/10.1038/sdata.2016.18",
        }
    },
}


def answer(req: httpx.Request) -> httpx.Response:
    if req.url.path.endswith(BROKEN):
        return httpx.Response(500)
    found = ANSWERS.get(req.url.path)
    return httpx.Response(200, json=found) if found is not None else httpx.Response(404)


def registries() -> dict[str, Registry]:
    def http(name: str) -> Http:
        return Http(name, transport=httpx.MockTransport(answer), pauses=())

    return {
        "datacite": doi_registry("DataCite", DataCite(http("DataCite"))),
        "crossref": doi_registry("Crossref", Crossref(http("Crossref"))),
    }


def tool_server(registry: Registry) -> ToolServer:
    listed = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in registry.tools]
    return ToolServer(
        name=registry.name,
        url=f"http://127.0.0.1:8310/{registry.name}/mcp",
        id_field="doi",
        canonicalisation=DOCUMENT_CANONICALISATION,
        tools_sha256=tools_digest(listed),
    )


def run(
    tmp_path: Path, record: PublishedRecord, granted: tuple[str, ...] = ("datacite", "crossref")
) -> Envelope:
    served = registries()
    serve: Callable[[ToolServer], Any] = lambda s: mcp_server(served[s.name])  # noqa: E731
    conductor = make_conductor(
        tmp_path / "runs",
        FairAssessor(),
        profile=tools_profile(tmp_path, {"advisor.fairness": list(granted)}),
        gateway=fake_gateway(*(tool_server(r) for r in served.values()), serve=serve),
    )
    env = conductor.invoke(request("advisor.fairness", record), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement
    assert conductor.grounding_reports[env.invocation_id].passed
    return env


def checks(payload: FairnessReport) -> dict[str, tuple[bool, str | None]]:
    return {c.check: (c.met, c.assessed_from) for c in payload.checks}


def test_the_card_declares_both_doi_resolvers() -> None:
    declared = {(use.server, tool) for use in FairAssessor.spec.tools for tool in use.tools}
    assert {("datacite", "get_doi"), ("crossref", "get_doi")} <= declared


def test_a_datacite_doi_is_checked_on_its_registered_record_and_cited(tmp_path: Path) -> None:
    given = PublishedRecord(identifier=f"https://doi.org/{DATASET}", title="Leaf spectra")
    env = run(tmp_path, given)
    payload = env.payload_as(FairnessReport)
    assert payload.registry_outcome == "resolved"
    found = checks(payload)
    # Given nothing but a title, yet the registered record holds keywords, formats and a licence.
    assert found["keywords-present"] == (True, "registered")
    assert found["open-format"] == (True, "registered")
    assert found["licence-open"] == (True, "registered")
    assert found["creators-identified"] == (False, "registered")
    assert f"tool:datacite/{DATASET}" in {ref.source_id for ref in payload.grounded_on}
    assert any(ref.source_id == f"tool:datacite/{DATASET}" for ref in env.tool_retrievals)


def test_where_given_and_registered_disagree_the_fields_are_named(tmp_path: Path) -> None:
    given = PublishedRecord(
        identifier=DATASET,
        title="Leaf spectra of upland grasses",
        creators=["Jane Doe", "Someone Else"],
        keywords=["botany"],
        licence="CC0-1.0",
    )
    payload = run(tmp_path, given).payload_as(FairnessReport)
    assert set(payload.record_differences) == {"creators", "licence"}


def test_a_doi_datacite_does_not_hold_is_resolved_through_crossref(tmp_path: Path) -> None:
    given = PublishedRecord(identifier=ARTICLE, keywords=["FAIR"], formats=["text/csv"])
    payload = run(tmp_path, given).payload_as(FairnessReport)
    assert payload.registry_outcome == "resolved"
    found = checks(payload)
    assert found["title-present"] == (True, "registered")
    # Crossref gives no keywords or formats: those checks are made on what was given.
    assert found["keywords-present"] == (True, "given")
    assert found["open-format"] == (True, "given")
    assert f"tool:crossref/{ARTICLE}" in {ref.source_id for ref in payload.grounded_on}


@pytest.mark.parametrize(
    ("identifier", "granted", "outcome"),
    [
        ("10.1000/nowhere", ("datacite", "crossref"), "not_found"),
        (BROKEN, ("datacite", "crossref"), "unavailable"),
        ("https://example.org/data", ("datacite", "crossref"), "not_doi"),
        (DATASET, (), "not_asked"),
    ],
)
def test_a_doi_not_resolved_is_checked_on_what_was_given_and_says_why(
    tmp_path: Path, identifier: str, granted: tuple[str, ...], outcome: str
) -> None:
    given = PublishedRecord(identifier=identifier, title="Leaf spectra")
    payload = run(tmp_path, given, granted).payload_as(FairnessReport)
    assert payload.registry_outcome == outcome
    assert {c.assessed_from for c in payload.checks} == {"given"}
    assert payload.record_differences == []
    assert not any(ref.source_id.startswith("tool:") for ref in payload.grounded_on)


def test_a_record_without_an_identifier_is_not_looked_up(tmp_path: Path) -> None:
    payload = run(tmp_path, PublishedRecord(title="Leaf spectra")).payload_as(FairnessReport)
    assert payload.registry_outcome is None
    assert {c.assessed_from for c in payload.checks} == {"given"}


def test_a_doi_is_read_bare_whatever_its_form() -> None:
    for form in (DATASET, f"https://doi.org/{DATASET}", f"doi:{DATASET.upper()}"):
        assert bare(form) == DATASET
    assert bare("https://example.org/10.1/x") is None


def test_a_known_licence_uri_reads_as_its_spdx_identifier() -> None:
    assert licence(["https://creativecommons.org/licenses/by/4.0/legalcode"]) == "CC-BY-4.0"
    assert licence(["http://www.example.org/terms"]) == "http://www.example.org/terms"
    assert licence([]) is None


def test_the_access_protocol_is_read_from_where_the_doi_resolves() -> None:
    assert registered_record({"url": "https://zenodo.org/records/1"}).access_protocol == "https"
    assert registered_record({}).access_protocol is None
