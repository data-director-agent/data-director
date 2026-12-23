"""A record that shares no subject with the dataset never comes before one that does (#1753)."""

from __future__ import annotations

from pathlib import Path

from dd_agent_advisor_standards.agent import OFF_SUBJECT_NOTE, StandardsAgent
from dd_agent_advisor_standards.classes import DatasetProfile, Recommendations
from dd_agent_advisor_standards.explain import TemplateExplainer
from dd_agent_advisor_standards.fairsharing.snapshot import SnapshotBackend
from dd_agent_advisor_standards.rank import Ranked, build_queries, rank
from dd_agent_advisor_standards.testing import make_conductor, request
from dd_harness.testing import TEST_PRINCIPAL

# A gait dataset, whose strongest lexical match is a music ontology ("performance").
GAIT = {
    "title": "Gait modelling dataset of performance under load",
    "themes": ["Clinical microbiology", "Biomechanics", "Medicine"],
    "keywords": ["gait", "musculoskeletal modelling"],
    "media_types": ["text/csv"],
}


def ranked(label: str, profile: DatasetProfile) -> list[Ranked]:
    (query,) = [q for q in build_queries(profile) if q.label == label]
    return rank(query, SnapshotBackend().search(query), profile)


def test_records_sharing_a_subject_come_first() -> None:
    found = [r.off_subject for r in ranked("terminologies", DatasetProfile(**GAIT))]
    assert True in found and False in found
    assert found == sorted(found)


def test_a_search_on_a_media_type_is_not_judged_by_subject() -> None:
    assert not any(r.off_subject for r in ranked("format:text/csv", DatasetProfile(**GAIT)))


def test_a_profile_with_no_themes_or_keywords_is_not_judged() -> None:
    profile = DatasetProfile(title=GAIT["title"])
    assert not any(r.off_subject for r in ranked("terminologies", profile))


def test_a_pick_that_shares_no_subject_says_so(runs_dir: Path) -> None:
    agent = StandardsAgent(retrieval=SnapshotBackend(), explainer=TemplateExplainer())
    conductor = make_conductor(runs_dir, agent, crate=False)
    env = conductor.invoke(
        request("advisor.standards", DatasetProfile(**GAIT)), acting_for=TEST_PRINCIPAL
    )
    noted = [OFF_SUBJECT_NOTE in i.notes for i in env.payload_as(Recommendations).items]
    assert True in noted and False in noted
