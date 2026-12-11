"""The contract layer: generated artefacts are current, models validate against the schema, and
the conditional rules hold."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from dd_sdk.contract import validate
from dd_sdk.contract.classes import ClassSchema
from dd_sdk.contract.models import (
    QUESTION_SUGGESTIONS_MAX,
    SHORT_TEXT_MAX,
    ApprovedMetadataRecord,
    Assurance,
    ChoiceOption,
    ConversationTurn,
    CurrentVersion,
    Delegation,
    Derivation,
    Document,
    DocumentKind,
    DocumentQuestion,
    DocumentVersionRef,
    DraftAnswer,
    DraftRequest,
    Envelope,
    EvidenceItem,
    FileInventory,
    GroundingMode,
    GroundingRef,
    IdentificationMethod,
    InventoryFile,
    InventoryPart,
    InvocationRequest,
    Message,
    Obligation,
    OpenInput,
    OpenPayload,
    Outcome,
    OutcomeStatus,
    Principal,
    PrincipalKind,
    ProblemDetails,
    Question,
    QuestionAnswer,
    QuestionKind,
    ReasonCode,
    Reply,
    ReplyAnswers,
    RepositoryRequirements,
    RequirementField,
    RequirementSet,
    RequirementSetUse,
    TableField,
    Telemetry,
    ToolRetrieval,
    TurnRole,
    VersionState,
    input_source_id,
    inventory_part_problems,
    invocation_source_id,
    new_invocation_id,
    to_document,
    tool_source_id,
)
from dd_sdk.contract.requirements import expand_term
from dd_sdk.contract.version import CONTRACT_VERSION
from dd_sdk.evidence import (
    CANONICALISATIONS,
    DOCUMENT_CANONICALISATION,
    ENVELOPE_CANONICALISATION,
    INPUT_CANONICALISATION,
    content_hash,
    envelope_hash,
    project,
    verify,
)
from dd_sdk.schema import gen

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "dd_sdk" / "schema"


def test_generated_schemas_are_current() -> None:
    """generated/ matches a fresh generation, and holds no file that is no longer generated."""
    assert gen.stale() == [], "run `uv run dd-gen-schema`"


def test_generated_shapes_are_compared_as_graphs_when_their_text_differs() -> None:
    """Text that differs only in the order of blank nodes is current; a changed triple is not."""
    path = Path("Example.shacl.ttl")
    one = "@prefix ex: <https://example.org/> .\nex:a ex:p [ ex:q 1 ], [ ex:q 2 ] .\n"
    reordered = "@prefix ex: <https://example.org/> .\nex:a ex:p [ ex:q 2 ], [ ex:q 1 ] .\n"
    changed = "@prefix ex: <https://example.org/> .\nex:a ex:p [ ex:q 2 ], [ ex:q 3 ] .\n"
    assert gen._same(path, one, one)
    assert gen._same(path, one, reordered)
    assert not gen._same(path, one, changed)
    assert not gen._same(Path("Example.schema.json"), "{}\n", "{ }\n")


def test_a_class_schema_is_closed_self_contained_and_says_it_is_generated() -> None:
    schema = json.loads((SCHEMA / "generated" / "Reply.schema.json").read_text(encoding="utf-8"))
    assert schema["$comment"].endswith("Do not edit.")
    assert schema["$schema"] == gen.DRAFT_7 and "metamodel_version" not in schema
    assert schema["title"] == "Reply" and schema["additionalProperties"] is False
    # only what Reply reaches
    assert set(schema["$defs"]) == {
        "ChoiceOption",
        "Derivation",
        "FactKind",
        "FileDecision",
        "GroundingRef",
        "IntakeSuggestion",
        "LocationPrecision",
        "ProjectFact",
        "Question",
        "QuestionKind",
        "SensitivityDecision",
        "StandardKind",
    }
    assert schema["properties"]["schema_class"]["enum"] == ["Reply"]
    assert {"schema_class", "grounded_on"} <= set(schema["required"])


def test_generated_properties_keep_the_linkml_slot_order() -> None:
    """The viewer shows fields in schema order, so the generator's alphabetical order is undone:
    a class's own slots in source order, then its mixins'."""
    source = yaml.safe_load((SCHEMA / "data_director.yaml").read_text(encoding="utf-8"))
    classes = source["classes"]

    def slot_order(name: str) -> list[str]:
        mixins = classes[name].get("mixins") or []
        return [*classes[name]["slots"], *(s for m in mixins for s in classes[m]["slots"])]

    schema = json.loads((SCHEMA / "generated" / "envelope.schema.json").read_text(encoding="utf-8"))
    assert list(schema["properties"]) == slot_order("Envelope")
    reply = json.loads((SCHEMA / "generated" / "Reply.schema.json").read_text(encoding="utf-8"))
    assert list(reply["properties"]) == slot_order("Reply")
    assert classes["Reply"]["mixins"] and list(reply["properties"])[-1] == "proposed_facts"


def test_the_core_input_and_payload_are_open_but_name_their_class() -> None:
    envelope = json.loads((SCHEMA / "generated" / "envelope.schema.json").read_text("utf-8"))
    payload = envelope["$defs"]["Payload"]
    assert (
        payload["additionalProperties"] is True
        and "enum" not in payload["properties"]["schema_class"]
    )
    assert set(payload["required"]) == {"schema_class", "grounded_on"}
    request = json.loads(
        (SCHEMA / "generated" / "invocation_request.schema.json").read_text("utf-8")
    )
    assert request["$defs"]["Input"]["required"] == ["schema_class"]
    assert request["$defs"]["Input"]["additionalProperties"] is True


def test_generated_schema_pins_human_review() -> None:
    schema = json.loads((SCHEMA / "generated" / "envelope.schema.json").read_text())
    assert schema["properties"]["requires_human_review"]["const"] is True


def _telemetry() -> Telemetry:
    return Telemetry(trace_id="0" * 32)


INV = new_invocation_id()
# The ORCID documentation's example researcher.
PRINCIPAL = Principal(principal_id="https://orcid.org/0000-0002-1825-0097", name="Josiah Carberry")
INPUT_HASH = "1" * 64


def _envelope(**overrides: object) -> Envelope:
    base: dict[str, object] = {
        "invocation_id": INV,
        "agent_id": "stub.abstain",
        "agent_version": "0.1.0",
        "completed_at": datetime.now(UTC),
        "grounding_mode": GroundingMode.NONE,
        "policy_bundle_ref": "profile:default@v2",
        "policy_digest": "0" * 64,
        "acting_for": PRINCIPAL,
        "contract_version": CONTRACT_VERSION,
        "outcome": Outcome(
            status=OutcomeStatus.ABSTAINED,
            reason_code=ReasonCode.CAPABILITY_NOT_IMPLEMENTED,
            statement="Stub agent; abstains unconditionally.",
        ),
        "telemetry": _telemetry(),
    }
    base.update(overrides)
    return Envelope(**base)


# Deliberately unmarked. requires_human_review=true flags every output for review, but C15 also
# asks for quality checks on outputs, which the workbench does not perform; C13.1 is substantiated
# by the harness tests (stored, traced, attributable), not by a document validating.
def test_abstained_envelope_validates() -> None:
    validate.validate_envelope(_envelope().to_document())


def test_uuid7_identifier_is_generated_and_matches_pattern() -> None:
    doc = _envelope().to_document()
    assert doc["invocation_id"][14] == "7"
    validate.validate_envelope(doc)


def test_energy_slots_present_and_not_measured() -> None:
    doc = _envelope().to_document()
    assert doc["telemetry"]["energy_estimate_j"] is None
    assert doc["telemetry"]["energy_method"] == "not_measured"


def _input_ref() -> GroundingRef:
    return GroundingRef(source_id=input_source_id(INV), content_hash=INPUT_HASH)


def _input_evidence() -> EvidenceItem:
    return EvidenceItem(
        source_id=input_source_id(INV),
        canonicalisation=INPUT_CANONICALISATION,
        content_hash=INPUT_HASH,
    )


# The digest a conductor records beside a payload (docs/specs/contract.md).
PAYLOAD_SCHEMA = "c" * 64


def _succeeded(**overrides: object) -> Envelope:
    if "payload" in overrides:
        overrides.setdefault("payload_schema", PAYLOAD_SCHEMA)
    return _envelope(
        outcome=Outcome(status=OutcomeStatus.SUCCEEDED, statement="Done."), **overrides
    )


def test_a_payload_and_its_schema_digest_come_together() -> None:
    doc = _succeeded(
        grounding_mode=GroundingMode.INPUT_ONLY,
        payload=_reply(_input_ref()),
        evidence=[_input_evidence()],
    ).to_document()
    validate.validate_envelope(doc)
    assert doc["contract_version"] == CONTRACT_VERSION and doc["payload_schema"] == PAYLOAD_SCHEMA
    del doc["payload_schema"]
    with pytest.raises(validate.ContractViolation, match="payload requires payload_schema"):
        validate.validate_envelope(doc)
    abstained = _envelope(payload_schema=PAYLOAD_SCHEMA).to_document()
    with pytest.raises(validate.ContractViolation, match="payload_schema a payload"):
        validate.validate_envelope(abstained)


def _reply(*grounded_on: GroundingRef) -> Reply:
    return Reply(
        reply_text="r", reply_derivation=Derivation.TEMPLATE, grounded_on=list(grounded_on)
    )


@pytest.mark.requirement("DD-GROUNDED-PAYLOAD")
def test_a_payload_of_any_class_validates_with_grounded_on() -> None:
    """The core admits any payload that names its class and mixes in Grounded; the class
    schema the agent's card carries checks the rest (docs/specs/contract.md)."""
    ref = GroundingRef(source_id="FAIRsharing.b44s4", content_hash="a" * 64)
    ev = EvidenceItem(
        source_id="FAIRsharing.b44s4", canonicalisation="json-sorted-utf8-v1", content_hash="a" * 64
    )
    unseen = OpenPayload(
        schema_class="Horoscope",
        sign="Leo",
        items=[{"grounded_on": [to_document(ref)]}],
        grounded_on=[ref],
    )
    doc = _succeeded(
        grounding_mode=GroundingMode.RETRIEVAL, payload=unseen, evidence=[ev]
    ).to_document()
    validate.validate_envelope(doc)
    assert doc["payload"]["sign"] == "Leo"
    assert Envelope.model_validate(doc).payload == unseen
    doc = _succeeded(
        grounding_mode=GroundingMode.INPUT_ONLY,
        payload=_reply(_input_ref()),
        evidence=[_input_evidence()],
    ).to_document()
    validate.validate_envelope(doc)
    assert doc["payload"]["schema_class"] == "Reply"
    assert Envelope.model_validate(doc).payload_as(Reply).reply_text == "r"


@pytest.mark.requirement("DD-GROUNDED-PAYLOAD")
def test_payload_without_grounded_on_or_schema_class_is_rejected() -> None:
    doc = _succeeded(
        grounding_mode=GroundingMode.INPUT_ONLY,
        payload=_reply(_input_ref()),
        evidence=[_input_evidence()],
    ).to_document()
    del doc["payload"]["grounded_on"]
    with pytest.raises(validate.ContractViolation, match="grounded_on"):
        validate.validate_envelope(doc)
    doc = _succeeded(
        grounding_mode=GroundingMode.INPUT_ONLY,
        payload=_reply(_input_ref()),
        evidence=[_input_evidence()],
    ).to_document()
    del doc["payload"]["schema_class"]
    with pytest.raises(validate.ContractViolation, match="schema_class"):
        validate.validate_envelope(doc)


@pytest.mark.requirement("DD-GROUNDING-MODE")
def test_envelope_requires_a_grounding_mode() -> None:
    doc = _envelope().to_document()
    del doc["grounding_mode"]
    with pytest.raises(validate.ContractViolation, match="grounding_mode"):
        validate.validate_envelope(doc)


@pytest.mark.requirement("DD-GROUNDING-MODE")
def test_input_grounded_success_must_cite_only_the_input() -> None:
    payload = _reply(_input_ref())
    with pytest.raises(validate.ContractViolation, match="citing the input"):
        validate.validate_envelope(
            _succeeded(grounding_mode=GroundingMode.INPUT_ONLY, payload=payload).to_document()
        )
    foreign = EvidenceItem(
        source_id="S", canonicalisation=DOCUMENT_CANONICALISATION, content_hash="b" * 64
    )
    with pytest.raises(validate.ContractViolation, match="no evidence other than the input"):
        validate.validate_envelope(
            _succeeded(
                grounding_mode=GroundingMode.NONE,
                payload=payload,
                evidence=[_input_evidence(), foreign],
            ).to_document()
        )


@pytest.mark.requirement("DD-GROUNDING-MODE")
def test_retrieval_success_requires_non_empty_grounded_on() -> None:
    with pytest.raises(validate.ContractViolation, match="non-empty grounded_on"):
        validate.validate_envelope(
            _succeeded(grounding_mode=GroundingMode.RETRIEVAL, payload=_reply()).to_document()
        )


@pytest.mark.requirement("DD-EVIDENCE")
def test_unknown_canonicalisation_is_rejected() -> None:
    env = _envelope(
        evidence=[
            EvidenceItem(source_id="S", canonicalisation="md5-of-vibes", content_hash="a" * 64)
        ]
    )
    with pytest.raises(validate.ContractViolation, match="unknown canonicalisation"):
        validate.validate_envelope(env.to_document())


def test_succeeded_without_payload_is_rejected() -> None:
    env = _envelope(outcome=Outcome(status=OutcomeStatus.SUCCEEDED, statement="x"))
    with pytest.raises(validate.ContractViolation, match="requires payload"):
        validate.validate_envelope(env.to_document())


def test_abstained_without_reason_code_is_rejected() -> None:
    env = _envelope(outcome=Outcome(status=OutcomeStatus.ABSTAINED, statement="x"))
    with pytest.raises(validate.ContractViolation, match="reason_code"):
        validate.validate_envelope(env.to_document())


def test_failed_requires_problem_details() -> None:
    env = _envelope(outcome=Outcome(status=OutcomeStatus.FAILED, statement="x"))
    with pytest.raises(validate.ContractViolation, match="RFC 9457"):
        validate.validate_envelope(env.to_document())
    ok = _envelope(
        outcome=Outcome(status=OutcomeStatus.FAILED, statement="x"),
        problem=ProblemDetails(
            type="https://w3id.org/data-director/problems/agent-error", title="boom"
        ),
    )
    validate.validate_envelope(ok.to_document())


def test_referred_requires_referred_to() -> None:
    env = _envelope(
        outcome=Outcome(
            status=OutcomeStatus.REFERRED,
            reason_code=ReasonCode.POLICY_REQUIRES_APPROVAL,
            statement="x",
        )
    )
    with pytest.raises(validate.ContractViolation, match="referred_to"):
        validate.validate_envelope(env.to_document())


def test_human_review_cannot_be_false() -> None:
    doc = _envelope().to_document()
    doc["requires_human_review"] = False
    with pytest.raises(validate.ContractViolation, match="requires_human_review"):
        validate.validate_envelope(doc)


@pytest.mark.requirement("DD-ACTS-FOR")
def test_an_envelope_names_the_human_it_acted_for() -> None:
    doc = _envelope().to_document()
    assert doc["acting_for"] == {
        "principal_id": "https://orcid.org/0000-0002-1825-0097",
        "name": "Josiah Carberry",
        "principal_kind": "person",
        "assurance": "asserted",
    }
    validate.validate_envelope(doc)
    del doc["acting_for"]
    with pytest.raises(validate.ContractViolation, match="acting_for"):
        validate.validate_envelope(doc)


@pytest.mark.requirement("DD-ACTS-FOR")
@pytest.mark.parametrize(
    ("principal_id", "name"),
    [("0000-0002-1825-0097", "Josiah Carberry"), ("https://orcid.org/x y", "J"), ("urn:x", "")],
)
def test_a_principal_needs_an_absolute_iri_and_a_name(principal_id: str, name: str) -> None:
    with pytest.raises(ValueError):
        Principal(principal_id=principal_id, name=name)
    doc = _envelope().to_document()
    doc["acting_for"] = {**doc["acting_for"], "principal_id": principal_id, "name": name}
    with pytest.raises(validate.ContractViolation):
        validate.validate_envelope(doc)


@pytest.mark.requirement("DD-ACTS-FOR")
def test_an_authenticated_principal_names_the_issuer_that_vouched() -> None:
    person = Principal(
        principal_id="https://orcid.org/0000-0002-1825-0097",
        name="Josiah Carberry",
        assurance=Assurance.AUTHENTICATED,
        vouched_by="https://orcid.org",
    )
    doc = _envelope(acting_for=person).to_document()
    assert doc["acting_for"]["vouched_by"] == "https://orcid.org"
    validate.validate_envelope(doc)


@pytest.mark.requirement("DD-ACTS-FOR")
@pytest.mark.parametrize(
    ("assurance", "vouched_by"),
    [(Assurance.AUTHENTICATED, None), (Assurance.ASSERTED, "https://orcid.org")],
)
def test_vouched_by_is_present_exactly_when_authenticated(
    assurance: Assurance, vouched_by: str | None
) -> None:
    with pytest.raises(ValueError, match="vouched_by"):
        Principal(
            principal_id=PRINCIPAL.principal_id,
            name=PRINCIPAL.name,
            assurance=assurance,
            vouched_by=vouched_by,
        )
    # The JSON Schema holds the same rule for a document produced outside Python.
    doc = _envelope().to_document()
    acting_for = {**doc["acting_for"], "assurance": assurance.value}
    if vouched_by is not None:
        acting_for["vouched_by"] = vouched_by
    doc["acting_for"] = acting_for
    with pytest.raises(validate.ContractViolation, match="vouched_by"):
        validate.validate_envelope(doc)


def test_an_accountable_role_is_a_principal() -> None:
    role = Principal(
        principal_id="urn:example:role:data-steward",
        name="Data steward, Research Data Service",
        principal_kind=PrincipalKind.ACCOUNTABLE_ROLE,
    )
    validate.validate_envelope(_envelope(acting_for=role).to_document())


@pytest.mark.requirement("DD-ACTS-FOR")
def test_a_request_cannot_say_whom_it_acts_for() -> None:
    doc = to_document(InvocationRequest(agent_id="stub.abstain", input=Message(message_text="hi")))
    doc["acting_for"] = to_document(PRINCIPAL)
    # The model refuses it, and every transport parses the request with the model before the
    # conductor sees it. The generated JSON Schema, whose root is closed, refuses it too.
    with pytest.raises(ValueError, match="acting_for"):
        InvocationRequest.model_validate(doc)
    with pytest.raises(validate.ContractViolation, match="acting_for"):
        validate.validate_request(doc)


def test_request_validates_and_rejects_bad_id() -> None:
    req = InvocationRequest(agent_id="stub.abstain", input=Message(message_text="hi"))
    validate.validate_request(to_document(req))
    doc = to_document(req)
    doc["invocation_id"] = "not-a-uuid"
    with pytest.raises(validate.ContractViolation):
        validate.validate_request(doc)


@pytest.mark.requirement("DD-INPUT-ACCEPTS")
def test_an_input_of_any_class_validates_and_names_its_class() -> None:
    for inp in (Message(message_text="hello"), OpenInput(schema_class="Horoscope", sign="Leo")):
        req = InvocationRequest(agent_id="stub.abstain", input=inp)
        doc = to_document(req)
        validate.validate_request(doc)
        assert doc["input"]["schema_class"] == inp.schema_class
        assert InvocationRequest.model_validate(doc).input == OpenInput.model_validate(doc["input"])


@pytest.mark.requirement("DD-INPUT-ACCEPTS")
def test_input_without_schema_class_is_rejected() -> None:
    """`{}` names no class, so no class schema could check it."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        InvocationRequest.model_validate({"agent_id": "a", "input": {}})
    req = to_document(InvocationRequest(agent_id="a", input=Message(message_text="x")))
    del req["input"]["schema_class"]
    with pytest.raises(validate.ContractViolation):
        validate.validate_request(req)


def test_linkml_source_is_valid_yaml_for_the_generator() -> None:
    """gen-json-schema exits 0 on the source. Cheap guard against a broken edit."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "linkml.generators.jsonschemagen",
            "--top-class",
            "Envelope",
            str(SCHEMA / "data_director.yaml"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


# --- Conversation and delegation (docs/specs/orchestration.md) ------------------------------------


def _delegation(child: str, content_hash: str = "c" * 64) -> Delegation:
    return Delegation(
        delegated_invocation_id=child,
        delegated_agent_id="example.hello",
        delegated_agent_version="0.1.0",
        delegated_status=OutcomeStatus.SUCCEEDED,
        content_hash=content_hash,
    )


def _envelope_evidence(child: str, content_hash: str = "c" * 64) -> EvidenceItem:
    return EvidenceItem(
        source_id=invocation_source_id(child),
        canonicalisation=ENVELOPE_CANONICALISATION,
        content_hash=content_hash,
    )


@pytest.mark.requirement("DD-CONVERSATION")
def test_message_and_reply_validate_and_are_discriminated() -> None:
    conv = new_invocation_id()
    message = Message(
        message_text="hello Joe",
        history=[
            ConversationTurn(role=TurnRole.USER, turn_text="hi"),
            ConversationTurn(
                role=TurnRole.AGENT,
                turn_text="Hello!",
                turn_agent_id="orchestrator.stub",
                turn_agent_version="0.1.0",
                turn_invocation_id=new_invocation_id(),
            ),
        ],
    )
    req = InvocationRequest(
        agent_id="orchestrator.stub",
        conversation_id=conv,
        input=message,
    )
    doc = to_document(req)
    validate.validate_request(doc)
    assert doc["conversation_id"] == conv
    assert Message.model_validate(doc["input"]) == message  # the core class round-trips

    child = new_invocation_id()
    reply = Reply(
        reply_text="Routed.",
        reply_derivation=Derivation.TEMPLATE,
        grounded_on=[
            _input_ref(),
            GroundingRef(source_id=f"invocation:{child}", content_hash="c" * 64),
        ],
    )
    env = _succeeded(
        grounding_mode=GroundingMode.DELEGATION,
        payload=reply,
        evidence=[_input_evidence(), _envelope_evidence(child)],
        conversation_id=conv,
        delegations=[_delegation(child)],
    ).to_document()
    validate.validate_envelope(env)
    assert env["payload"]["schema_class"] == "Reply"
    assert env["delegations"][0]["delegated_invocation_id"] == child


def _question(**kw: object) -> Question:
    options = [
        ChoiceOption(option_value="zenodo", option_label="Zenodo"),
        ChoiceOption(option_value="figshare", option_label="Figshare", option_help="Hosted"),
    ]
    return Question.model_validate(
        {
            "question_key": "repository",
            "question_prompt": "Which repository?",
            "question_kind": "choice",
            "question_options": options,
            **kw,
        }
    )


@pytest.mark.requirement("DD-CONVERSATION")
def test_a_reply_may_ask_a_series_of_questions_and_a_message_may_answer_them() -> None:
    questions = [
        _question(question_multiple=True, question_other=True),
        Question(
            question_key="title",
            question_prompt="What is the dataset called?",
            question_kind=QuestionKind.SHORT_TEXT,
        ),
        Question(
            question_key="method",
            question_prompt="How were the data collected?",
            question_kind=QuestionKind.LONG_TEXT,
            question_help="A few sentences are enough.",
        ),
    ]
    reply = Reply(
        reply_text="I need to know a few things.",
        reply_derivation=Derivation.MODEL,
        reply_questions=questions,
        grounded_on=[_input_ref()],
    )
    env = _succeeded(payload=reply, evidence=[_input_evidence()]).to_document()
    validate.validate_envelope(env)
    assert Reply.model_validate(env["payload"]).reply_questions == questions

    answers = ReplyAnswers(
        answer_to=new_invocation_id(),
        given_answers=[
            QuestionAnswer(answered_key="repository", answer_values=["zenodo"]),
            QuestionAnswer(answered_key="method", answer_words="By survey."),
        ],
    )
    doc = to_document(
        InvocationRequest(
            agent_id="orchestrator.stub",
            input=Message(message_text="Zenodo", reply_answers=answers),
        )
    )
    validate.validate_request(doc)
    assert Message.model_validate(doc["input"]).reply_answers == answers


@pytest.mark.requirement("DD-CONVERSATION")
def test_a_choice_question_has_two_to_twelve_options_with_unique_values() -> None:
    with pytest.raises(ValueError, match="value of its own"):
        _question(
            question_options=[
                ChoiceOption(option_value="a", option_label="A"),
                ChoiceOption(option_value="a", option_label="Also A"),
            ],
        )
    with pytest.raises(ValueError, match="at least 2"):
        _question(question_options=[ChoiceOption(option_value="a", option_label="A")])
    with pytest.raises(ValueError, match="has options"):
        _question(question_options=None)


@pytest.mark.requirement("DD-CONVERSATION")
@pytest.mark.parametrize(
    "extra",
    [
        {"question_options": [{"option_value": "a", "option_label": "A"}] * 2},
        {"question_multiple": True},
        {"question_other": True},
    ],
)
def test_only_a_choice_question_has_options(extra: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="only a choice question"):
        Question.model_validate(
            {"question_key": "q", "question_prompt": "Why?", "question_kind": "short_text", **extra}
        )


def _suggesting(kind: str, suggestions: list[str], **extra: object) -> Question:
    return Question.model_validate(
        {
            "question_key": "discipline",
            "question_prompt": "What is your field of study?",
            "question_kind": kind,
            "question_suggestions": suggestions,
            **extra,
        }
    )


@pytest.mark.requirement("DD-CONVERSATION")
def test_a_short_text_question_may_suggest_answers_and_its_reply_validates() -> None:
    question = _suggesting("short_text", ["Mathematics", "Earth sciences"])
    reply = Reply(
        reply_text="Which field?",
        reply_derivation=Derivation.MODEL,
        reply_questions=[question],
        grounded_on=[_input_ref()],
    )
    env = _succeeded(payload=reply, evidence=[_input_evidence()]).to_document()
    validate.validate_envelope(env)
    assert Reply.model_validate(env["payload"]).reply_questions == [question]


@pytest.mark.requirement("DD-CONVERSATION")
@pytest.mark.parametrize(
    ("kind", "suggestions", "extra"),
    [
        ("long_text", ["Mathematics"], {}),
        (
            "choice",
            ["Mathematics"],
            {"question_options": [{"option_value": "a", "option_label": "A"}] * 2},
        ),
        ("short_text", [], {}),
        ("short_text", ["  "], {}),
        ("short_text", ["x" * (SHORT_TEXT_MAX + 1)], {}),
        ("short_text", [f"Field {n}" for n in range(QUESTION_SUGGESTIONS_MAX + 1)], {}),
    ],
    ids=["long-text", "choice", "empty", "blank", "too-long", "too-many"],
)
def test_only_a_short_text_question_suggests_answers_each_a_line_and_not_too_many(
    kind: str, suggestions: list[str], extra: dict[str, object]
) -> None:
    with pytest.raises(ValueError):
        _suggesting(kind, suggestions, **extra)


@pytest.mark.requirement("DD-CONVERSATION")
def test_a_reply_asks_one_to_eight_questions_with_unique_keys() -> None:
    def reply(questions: list[Question]) -> Reply:
        return Reply(
            reply_text="x",
            reply_derivation=Derivation.MODEL,
            reply_questions=questions,
            grounded_on=[_input_ref()],
        )

    with pytest.raises(ValueError, match="key of its own"):
        reply([_question(), _question()])
    with pytest.raises(ValueError, match="at least 1"):
        reply([])
    with pytest.raises(ValueError, match="at most 8"):
        reply([_question(question_key=f"q{i}") for i in range(9)])
    with pytest.raises(ValueError, match="answered at most once"):
        ReplyAnswers(
            answer_to=new_invocation_id(),
            given_answers=[QuestionAnswer(answered_key="a", answer_words="x")] * 2,
        )


@pytest.mark.requirement("DD-CONVERSATION")
def test_bad_conversation_id_is_rejected() -> None:
    doc = to_document(InvocationRequest(agent_id="a", input=Message(message_text="x")))
    doc["conversation_id"] = "not-a-uuid"
    with pytest.raises(validate.ContractViolation, match="conversation_id"):
        validate.validate_request(doc)


def test_envelope_without_delegations_omits_the_key() -> None:
    assert "delegations" not in _envelope().to_document()


@pytest.mark.requirement("DD-DELEGATION")
def test_delegation_evidence_must_be_the_input_or_a_recorded_delegation() -> None:
    child = new_invocation_id()
    reply = Reply(reply_text="r", reply_derivation=Derivation.TEMPLATE, grounded_on=[_input_ref()])
    with pytest.raises(validate.ContractViolation, match="citing the input"):
        validate.validate_envelope(
            _succeeded(
                grounding_mode=GroundingMode.DELEGATION,
                payload=reply,
                evidence=[_envelope_evidence(child)],
                delegations=[_delegation(child)],
            ).to_document()
        )
    with pytest.raises(validate.ContractViolation, match="neither the input nor a recorded"):
        validate.validate_envelope(
            _succeeded(
                grounding_mode=GroundingMode.DELEGATION,
                payload=reply,
                evidence=[_input_evidence(), _envelope_evidence(child, "d" * 64)],
                delegations=[_delegation(child)],
            ).to_document()
        )


def _tool_retrieval(content_hash: str = "e" * 64) -> ToolRetrieval:
    return ToolRetrieval(
        tool_server="spdx",
        tool_name="get_licence",
        source_id=tool_source_id("spdx", "CC-BY-4.0"),
        canonicalisation=DOCUMENT_CANONICALISATION,
        content_hash=content_hash,
        retrieved_at=datetime.now(UTC),
    )


def _tool_evidence(content_hash: str = "e" * 64) -> EvidenceItem:
    return EvidenceItem(
        source_id=tool_source_id("spdx", "CC-BY-4.0"),
        canonicalisation=DOCUMENT_CANONICALISATION,
        content_hash=content_hash,
    )


def _tool_ref(content_hash: str = "e" * 64) -> GroundingRef:
    return GroundingRef(source_id=tool_source_id("spdx", "CC-BY-4.0"), content_hash=content_hash)


def test_envelope_without_tool_retrievals_omits_the_key() -> None:
    assert "tool_retrievals" not in _envelope().to_document()


@pytest.mark.requirement("DD-TOOL-GATEWAY")
def test_tool_evidence_must_be_a_record_the_gateway_returned() -> None:
    def citing(evidence_hash: str, recorded: list[ToolRetrieval]) -> dict[str, object]:
        return _succeeded(
            grounding_mode=GroundingMode.RETRIEVAL,
            payload=_reply(_tool_ref(evidence_hash)),
            evidence=[_tool_evidence(evidence_hash)],
            tool_retrievals=recorded,
        ).to_document()

    validate.validate_envelope(citing("e" * 64, [_tool_retrieval()]))
    with pytest.raises(validate.ContractViolation, match="tool source"):
        validate.validate_envelope(citing("f" * 64, [_tool_retrieval()]))
    with pytest.raises(validate.ContractViolation, match="tool source"):
        validate.validate_envelope(citing("e" * 64, []))


def test_a_tool_retrieval_names_a_tool_source() -> None:
    with pytest.raises(ValueError, match="source_id"):
        ToolRetrieval.model_validate({**to_document(_tool_retrieval()), "source_id": "CC-BY-4.0"})


@pytest.mark.requirement("DD-EVIDENCE")
@pytest.mark.parametrize("name", sorted(CANONICALISATIONS))
def test_evidence_content_reproduces_its_hash(name: str) -> None:
    """docs/specs/grounding.md: the projection is what is hashed, and survives the envelope round
    trip."""
    record = {"fairsharing_id": "FAIRsharing.b44s4", "name": "ISO 8601", "subjects": ["b", "a"]}
    digest = content_hash(record, name)
    content = project(record, name)
    assert project(content, name) == content
    env = _envelope(
        evidence=[
            EvidenceItem(
                source_id="FAIRsharing.b44s4",
                canonicalisation=name,
                content_hash=digest,
                content=content,
            )
        ]
    )
    doc = env.to_document()
    validate.validate_envelope(doc)
    stored = json.loads(json.dumps(doc))["evidence"][0]
    assert verify(stored["content"], name, stored["content_hash"])
    assert not verify({**stored["content"], "name": "ISO 8602"}, name, stored["content_hash"])


@pytest.mark.requirement("DD-EVIDENCE")
def test_envelope_hash_is_reproducible_from_the_stored_document() -> None:
    doc = _envelope().to_document()
    stored = json.loads(json.dumps(doc, indent=2))  # the store's formatting does not matter
    assert envelope_hash(stored) == envelope_hash(doc)
    assert ENVELOPE_CANONICALISATION in CANONICALISATIONS


def test_a_document_is_a_core_payload_that_may_name_the_version_it_revises() -> None:
    """A project document is text with a media type (docs/specs/projects.md). Its class schema is
    generated with the core's, and a regeneration names the version it replaces."""
    schema = json.loads((SCHEMA / "generated" / "Document.schema.json").read_text("utf-8"))
    assert schema["properties"]["schema_class"]["enum"] == ["Document"]
    assert set(schema["$defs"]["DocumentKind"]["enum"]) == {k.value for k in DocumentKind}
    assert {"document_kind", "media_type", "document_text", "grounded_on"} <= set(
        schema["required"]
    )
    assert "revises" not in schema["required"]

    revised = Document(
        document_kind=DocumentKind.README,
        media_type="text/markdown",
        document_text="# Soil chemistry survey\n",
        document_derivation=Derivation.MODEL,
        revises=DocumentVersionRef(document_id=new_invocation_id(), version=1),
        grounded_on=[_input_ref()],
    )
    assert Document.model_validate(revised.model_dump(mode="json")) == revised
    with pytest.raises(ValueError):
        DocumentVersionRef(document_id=new_invocation_id(), version=0)


@pytest.mark.requirement("R5")
def test_a_document_asks_about_its_gaps_and_a_draft_request_carries_answers() -> None:
    """A version's questions each target one README section, one data dictionary cell or one
    metadata record value, under an identifier of their own; the answers come back in the next
    DraftRequest (docs/specs/drafting.md)."""
    section = DocumentQuestion(
        question_id="q-" + "0" * 16, question_prompt="Methods?", gap_section="Methods"
    )
    cell = DocumentQuestion(
        question_id="q-" + "1" * 16,
        question_prompt="Unit?",
        gap_file="soil.csv",
        gap_field="ph",
        gap_column="unit",
    )
    asking = Document(
        document_kind=DocumentKind.README,
        media_type="text/markdown",
        document_text="_To be written_\n<!-- dd:gap q-0000000000000000 -->\n",
        document_derivation=Derivation.TEMPLATE,
        document_questions=[section, cell],
        grounded_on=[_input_ref()],
    )
    env = _succeeded(payload=asking, evidence=[_input_evidence()]).to_document()
    validate.validate_envelope(env)
    assert Document.model_validate(env["payload"]).document_questions == [section, cell]

    with pytest.raises(ValueError, match="identifier of its own"):
        Document.model_validate(
            {**asking.model_dump(mode="json"), "document_questions": [section.model_dump()] * 2}
        )
    with pytest.raises(ValueError, match="one of"):
        DocumentQuestion(
            question_id="q-" + "2" * 16,
            question_prompt="?",
            gap_section="A",
            gap_file="a.csv",
            gap_field="x",
            gap_column="unit",
        )
    value = DocumentQuestion(
        question_id="q-" + "4" * 16, question_prompt="Title?", gap_property="titles[0].title"
    )
    assert DocumentQuestion.model_validate(value.model_dump(mode="json")) == value
    with pytest.raises(ValueError, match="one of"):
        DocumentQuestion(
            question_id="q-" + "4" * 16,
            question_prompt="?",
            gap_section="A",
            gap_property="titles[0].title",
        )
    with pytest.raises(ValueError, match="one of"):
        DocumentQuestion(question_id="q-" + "4" * 16, question_prompt="?")
    with pytest.raises(ValueError, match="file, field and column"):
        DocumentQuestion(question_id="q-" + "2" * 16, question_prompt="?", gap_file="a.csv")
    part = DocumentQuestion(
        question_id="q-" + "3" * 16, question_prompt="?", gap_section="A", gap_part="Funding"
    )
    assert part.gap_part == "Funding"
    with pytest.raises(ValueError, match="within a README section"):
        DocumentQuestion(
            question_id="q-" + "3" * 16,
            question_prompt="?",
            gap_file="a.csv",
            gap_field="x",
            gap_column="unit",
            gap_part="Funding",
        )
    with pytest.raises(ValueError):
        DocumentQuestion(question_id="q-1", question_prompt="?", gap_section="A")

    # A suggestion is offered with how it was derived, and the one never comes without the other.
    offered = cell.model_copy(
        update={"suggested_answer": "pH units", "suggestion_derivation": Derivation.MODEL}
    )
    suggesting = asking.model_copy(update={"document_questions": [section, offered]})
    env = _succeeded(payload=suggesting, evidence=[_input_evidence()]).to_document()
    validate.validate_envelope(env)
    assert Document.model_validate(env["payload"]).document_questions[1] == offered
    with pytest.raises(ValueError, match="how it was derived"):
        DocumentQuestion.model_validate(
            {**cell.model_dump(exclude_none=True), "suggested_answer": "pH units"}
        )
    with pytest.raises(ValueError, match="how it was derived"):
        DocumentQuestion.model_validate(
            {**cell.model_dump(exclude_none=True), "suggestion_derivation": "model"}
        )

    answer = DraftAnswer(answered_question=cell.question_id, answer_text="pH units")
    doc = to_document(
        InvocationRequest(
            agent_id="advisor.documentation",
            input=DraftRequest(document_kind=DocumentKind.README, draft_answers=[answer]),
        )
    )
    validate.validate_request(doc)
    assert DraftRequest.model_validate(doc["input"]).draft_answers == [answer]


def test_a_cell_question_may_fill_a_column_several_files_share() -> None:
    """One question about a column that several files share names each file its answer fills,
    its own cell's file among them (docs/specs/drafting.md, invariant 5)."""
    shared = DocumentQuestion(
        question_id="q-" + "5" * 16,
        question_prompt="Unit?",
        gap_file="run_1/forces.csv",
        gap_field="Cd",
        gap_column="unit",
        gap_files=["run_1/forces.csv", "run_2/forces.csv"],
    )
    asking = Document(
        document_kind=DocumentKind.DATA_DICTIONARY,
        media_type="text/csv",
        document_text="file,field\n",
        document_derivation=Derivation.TEMPLATE,
        document_questions=[shared],
        grounded_on=[_input_ref()],
    )
    env = _succeeded(payload=asking, evidence=[_input_evidence()]).to_document()
    validate.validate_envelope(env)
    assert Document.model_validate(env["payload"]).document_questions == [shared]

    for files in (["run_2/forces.csv"], ["run_1/forces.csv"] * 2):
        with pytest.raises(ValueError, match="include the cell's file"):
            shared.model_validate({**shared.model_dump(), "gap_files": files})
    with pytest.raises(ValueError, match="include the cell's file"):
        DocumentQuestion(
            question_id="q-" + "5" * 16,
            question_prompt="?",
            gap_section="Files",
            gap_files=["a.csv"],
        )


def test_a_requirement_set_is_a_standard_or_one_repositorys_override() -> None:
    """A deposit's requirements come from a metadata standard's set, with an optional override per
    repository merged on top (docs/specs/deposit.md). Both are one class, kept as the deployment's
    YAML."""
    schema = json.loads((SCHEMA / "generated" / "RequirementSet.schema.json").read_text("utf-8"))
    assert schema["properties"]["schema_class"]["enum"] == ["RequirementSet"]
    assert set(schema["$defs"]["Obligation"]["enum"]) == {o.value for o in Obligation}
    assert schema["additionalProperties"] is False

    override = RequirementSet(
        requirement_set_id="orda",
        version=2,
        title="ORDA",
        conforms_to="http://datacite.org/schema/kernel-4",
        re3data_id="r3d100012124",
        fields=[
            RequirementField(
                property="subjects",
                qualifier={"subjectScheme": "ANZSRC Fields of Research"},
                term="schema:about",
                obligation=Obligation.REQUIRED,
                form_label="Categories",
            )
        ],
        required_documents=[DocumentKind.METADATA_RECORD],
        licences=["CC-BY-4.0"],
    )
    document = override.model_dump(mode="json", exclude_none=True)
    assert ClassSchema.of(RequirementSet).errors(document) == []
    assert RequirementSet.model_validate(document) == override
    assert ClassSchema.of(RequirementSet).errors({**document, "repository_id": "orda"})
    with pytest.raises(ValueError):
        RequirementSet(
            requirement_set_id="orda", version=1, title="x", conforms_to="x", re3data_id="orda"
        )


@pytest.mark.parametrize(
    ("term", "iri"),
    [
        ("schema:name", "http://schema.org/name"),
        ("dcterms:provenance", "http://purl.org/dc/terms/provenance"),
        ("dcat:keyword", "http://www.w3.org/ns/dcat#keyword"),
        ("prov:wasDerivedFrom", "http://www.w3.org/ns/prov#wasDerivedFrom"),
        ("http://purl.org/dc/terms/provenance", "http://purl.org/dc/terms/provenance"),
    ],
)
def test_a_requirement_fields_term_is_a_curie_or_iri_of_a_registered_vocabulary(
    term: str, iri: str
) -> None:
    """A field names its term by CURIE or IRI, and the term the contract's schema and its mirror
    accept is the one `expand_term` reads (docs/specs/metadata-standards.md, invariant 7)."""
    field = RequirementField(property="titles", term=term, obligation=Obligation.REQUIRED)
    assert expand_term(field.term) == iri
    document = {"fields": [field.model_dump(mode="json", exclude_none=True)]}
    schema = ClassSchema.of(RequirementSet)
    base = {
        "schema_class": "RequirementSet",
        "requirement_set_id": "datacite-4",
        "version": 1,
        "title": "DataCite",
        "conforms_to": "http://datacite.org/schema/kernel-4",
    }
    assert schema.errors({**base, **document}) == []


@pytest.mark.parametrize("term", ["name", "foaf:name", "dd:lineage", "https://example.org/x"])
def test_a_term_of_no_registered_vocabulary_is_refused(term: str) -> None:
    with pytest.raises(ValueError):
        RequirementField(property="titles", term=term, obligation=Obligation.REQUIRED)


def test_a_field_kept_with_a_schema_org_name_reads_as_its_schema_term() -> None:
    """A field recorded before terms were IRIs, in a project log, a blob or a request (#1357)."""
    field = RequirementField.model_validate(
        {"property": "titles", "schema_org": "name", "obligation": "required"}
    )
    assert field.term == "schema:name"
    assert "schema_org" not in field.model_dump()


def test_a_draft_request_is_the_core_input_of_every_drafter() -> None:
    """A drafter is asked for one kind of document and given the project's facts: the inventory,
    the merged requirements, the approved metadata record (#572) and, to regenerate, the current
    version with its decision (#200)."""
    schema = json.loads((SCHEMA / "generated" / "DraftRequest.schema.json").read_text("utf-8"))
    assert schema["properties"]["schema_class"]["enum"] == ["DraftRequest"]
    assert set(schema["required"]) == {"schema_class", "document_kind"}
    assert set(schema["$defs"]["VersionState"]["enum"]) == {s.value for s in VersionState}
    assert {"version_ref", "media_type", "document_text", "version_state"} == set(
        schema["$defs"]["CurrentVersion"]["required"]
    )
    assert {"version_ref", "media_type", "document_text"} == set(
        schema["$defs"]["ApprovedMetadataRecord"]["required"]
    )

    asked = DraftRequest(
        document_kind=DocumentKind.METADATA_RECORD,
        requirements=RepositoryRequirements(
            repository_id="r3d100012124",
            re3data_id="r3d100012124",
            repository_name="ORDA",
            conforms_to="http://datacite.org/schema/kernel-4",
            requirement_sets=[RequirementSetUse(ref="datacite-4@v1", sha256="0" * 64)],
            fields=[
                RequirementField(
                    property="titles", term="schema:name", obligation=Obligation.REQUIRED
                )
            ],
            required_documents=[DocumentKind.METADATA_RECORD],
        ),
        metadata_record=ApprovedMetadataRecord(
            version_ref=DocumentVersionRef(document_id=new_invocation_id(), version=2),
            media_type="application/json",
            conforms_to="http://datacite.org/schema/kernel-4",
            document_text='{"titles": [{"title": "Soil survey"}]}',
        ),
        current_version=CurrentVersion(
            version_ref=DocumentVersionRef(document_id=new_invocation_id(), version=1),
            media_type="application/json",
            document_text="{}",
            version_state=VersionState.REJECTED,
            decision_reason="The title is wrong.",
        ),
    )
    document = asked.model_dump(mode="json", exclude_none=True)
    assert ClassSchema.of(DraftRequest).errors(document) == []
    assert DraftRequest.model_validate(document) == asked
    assert ClassSchema.of(DraftRequest).errors({**document, "project_id": "x"})
    bare = {"schema_class": "DraftRequest", "document_kind": "readme"}
    assert ClassSchema.of(DraftRequest).errors(bare) == []


def test_an_inventory_of_parts_puts_every_file_under_one_part_folder() -> None:
    """An inventory may be made of several folders' scans (docs/specs/projects.md). Each file lies
    under exactly one part's folder, and no folder is inside another."""

    def entry(path: str) -> InventoryFile:
        return InventoryFile(
            file_path=path,
            file_size=1,
            file_sha256="0" * 64,
            file_identified_by=IdentificationMethod.EXTENSION,
        )

    def part(folder: str) -> InventoryPart:
        return InventoryPart(
            part_folder=folder,
            part_tool="dd-inventory",
            part_tool_version="0.1.0",
            part_made_at=datetime(2026, 10, 30, tzinfo=UTC),
        )

    made = {
        "inventory_tool": "dd-inventory",
        "inventory_tool_version": "0.1.0",
        "inventory_made_at": datetime(2026, 10, 30, tzinfo=UTC),
    }
    inventory = FileInventory(
        **made,
        inventory_files=[entry("instrument/run1.csv"), entry("lab/a.csv")],
        inventory_parts=[part("instrument"), part("lab")],
    )
    document = inventory.model_dump(mode="json", exclude_none=True)
    assert ClassSchema.of(FileInventory).errors(document) == []
    assert inventory_part_problems(document) == []
    assert FileInventory.model_validate(document) == inventory
    for files, folders in (
        (["lab/a.csv", "lab/2024/b.csv"], ["lab", "lab/2024"]),
        (["elsewhere/a.csv"], ["lab"]),
        (["lab/a.csv"], ["lab", "lab"]),
    ):
        with pytest.raises(ValueError):
            FileInventory(
                **made,
                inventory_files=[entry(f) for f in files],
                inventory_parts=[part(f) for f in folders],
            )
    for folder in ("/lab", "lab/", "a//b", ""):
        with pytest.raises(ValueError):
            part(folder)
    for folder in ("..", "a/./b"):
        bad = document | {"inventory_parts": [part(folder).model_dump(mode="json")]}
        assert inventory_part_problems(bad)


def test_a_file_inventory_is_a_core_input_that_holds_facts_about_files_not_their_content() -> None:
    """The project holds an inventory of its data files in place of the files
    (docs/specs/projects.md). Each file has a relative path, a size and a digest; ambiguous PRONOM
    matches are all kept."""
    schema = json.loads((SCHEMA / "generated" / "FileInventory.schema.json").read_text("utf-8"))
    assert schema["properties"]["schema_class"]["enum"] == ["FileInventory"]
    assert set(schema["$defs"]["IdentificationMethod"]["enum"]) == {
        m.value for m in IdentificationMethod
    }
    entry = schema["$defs"]["InventoryFile"]
    assert {"file_path", "file_size", "file_sha256", "file_identified_by"} == set(entry["required"])
    assert "grounded_on" not in schema["properties"]

    inventory = FileInventory(
        inventory_tool="dd-inventory",
        inventory_tool_version="0.1.0",
        inventory_made_at=datetime(2026, 10, 30, tzinfo=UTC),
        inventory_files=[
            InventoryFile(
                file_path="data/readings.csv",
                file_size=31,
                file_sha256="0" * 64,
                file_media_type="text/csv",
                file_pronom_ids=["x-fmt/18"],
                file_identified_by=IdentificationMethod.EXTENSION,
                file_fields=[TableField(name="site", field_type="string")],
            )
        ],
    )
    document = inventory.model_dump(mode="json", exclude_none=True)
    assert ClassSchema.of(FileInventory).errors(document) == []
    assert FileInventory.model_validate(document) == inventory
    for path in ("/home/someone/data.csv", ""):
        with pytest.raises(ValueError):
            InventoryFile(
                file_path=path,
                file_size=0,
                file_sha256="0" * 64,
                file_identified_by=IdentificationMethod.NONE,
            )
