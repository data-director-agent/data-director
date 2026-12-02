"""Each of the FAIR Assessor's checks names the community indicators it bears on, and the report
rates the data on the 5-star open data scheme, by rule."""

from __future__ import annotations

from pathlib import Path

import pytest

from dd_agent_advisor_fairness.agent import FairAssessor
from dd_agent_advisor_fairness.classes import FairnessReport, PublishedRecord
from dd_agent_advisor_fairness.feedback import judge
from dd_agent_advisor_fairness.rules import CHECKS, INDICATOR, load_checks
from dd_agent_advisor_fairness.stars import STARS, load_stars, rate
from dd_harness.testing import TEST_PRINCIPAL, make_conductor, request
from dd_sdk.contract.models import OutcomeStatus

RULES = load_checks()
STAR_TABLE = load_stars(checks=[r.check for r in RULES])
OPEN = PublishedRecord(
    identifier="10.5281/zenodo.123",
    title="Leaf spectra",
    licence="CC-BY-4.0",
    formats=["text/csv"],
    related_identifiers=["10.1000/article.1"],
)


def stars_of(record: PublishedRecord, *, draft: bool = False) -> int:
    return rate(STAR_TABLE, judge(RULES, record, draft=draft), record).stars


def test_every_check_names_rda_and_fairsfair_indicators_and_a_maturity() -> None:
    for rule in RULES:
        assert rule.indicators and all(INDICATOR.match(i) for i in rule.indicators)
        assert {i.split("-")[0] for i in rule.indicators} == {"RDA", "FsF"}
        assert rule.maturity is not None


def test_a_check_with_an_unknown_indicator_is_refused(tmp_path: Path) -> None:
    table = tmp_path / "checks.yaml"
    table.write_text(
        CHECKS.read_text(encoding="utf-8").replace("RDA-F2-01M", "F2-rich", 1), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="indicator"):
        load_checks(table)


def test_a_star_naming_an_unknown_check_is_refused(tmp_path: Path) -> None:
    table = tmp_path / "stars.yaml"
    table.write_text(
        STARS.read_text(encoding="utf-8").replace("[licence-open]", "[no-such-check]"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown checks"):
        load_stars(table, checks=[r.check for r in RULES])


def test_an_open_linked_record_in_csv_has_every_star() -> None:
    assert stars_of(OPEN) == len(STAR_TABLE)


def test_the_stars_are_cumulative() -> None:
    closed = OPEN.model_copy(update={"licence": "CC-BY-NC-4.0"})
    assert stars_of(closed) == 0
    proprietary = OPEN.model_copy(
        update={"formats": ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"]}
    )
    assert stars_of(proprietary) == 2
    unlinked = OPEN.model_copy(update={"related_identifiers": []})
    assert stars_of(unlinked) == len(STAR_TABLE) - 1


def test_a_draft_waits_for_its_doi_at_the_identifier_star() -> None:
    draft = OPEN.model_copy(update={"identifier": None})
    rating = rate(STAR_TABLE, judge(RULES, draft, draft=True), draft)
    assert rating.after_deposit
    assert rating.stars < len(STAR_TABLE)


def test_the_report_carries_the_indicators_and_the_rating(tmp_path: Path) -> None:
    conductor = make_conductor(tmp_path / "runs", FairAssessor())
    env = conductor.invoke(request("advisor.fairness", OPEN), acting_for=TEST_PRINCIPAL)
    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement
    report = env.payload_as(FairnessReport)
    assert all(check.indicators and check.maturity for check in report.checks)
    assert report.open_data_stars == len(STAR_TABLE)
    assert report.next_star_needs is None
