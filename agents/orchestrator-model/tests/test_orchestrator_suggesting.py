"""A setup answer the researcher contradicts in the conversation (#1698): the model suggests the
answer they gave with `suggest_setup_answers`, the conductor records it as a suggestion, the
journey shows it beside the setup answer, and the next turn's note tells the model not to describe
the data by the setup answer (docs/specs/orchestration.md, invariants 8 and 20; suggesting.py)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_orchestrator import ScriptedModel, call, say
from test_orchestrator_entry import projects_of
from test_orchestrator_intake import intake_paragraph
from test_orchestrator_naming import in_project, tool_names, turn

from dd_agent_orchestrator_model.agent import ModelOrchestrator
from dd_agent_orchestrator_model.notes import intake_note
from dd_agent_orchestrator_model.suggesting import SUGGEST_TOOL
from dd_harness.testing import TEST_PRINCIPAL
from dd_sdk.agent import Derived
from dd_sdk.contract.models import (
    Derivation,
    IntakeAnswer,
    Message,
    OutcomeStatus,
    Reply,
)
from dd_sdk.contract.progress import ContradictionSource
from dd_sdk.intake import ENTRY, NO, NOT_SURE, YES, question

pytestmark = pytest.mark.requirement("DD-CONVERSATION")

SENSITIVE = "intake.sensitive"
HEALTH = "They are health records about people, for a dbGaP deposit."


def suggesting(*answers: dict[str, str]) -> ScriptedModel:
    return ScriptedModel(
        [call((SUGGEST_TOOL, {"answers": list(answers)})), say("Thanks, that matters here.")]
    )


def test_no_at_setup_then_yes_in_the_conversation_is_shown_and_reopens_once_confirmed(
    tmp_path: Path,
) -> None:
    model = suggesting({"question_id": SENSITIVE, "value": YES, "quote": HEALTH})
    conductor, project, conversation_id = in_project(tmp_path, model)
    projects = projects_of(conductor)
    for question_id, value in {ENTRY: "2", SENSITIVE: NO}.items():
        projects.answer_intake(
            project, question_id, [value], acted_for=TEST_PRINCIPAL, caused_by="test"
        )
    skipped = question(SENSITIVE).skips([NO])

    env = turn(conductor, conversation_id, HEALTH)

    assert env.outcome.status == OutcomeStatus.SUCCEEDED, env.outcome.statement
    assert SUGGEST_TOOL in tool_names(model.sent[0])
    [result] = model.sent[1]["messages"][-1]["results"]
    assert result["is_error"] is False
    [made] = env.payload_as(Reply).intake_suggestions or []
    assert (made.intake_question_id, made.suggested_values) == (SENSITIVE, [YES])
    assert ModelOrchestrator.spec.derivations["intake_suggestions"] == Derived(Derivation.MODEL)
    # A suggestion marks nothing; the journey says the answer is contradicted.
    where = projects.progress(project)
    assert skipped <= set(where["steps"])
    [decision] = [d for d in where["decisions"] if d["question_id"] == SENSITIVE]
    assert decision["contradicted_by"]["source"] == ContradictionSource.CONVERSATION

    # The next turn is told, so the model stops describing the data by the setup answer.
    turn(conductor, conversation_id, "What next?")
    note = model.sent[-1]["messages"][-1]["content"]
    plain = intake_note(
        Message(
            message_text="Hi",
            project_intake=[
                IntakeAnswer(
                    intake_question_id=SENSITIVE,
                    intake_question_prompt=question(SENSITIVE).prompt,
                    intake_answer_labels=[
                        o.label for o in question(SENSITIVE).options if o.value == NO
                    ],
                )
            ],
        )
    )
    told = intake_paragraph(note)
    assert plain is not None and told is not None and told != plain

    # Once the researcher confirms, the steps open again and nothing contradicts the answer.
    projects.answer_intake(project, SENSITIVE, [YES], acted_for=TEST_PRINCIPAL, caused_by="test")
    where = projects.progress(project)
    assert not skipped & set(where["steps"])
    [decision] = [d for d in where["decisions"] if d["question_id"] == SENSITIVE]
    assert decision["contradicted_by"] is None


@pytest.mark.parametrize(
    "answer",
    [
        {"question_id": SENSITIVE, "value": NOT_SURE, "quote": HEALTH},
        {"question_id": "intake.entry", "value": "2", "quote": HEALTH},
        {"question_id": SENSITIVE, "value": "maybe", "quote": HEALTH},
    ],
)
def test_a_suggestion_that_is_not_an_option_of_a_question_asked_is_refused(
    tmp_path: Path, answer: dict[str, str]
) -> None:
    model = suggesting(answer)
    conductor, project, conversation_id = in_project(tmp_path, model)
    projects_of(conductor).answer_intake(
        project, ENTRY, ["2"], acted_for=TEST_PRINCIPAL, caused_by="test"
    )
    env = turn(conductor, conversation_id, HEALTH)
    [result] = model.sent[1]["messages"][-1]["results"]
    assert result["is_error"] is True
    assert env.payload_as(Reply).intake_suggestions is None


def test_the_tool_is_offered_only_in_a_project_with_an_entry_point(tmp_path: Path) -> None:
    model = ScriptedModel([say("Where are you with your data?")])
    conductor, _, conversation_id = in_project(tmp_path, model)
    turn(conductor, conversation_id, "Hello")
    assert SUGGEST_TOOL not in tool_names(model.sent[0])
