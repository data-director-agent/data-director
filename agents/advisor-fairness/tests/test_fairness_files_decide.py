"""Where a published record's files were checked, the formats identified in them, not the media
types declared, decide the open format check and the 2-star and 3-star rating; the files' data
checks become FAIR checks, which are left out where the files were not checked."""

from __future__ import annotations

import json
from importlib.resources import files

from dd_agent_advisor_fairness import formats
from dd_agent_advisor_fairness.artefacts import FilesChecked
from dd_agent_advisor_fairness.classes import ArtefactCheck, ArtefactStatus, PublishedRecord
from dd_agent_advisor_fairness.feedback import judge
from dd_agent_advisor_fairness.formats import Kind
from dd_agent_advisor_fairness.rules import load_checks
from dd_agent_advisor_fairness.stars import load_stars, rate
from dd_formats import lookup

RULES = load_checks()
STAR_TABLE = load_stars(checks=[r.check for r in RULES])
CSV_DECLARED = PublishedRecord(
    identifier="10.5281/zenodo.123",
    title="Leaf spectra",
    licence="CC-BY-4.0",
    formats=["text/csv"],
    related_identifiers=["10.1000/article.1"],
)
SPREADSHEET = Kind(open=False, structured=True)
TABLE = Kind(open=True, structured=True)
FILE_CHECKS = ("data_dictionary", "tables_well_formed", "units")


def checked(*kinds: Kind, outcome: str = "fetched", **statuses: str) -> FilesChecked:
    answered = tuple(
        ArtefactCheck(artefact_check=name, artefact_status=ArtefactStatus(status))
        for name, status in statuses.items()
    )
    return FilesChecked(outcome, "", answered, (), kinds)


def verdicts_by_check(record: PublishedRecord, files: FilesChecked | None) -> dict[str, bool]:
    return {v.rule.check: v.met for v in judge(RULES, record, draft=False, files=files)}


def test_the_files_formats_override_those_declared() -> None:
    files = checked(SPREADSHEET)
    rating = rate(
        STAR_TABLE, judge(RULES, CSV_DECLARED, draft=False, files=files), CSV_DECLARED, files
    )
    assert rating.from_files
    assert rating.stars == 2
    assert verdicts_by_check(CSV_DECLARED, files)["open-format"] is False


def test_an_open_table_beside_a_spreadsheet_earns_the_third_star() -> None:
    files = checked(SPREADSHEET, TABLE)
    verdicts = judge(RULES, CSV_DECLARED, draft=False, files=files)
    assert rate(STAR_TABLE, verdicts, CSV_DECLARED, files).stars >= 3


def test_files_not_fetched_leave_the_declared_formats_to_decide() -> None:
    files = checked(outcome="not_found")
    verdicts = judge(RULES, CSV_DECLARED, draft=False, files=files)
    rating = rate(STAR_TABLE, verdicts, CSV_DECLARED, files)
    assert not rating.from_files
    assert rating.stars == len(STAR_TABLE)
    assert not any(v.from_files for v in verdicts)


def test_a_document_is_open_but_earns_no_structured_star() -> None:
    pdf = CSV_DECLARED.model_copy(update={"formats": ["application/pdf"]})
    assert verdicts_by_check(pdf, None)["open-format"] is True
    assert rate(STAR_TABLE, judge(RULES, pdf, draft=False), pdf).stars == 1


def test_the_files_data_checks_are_assessed_only_where_they_apply() -> None:
    unchecked = verdicts_by_check(CSV_DECLARED, None)
    assert not set(unchecked) & {"data-dictionary", "tables-well-formed", "units-given"}
    files = checked(
        TABLE, data_dictionary="met", tables_well_formed="not_met", units="not_applicable"
    )
    by_check = {v.rule.check: v for v in judge(RULES, CSV_DECLARED, draft=False, files=files)}
    assert by_check["data-dictionary"].met and by_check["data-dictionary"].from_files
    assert by_check["tables-well-formed"].met is False
    assert "units-given" not in by_check


def test_the_two_format_tables_agree_where_both_judge_a_format() -> None:
    """The artefact checks judge formats by PRONOM identifier; this agent, when the files were not
    inspected, by declared media type. Where a PRONOM record's media type is in this agent's table,
    the two say the same of whether it is open."""
    text = (files("dd_artefact_checks") / "openness.json").read_text(encoding="utf-8")
    by_media_type = formats.table()
    disagree = []
    for entry in json.loads(text)["formats"]:
        for puid in entry["puids"]:
            record = lookup(puid)
            assert record is not None, puid
            for media_type in record.media_types:
                kind = by_media_type.get(media_type.lower())
                if kind is not None and kind.open != entry["open"]:
                    disagree.append((puid, media_type))
    assert disagree == []
