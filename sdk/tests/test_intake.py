"""The project intake's questions, as Blueprint data (docs/specs/orchestration.md, invariant 20)."""

from __future__ import annotations

import re

import pytest

from dd_sdk.contract.facts import FactKind
from dd_sdk.contract.models import QUESTION_KEY_PATTERN, Question, QuestionKind
from dd_sdk.intake import (
    ENTRY,
    FACT_CONTRADICTS,
    INTAKE,
    NO,
    NOT_SURE,
    YES,
    IntakeQuestion,
    question,
)
from dd_sdk.process_flow import ENTRIES, OUT_OF_SCOPE, PHASES, STEPS

# The steps each answer marks skipped (Blueprint §8, docs/specs/intake-reading.md). "Not sure" and
# an answer not listed mark nothing.
EXPECTED_SKIPS: dict[str, dict[str, set[str]]] = {
    "intake.dmp": {YES: {"setup.dmp-create"}, NO: {"setup.dmp-review"}},
    "intake.sensitive": {
        NO: {"governance.sensitive-data-identify", "governance.sensitive-data-handle"}
    },
    "intake.repository-mandated": {YES: {"repository.recommend"}, NO: {"repository.mandated"}},
}


def test_the_intake_asks_the_entry_question_first_then_the_decision_points() -> None:
    ids = [q.id for q in INTAKE]
    assert ids[0] == ENTRY
    assert set(ids[1:]) == set(EXPECTED_SKIPS)
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("q", INTAKE, ids=lambda q: q.id)
def test_each_question_converts_to_a_core_choice_question(q: IntakeQuestion) -> None:
    asked = q.as_question()
    assert Question.model_validate(asked.model_dump()) == asked
    assert asked.question_kind is QuestionKind.CHOICE
    assert asked.question_key == q.id.removeprefix("intake.")
    assert re.fullmatch(QUESTION_KEY_PATTERN, asked.question_key)
    assert asked.question_prompt == q.prompt
    assert [o.option_value for o in asked.question_options or []] == [o.value for o in q.options]
    assert not asked.question_multiple
    assert not asked.question_other


@pytest.mark.parametrize("q", INTAKE, ids=lambda q: q.id)
def test_every_effect_names_a_known_step_and_keeps_scope_apart(q: IntakeQuestion) -> None:
    # A question either skips steps in scope or records a branch between steps out of scope, as
    # the plan question does (Figure 1); it never mixes the two.
    skipped = {s for o in q.options for s in o.skips}
    assert skipped <= STEPS, f"{q.id} skips unknown steps {skipped - STEPS}"
    assert skipped <= OUT_OF_SCOPE or not skipped & OUT_OF_SCOPE, f"{q.id} mixes scopes"


def test_each_decision_sits_before_a_step_of_the_flow_and_no_later_than_what_it_skips() -> None:
    # The journey map draws each decision before its step (§8's diamonds); the entry question is
    # drawn as the entry points instead.
    order = {s: i for i, s in enumerate(s for p in PHASES for s in (st.id for st in p.steps))}
    for q in INTAKE:
        if q.id == ENTRY:
            assert not q.before
            continue
        assert q.before in STEPS
        for o in q.options:
            assert all(order[q.before] <= order[s] for s in o.skips)


def test_the_entry_questions_values_are_exactly_the_entry_numbers() -> None:
    entry = question(ENTRY)
    assert {o.value for o in entry.options} == {str(e.number) for e in ENTRIES}
    assert not entry.skips(o.value for o in entry.options)


@pytest.mark.parametrize("q", [q for q in INTAKE if q.id != ENTRY], ids=lambda q: q.id)
def test_every_question_but_the_entry_offers_not_sure_which_skips_nothing(
    q: IntakeQuestion,
) -> None:
    assert NOT_SURE in {o.value for o in q.options}
    assert not q.skips([NOT_SURE])


@pytest.mark.parametrize("question_id", sorted(EXPECTED_SKIPS))
def test_each_answer_skips_the_steps_the_blueprint_branch_bypasses(question_id: str) -> None:
    q = question(question_id)
    assert {o.value for o in q.options} == {YES, NO, NOT_SURE}
    for value in (YES, NO, NOT_SURE):
        assert q.skips([value]) == EXPECTED_SKIPS[question_id].get(value, set())


def test_only_yes_to_sensitive_data_and_no_to_a_plan_carry_a_notice() -> None:
    noticed = {(q.id, o.value) for q in INTAKE for o in q.options if o.notice}
    assert noticed == {("intake.sensitive", YES), ("intake.dmp", NO)}
    assert not question("intake.sensitive").skips([YES])
    # The notice on "No" says writing a plan is still there; it skips only the review.
    assert question("intake.dmp").skips([NO]) == {"setup.dmp-review"}


def test_each_question_is_asked_only_from_the_entry_points_that_reach_its_step() -> None:
    numbers = {e.number for e in ENTRIES}
    for q in INTAKE:
        assert set(q.asked_from) <= numbers
    asked = {e.number: [q.id for q in INTAKE if q.asked_at(e.number)] for e in ENTRIES}
    assert asked[1] == asked[2] == [q.id for q in INTAKE]
    assert asked[3] == [ENTRY, "intake.repository-mandated"]
    # Before the entry point is known, only the entry question is asked.
    assert [q.id for q in INTAKE if q.asked_at(None)] == [ENTRY]


def test_an_unknown_question_is_refused() -> None:
    with pytest.raises(KeyError):
        question("intake.funder")


def test_a_contradicting_fact_points_to_yes_on_a_yes_or_no_question_whose_no_skips_steps() -> None:
    # A fact of the kind contradicts only "No", so "No" must skip something for it to matter and
    # "Yes" must be an option for it to point to (#1698).
    assert set(FACT_CONTRADICTS) <= set(FactKind)
    for question_id in FACT_CONTRADICTS.values():
        q = question(question_id)
        values = {o.value for o in q.options}
        assert {YES, NO} <= values
        assert q.skips([NO])
