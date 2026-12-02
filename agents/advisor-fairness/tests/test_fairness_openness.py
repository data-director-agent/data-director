"""The FAIR Assessor looks a record's licence up in the SPDX licence list and its formats up in the
Library of Congress's format descriptions, through the tool gateway, with the real servers served
in process: SPDX's flags let a licence the rule table does not list count as open, and the
descriptions are cited without deciding any check."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server import Server, ServerRequestContext
from mcp_types import CallToolRequestParams, CallToolResult, ListToolsResult

from dd_agent_advisor_fairness.agent import FairAssessor
from dd_agent_advisor_fairness.classes import FairnessReport, PublishedRecord
from dd_agent_advisor_fairness.openness import FDD, SPDX
from dd_format_sustainability import FACTORS, FormatDescription, Release, Snapshot
from dd_harness.gateway.config import ToolServer, tools_digest
from dd_harness.testing import TEST_PRINCIPAL, make_conductor, request
from dd_harness.testing.tools import fake_gateway, tools_profile
from dd_mcp_fdd.tools import Tools as FddTools
from dd_mcp_spdx.tools import Tools as SpdxTools
from dd_sdk.contract.models import Envelope, OutcomeStatus
from dd_sdk.evidence import DOCUMENT_CANONICALISATION

ID_FIELDS = {SPDX: "licenseId", FDD: "fdd_id"}


def described(fdd_id: str, media_type: str) -> FormatDescription:
    return FormatDescription(
        fdd_id=fdd_id,
        name=f"Example {fdd_id}",
        short_name=None,
        short_description="An example.",
        status="Full",
        updated="2024-05-06",
        url=f"https://www.loc.gov/preservation/digital/formats/fdd/{fdd_id}.shtml",
        puids=(),
        media_types=(media_type,),
        extensions=(),
        factors=dict.fromkeys(FACTORS),
    )


def tools_for(name: str) -> Any:
    if name == SPDX:
        return SpdxTools()
    release = Release("2026-12", "test", "fdd.jsonl.gz", "0" * 64, 1)
    return FddTools(Snapshot(release, [described("fdd000323", "text/csv")]))


def served(tools: Any) -> Server[Any]:
    """An MCP server answering `tools` (a server's `Tools`), whatever the transport."""

    async def listing(_ctx: ServerRequestContext[Any, Any], _params: Any) -> ListToolsResult:
        return ListToolsResult(tools=list(tools.listed))

    async def calling(
        _ctx: ServerRequestContext[Any, Any], params: CallToolRequestParams
    ) -> CallToolResult:
        result: CallToolResult = tools.call(params.name, dict(params.arguments or {}))
        return result

    return Server(tools.name, on_list_tools=listing, on_call_tool=calling)


def listed(name: str) -> ToolServer:
    tools = [
        t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools_for(name).listed
    ]
    return ToolServer(
        name=name,
        url=f"http://127.0.0.1:8400/{name}/mcp",
        id_field=ID_FIELDS[name],
        canonicalisation=DOCUMENT_CANONICALISATION,
        tools_sha256=tools_digest(tools),
    )


def run(tmp_path: Path, record: PublishedRecord, *, granted: bool = True) -> FairnessReport:
    tmp_path.mkdir(parents=True, exist_ok=True)
    conductor = make_conductor(
        tmp_path / "runs",
        FairAssessor(),
        profile=tools_profile(tmp_path, {"advisor.fairness": [SPDX, FDD] if granted else []}),
        gateway=fake_gateway(
            listed(SPDX), listed(FDD), serve=lambda server: served(tools_for(server.name))
        ),
    )
    env: Envelope = conductor.invoke(request("advisor.fairness", record), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement
    assert conductor.grounding_reports[env.invocation_id].passed
    return env.payload_as(FairnessReport)


def licence_open(report: FairnessReport) -> bool:
    return next(c.met for c in report.checks if c.check == "licence-open")


def cited(report: FairnessReport) -> set[str]:
    return {ref.source_id for ref in report.grounded_on}


def test_the_card_declares_the_licence_and_format_tools() -> None:
    declared = {use.server for use in FairAssessor.spec.tools}
    assert {SPDX, FDD} <= declared


def test_a_licence_spdx_marks_open_counts_and_its_record_is_cited(tmp_path: Path) -> None:
    report = run(tmp_path, PublishedRecord(title="Leaf spectra", licence="MIT"))
    assert report.licence_outcome == "found"
    assert licence_open(report)
    assert f"tool:{SPDX}/MIT" in cited(report)


def test_a_licence_spdx_does_not_mark_open_does_not_count(tmp_path: Path) -> None:
    report = run(tmp_path, PublishedRecord(title="Leaf spectra", licence="CC-BY-NC-4.0"))
    assert report.licence_outcome == "found"
    assert not licence_open(report)


def test_a_licence_the_table_lists_counts_whatever_spdx_flags(tmp_path: Path) -> None:
    report = run(tmp_path, PublishedRecord(title="Leaf spectra", licence="PDDL-1.0"))
    assert licence_open(report)


def test_a_licence_spdx_does_not_hold_is_said_so(tmp_path: Path) -> None:
    report = run(tmp_path, PublishedRecord(title="Leaf spectra", licence="Ask us"))
    assert report.licence_outcome == "not_found"
    assert not licence_open(report)


def test_without_a_grant_only_the_table_decides(tmp_path: Path) -> None:
    record = PublishedRecord(title="Leaf spectra", licence="MIT", formats=["text/csv"])
    report = run(tmp_path, record, granted=False)
    assert report.licence_outcome == "not_asked"
    assert not licence_open(report)
    assert report.format_descriptions == []


def test_format_descriptions_are_cited_and_decide_no_check(tmp_path: Path) -> None:
    record = PublishedRecord(title="Leaf spectra", formats=["text/csv", "image/x-unknown"])
    with_descriptions = run(tmp_path / "granted", record)
    without = run(tmp_path / "not", record, granted=False)
    assert with_descriptions.format_descriptions == ["fdd000323"]
    assert f"tool:{FDD}/fdd000323" in cited(with_descriptions)
    verdicts = {c.check: c.met for c in with_descriptions.checks}
    assert verdicts == {c.check: c.met for c in without.checks}
