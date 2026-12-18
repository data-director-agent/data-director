"""A setup answer that something recorded since contradicts (#1698), and a model's suggested
answers (#908): shown beside the answer, never marking a step, until the researcher answers again
(docs/specs/projects.md, rule 20; `dd_harness.progress.contradictions`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from dd_harness import intake, progress
from dd_harness.project_facts import intake_answers
from dd_harness.projects import ProjectStore
from dd_harness.testing import TEST_PRINCIPAL
from dd_harness.testing.storage import drafted_readme
from dd_sdk.contract.models import (
    Derivation,
    Envelope,
    IntakeAnswer,
    IntakeSuggestion,
    Reply,
    new_invocation_id,
)
from dd_sdk.intake import NO, NOT_SURE, YES, question

SENSITIVE = "intake.sensitive"
MANDATED = "intake.repository-mandated"


def chose(entry: int) -> dict[str, Any]:
    return {"event": progress.ENTRY_CHOSEN, "entry": entry}


def answered(question_id: str, *values: str) -> dict[str, Any]:
    return {"event": progress.INTAKE_ANSWERED, "question_id": question_id, "answer_values": values}


def suggested(question_id: str, *values: str) -> dict[str, Any]:
    return {
        "event": progress.INTAKE_SUGGESTED,
        "question_id": question_id,
        "answer_values": values,
        "because": "The data are health records about people.",
    }


def fact(event: str, kind: str, verdict: str | None = None) -> dict[str, Any]:
    facts = {
        "sensitivity": {
            "fact_kind": "sensitivity",
            "fact_subject": "patient_name",
            "sensitive_subject": "personal",
            "sensitivity_decision": "undecided",
            "proposed_because": "The field name suggests a person's name.",
        },
        "required_repository": {
            "fact_kind": "required_repository",
            "fact_subject": "dbGaP",
            "fact_repository_name": "dbGaP",
        },
    }
    return {"event": event, "fact": facts[kind], **({"verdict": verdict} if verdict else {})}


def decision(events: list[dict[str, Any]], question_id: str) -> dict[str, Any]:
    return next(d for d in progress.decisions(events) if d["question_id"] == question_id)


def skipped_by_no(question_id: str) -> dict[str, str]:
    return dict.fromkeys(question(question_id).skips([NO]), "skipped")


def test_a_later_yes_in_the_conversation_contradicts_no_and_reopens_once_answered() -> None:
    # The researcher said "No" at setup, then "Yes" in the conversation, which the model suggested.
    events = [chose(2), answered(SENSITIVE, NO), suggested(SENSITIVE, YES)]
    # The suggestion marks nothing: the steps stay skipped, and the decision says why.
    assert progress.step_states(events) == skipped_by_no(SENSITIVE)
    against = decision(events, SENSITIVE)["contradicted_by"]
    assert against["source"] == progress.BY_CONVERSATION
    assert against["values"] == [YES]
    assert against["labels"] and against["because"]
    # Once the researcher confirms, the steps are open again and nothing contradicts the answer.
    confirmed = [*events, answered(SENSITIVE, YES)]
    assert progress.step_states(confirmed) == {}
    assert decision(confirmed, SENSITIVE)["contradicted_by"] is None


@pytest.mark.parametrize(
    ("kind", "question_id"), [("sensitivity", SENSITIVE), ("required_repository", MANDATED)]
)
@pytest.mark.parametrize("event", [progress.FACT_PROPOSED, progress.FACT_DECIDED])
def test_a_fact_recorded_after_no_contradicts_it(kind: str, question_id: str, event: str) -> None:
    events = [chose(2), answered(question_id, NO), fact(event, kind, "confirmed")]
    against = decision(events, question_id)["contradicted_by"]
    assert against["source"] == progress.BY_FINDING
    assert against["values"] == [YES]
    assert progress.step_states(events) == skipped_by_no(question_id)


def test_a_fact_recorded_before_the_answer_or_rejected_contradicts_nothing() -> None:
    before = [chose(2), fact(progress.FACT_PROPOSED, "sensitivity"), answered(SENSITIVE, NO)]
    assert decision(before, SENSITIVE)["contradicted_by"] is None
    rejected = [
        chose(2),
        answered(SENSITIVE, NO),
        fact(progress.FACT_DECIDED, "sensitivity", "rejected"),
    ]
    assert decision(rejected, SENSITIVE)["contradicted_by"] is None


@pytest.mark.parametrize("answer", [YES, NOT_SURE])
def test_a_fact_contradicts_only_no(answer: str) -> None:
    events = [chose(2), answered(SENSITIVE, answer), fact(progress.FACT_PROPOSED, "sensitivity")]
    assert decision(events, SENSITIVE)["contradicted_by"] is None


def test_a_suggestion_equal_to_the_answer_contradicts_nothing() -> None:
    events = [chose(2), answered(SENSITIVE, NO), suggested(SENSITIVE, NO)]
    assert decision(events, SENSITIVE)["contradicted_by"] is None


def test_a_suggestion_for_an_unanswered_question_is_suggested_not_answered() -> None:
    events = [chose(2), suggested(SENSITIVE, YES)]
    assert progress.intake_suggestions(events) == {SENSITIVE: (YES,)}
    assert progress.step_states(events) == {}
    card = {q["question_id"]: q for q in intake.describe(events)["questions"]}
    assert card[SENSITIVE]["answer_values"] is None
    assert card[SENSITIVE]["suggested_values"] == [YES]
    assert intake.state(events) == intake.PENDING
    answered_since = [*events, answered(SENSITIVE, NO)]
    assert progress.intake_suggestions(answered_since) == {}


def test_the_model_is_told_an_answer_is_contradicted() -> None:
    events = [chose(2), answered(SENSITIVE, NO), suggested(SENSITIVE, YES)]
    told = {a["intake_question_id"]: a for a in intake_answers(progress.decisions(events))}
    said = IntakeAnswer.model_validate(told[SENSITIVE])
    assert said.contradicted_by == progress.BY_CONVERSATION
    assert said.contradicted_labels
    plain = intake_answers(progress.decisions([chose(2), answered(SENSITIVE, NO)]))
    assert all(IntakeAnswer.model_validate(a).contradicted_by is None for a in plain)


@pytest.fixture
def store(tmp_path: Path) -> ProjectStore:
    return ProjectStore(tmp_path / "projects")


def _reply(project_id: str, *suggestions: IntakeSuggestion) -> Envelope:
    payload = Reply(
        reply_text="Noted.",
        reply_derivation=Derivation.MODEL,
        intake_suggestions=list(suggestions),
    )
    return drafted_readme().model_copy(
        update={
            "project_id": project_id,
            "invocation_id": new_invocation_id(),
            "payload": payload,
            "payload_schema": None,
        }
    )


def _suggestions(store: ProjectStore, project_id: str) -> list[dict[str, Any]]:
    return [e for e in store.events(project_id) if e["event"] == progress.INTAKE_SUGGESTED]


def test_a_replys_suggestions_are_recorded_caused_by_its_run_and_only_those_that_fit(
    store: ProjectStore,
) -> None:
    project_id = store.create(acted_for=TEST_PRINCIPAL, caused_by="test")
    store.choose_entry(project_id, 3, acted_for=TEST_PRINCIPAL, caused_by="test")
    store.answer_intake(project_id, MANDATED, [NO], acted_for=TEST_PRINCIPAL, caused_by="test")
    run = _reply(
        project_id,
        IntakeSuggestion(intake_question_id=MANDATED, suggested_values=[YES]),
        # Not asked from entry point 3, "Not sure", the same as the answer, and not a question.
        IntakeSuggestion(intake_question_id=SENSITIVE, suggested_values=[YES]),
        IntakeSuggestion(intake_question_id=MANDATED, suggested_values=[NOT_SURE]),
        IntakeSuggestion(intake_question_id=MANDATED, suggested_values=[NO]),
        IntakeSuggestion(intake_question_id="intake.unknown", suggested_values=[YES]),
    )
    assert store.after_run(run, acted_for=TEST_PRINCIPAL) is None
    [recorded] = _suggestions(store, project_id)
    assert (recorded["question_id"], recorded["caused_by"]) == (MANDATED, run.invocation_id)
    # Recorded as a suggestion, never an answer: the step stays skipped until the researcher says.
    assert store.progress(project_id)["steps"] == skipped_by_no(MANDATED)
    [mandated] = [
        d for d in store.progress(project_id)["decisions"] if d["question_id"] == MANDATED
    ]
    assert mandated["contradicted_by"]["source"] == progress.BY_CONVERSATION


def test_a_deleted_project_takes_no_suggestion(store: ProjectStore) -> None:
    project_id = store.create(acted_for=TEST_PRINCIPAL, caused_by="test")
    store.choose_entry(project_id, 2, acted_for=TEST_PRINCIPAL, caused_by="test")
    store.delete(project_id, acted_for=TEST_PRINCIPAL, caused_by="test")
    run = _reply(project_id, IntakeSuggestion(intake_question_id=SENSITIVE, suggested_values=[YES]))
    assert store.after_run(run, acted_for=TEST_PRINCIPAL) is None
    assert _suggestions(store, project_id) == []
