"""The orchestrator's `suggest_setup_answers` tool (`agent.py`), which runs nothing: it suggests
answers to the project's setup questions that the researcher gave in their own words, for them to
confirm (docs/specs/orchestration.md, invariant 8; #908, #1698).

The setup questions (`dd_sdk.intake`) decide which steps are skipped. A researcher who types
instead of answering them, or who says later that what they answered no longer holds ("these are
health records about people" after "No" to sensitive data), has given an answer the journey cannot
follow. The model reads it, and the tool puts it on `Reply.intake_suggestions`, declared
model-derived. The conductor records it as a suggestion, never as an answer: it marks no step, the
setup card shows it chosen, and the journey shows it beside an answer it contradicts, offering to
revisit it. Only the researcher's answer changes a step. A suggestion is one fixed option, never
"Not sure", with the researcher's words it rests on.
"""

from __future__ import annotations

from collections.abc import Sequence

from dd_sdk.contract.models import IntakeSuggestion, Message
from dd_sdk.intake import ENTRY, INTAKE, NOT_SURE, IntakeQuestion
from dd_sdk.model import ToolCall, ToolResult, ToolSpec

SUGGEST_TOOL = "suggest_setup_answers"
# The longest quote taken, in characters: the researcher's sentence, not a document.
MAX_QUOTE = 500


def _asked(message: Message) -> list[IntakeQuestion]:
    """The setup questions beside the entry question asked from the project's entry point."""
    return [q for q in INTAKE if q.id != ENTRY and q.asked_at(message.project_entry)]


def suggest_tool(message: Message) -> ToolSpec | None:
    """The tool, offered in a project whose entry point asks a setup question; None otherwise."""
    if message.project_title_by_researcher is None or message.project_entry is None:
        return None
    asked = _asked(message)
    if not asked:
        return None
    listed = "; ".join(
        f"{q.id} ({q.prompt} "
        + ", ".join(f"{o.value}: {o.label}" for o in q.options if o.value != NOT_SURE)
        + ")"
        for q in asked
    )
    return ToolSpec(
        name=SUGGEST_TOOL,
        description=(
            "Suggest an answer to one of the project's setup questions that the researcher has "
            "plainly given in this conversation, for them to confirm on their journey: when they "
            "have not answered it, or when what they said contradicts their answer, such as data "
            "about people after they answered that the data are not sensitive. Never suggest "
            "from a guess, from what is typical, or from an agent's result alone; the harness "
            "notes what agents found. The questions: "
            + listed
            + ". It runs nothing and your turn goes on; tell the researcher they can confirm or "
            "change the answer on their journey, which reopens the steps the earlier answer "
            "skipped."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "answers": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": len(asked),
                    "items": {
                        "type": "object",
                        "properties": {
                            "question_id": {"type": "string", "enum": [q.id for q in asked]},
                            "value": {
                                "type": "string",
                                "enum": sorted(
                                    {o.value for q in asked for o in q.options} - {NOT_SURE}
                                ),
                            },
                            "quote": {
                                "type": "string",
                                "maxLength": MAX_QUOTE,
                                "description": "The researcher's words the answer rests on.",
                            },
                        },
                        "required": ["question_id", "value", "quote"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["answers"],
            "additionalProperties": False,
        },
    )


def suggestions_of(call: ToolCall, message: Message) -> tuple[list[IntakeSuggestion], ToolResult]:
    """The suggestions a `suggest_setup_answers` call makes, and the tool result to send back:
    none, and an error, when one is not an option of a question asked from the entry point."""
    asked = {q.id: q for q in _asked(message)}
    found: list[IntakeSuggestion] = []
    given = call.input.get("answers")
    for answer in given if isinstance(given, list) else [None]:
        if not isinstance(answer, dict):
            return [], _refused(call, "give each answer as an object")
        q, value, quote = (
            asked.get(str(answer.get("question_id"))),
            answer.get("value"),
            answer.get("quote"),
        )
        if q is None or value == NOT_SURE or value not in {o.value for o in q.options}:
            return [], _refused(call, "give a question listed and one of its options")
        said = quote.strip()[:MAX_QUOTE] if isinstance(quote, str) and quote.strip() else None
        found.append(
            IntakeSuggestion(
                intake_question_id=q.id, suggested_values=[str(value)], suggested_because=said
            )
        )
    return found, ToolResult(
        call.id,
        "Suggested. Carry on with your reply; tell the researcher they can confirm it on their "
        "journey, and until they do, do not describe their data by the earlier answer.",
        is_error=False,
    )


def _refused(call: ToolCall, why: str) -> ToolResult:
    return ToolResult(call.id, f"Not suggested: {why}.", is_error=True)


def suggested(
    calls: Sequence[ToolCall],
    message: Message,
    before: list[IntakeSuggestion],
    answered: dict[str, ToolResult],
) -> list[IntakeSuggestion]:
    """The suggestions of a turn's `suggest_setup_answers` calls added to `before`, the latest for
    each question counting; the result for each call is added to `answered`."""
    by_question = {s.intake_question_id: s for s in before}
    for made in (c for c in calls if c.name == SUGGEST_TOOL):
        found, answered[made.id] = suggestions_of(made, message)
        by_question |= {s.intake_question_id: s for s in found}
    return list(by_question.values())
