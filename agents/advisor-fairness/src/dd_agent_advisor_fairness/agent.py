"""advisor.fairness: the FAIR Assessor persona (docs/specs/agents.md). A model-backed alpha.

Serves `post.fairness` (R12) and `post.retrofit` (R9). It checks the metadata of an already
published dataset, as the researcher gives it (`PublishedRecord`), against a short list of
FAIR-related presence checks, and recommends a retrofit for each check not met.

It also gives feedback on the project's metadata record while it is drafted
(`ProjectMetadataDraft`, #430, #432), at any point in the work, and serves `deposit.fairness`
with it, the check before submission: the conductor gives it the record's latest version and the
version a person approved last
(`GivenProjectMetadataRecord`). The feedback puts what is met first, tallies the checks for each
of F, A, I and R, names the next steps most worth taking, and says which checks are newly met since
the approved version. A check the repository fills at deposit, such as the DOI, is not expected of
a draft and not counted (`after_deposit` in `checks.yaml`).

It is advisory and changes no record: the researcher decides what to change. It gives no score and
is not a FAIRness evaluation (R4). Whether each check is met is decided by the rule table, never by
a model (`rules.py`); so are the tallies and next steps (`feedback.py`). The recommendation for
each check to act on comes from a writer (`write.py`): text a model writes for this record by
default, or, with `DD_FAIRNESS_WRITER=template` (`factory.py`), the table's own text, recorded in
`recommendation_derivation`.

For a published record with an identifier, where the deployment grants it the artefact checks
server (`artefacts.py`, #1677), it downloads the record's files through the tool gateway and reports
whether they hold the basics of reuse (`artefact_checks`), citing the tool's record. The files then
decide the checks of a data dictionary, well-formed tables and units, and the formats identified
in them decide the open format check and the 2-star and 3-star open data rating, rather than the
media types declared (#1684). Otherwise it reads only its input, says why the files were not
checked, and leaves those three checks out. Its grounding mode is `retrieval`,
so the input it reads itself is under a retrieval span.

For a published record whose identifier is a DOI, where the deployment grants it the PID
resolver's DOI tools (`resolve.py`, #704), it resolves the DOI and makes each check on the record
the registration agency holds, which is what others see, rather than on what was typed; each check
says which it was made on (`assessed_from`), and where the two disagree the report says so
(`record_differences`). Running a community FAIRness tool such as F-UJI is TODO(#704); discovering
related datasets is TODO(#954).

Each check names the RDA FAIR Data Maturity Model and FAIRsFAIR indicators it bears on
(`checks.yaml`). Where the deployment grants them, it looks the licence up in the SPDX licence list,
which decides whether a licence the table does not list is open, and the formats up in the Library
of Congress's descriptions, which it cites and which decide nothing (`openness.py`). The report
rates the data on the 5-star open data scheme, by rule (`stars.py`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from dd_agent_advisor_fairness import artefacts, datacite, openness, resolve, stars
from dd_agent_advisor_fairness.classes import (
    AssessedFrom,
    FairCheck,
    FairnessReport,
    IndicatorMaturity,
    ProjectMetadataDraft,
    PublishedRecord,
)
from dd_agent_advisor_fairness.feedback import Verdict, judge, next_steps, summary, tallies
from dd_agent_advisor_fairness.rules import Rule, load_checks
from dd_agent_advisor_fairness.stars import Rating, Star, load_stars
from dd_agent_advisor_fairness.write import Recommendation, TemplateWriter, Unmet, Writer, Writing
from dd_sdk.agent import (
    AgentResult,
    AgentSpec,
    Derived,
    RunContext,
    abstain,
    input_evidence,
    input_ref,
)
from dd_sdk.contract.classes import ClassSchema
from dd_sdk.contract.models import (
    Derivation,
    DocumentVersionRef,
    GroundingMode,
    InvocationRequest,
    Outcome,
    OutcomeStatus,
    ReasonCode,
)
from dd_sdk.tools import Tools
from dd_sdk.tracing import retrieval_span

NOT_AN_EVALUATION = (
    "This is not a FAIRness evaluation: it checks only whether the metadata given here are present "
    "and in an expected form, against a short list."
)
NOT_RESOLVED = (
    "The identifier was not resolved: the repository's metadata record and landing page were not "
    "read, only the metadata given here."
)
INDICATORS = (
    "Each check names the community indicators it bears on, of the RDA FAIR Data Maturity Model "
    "and the FAIRsFAIR metrics, and tests only part of what each asks."
)
DECLARED_FORMATS = (
    "The open format check and the 2-star and 3-star open data rating rest on the media types "
    "the metadata declare, not on the formats of the files themselves, which were not identified."
)
STARS_AFTER_DEPOSIT = (
    "The 5-star open data rating stops at the star that needs what the repository supplies at "
    "deposit, such as the DOI."
)
LIMITATIONS = (
    NOT_AN_EVALUATION,
    INDICATORS,
    "It does not read the repository's landing page or run a community FAIRness tool.",
    "It does not yet discover related datasets or outputs.",
    "Its recommendations change no record. Submit any change to the repository yourself.",
)
DRAFT_LIMITATIONS = (
    NOT_AN_EVALUATION.replace("the metadata given here", "the draft's metadata"),
    INDICATORS,
    "Its feedback changes no record. Edit or approve the draft yourself.",
)
AFTER_DEPOSIT_LIMITATION = (
    "Checks of what the repository supplies at deposit, such as the DOI and how the data are "
    "accessed, are left until then and not counted."
)
MODEL_LIMITATION = (
    "Recommendations marked as written by a model were tailored to the metadata given here and "
    "were not checked against the published record. Review each before acting on it."
)
NO_DRAFT = (
    "The project holds no metadata record yet. Ask the Metadata Librarian to draft one, then ask "
    "again for feedback on it."
)


@dataclass(frozen=True)
class Assessment:
    """What a run assesses: the record, the verdicts on it, and for a draft, the versions."""

    record: PublishedRecord
    verdicts: list[Verdict]
    limitations: tuple[str, ...]
    assessed_version: DocumentVersionRef | None = None
    compared_with: DocumentVersionRef | None = None
    resolved: resolve.Resolved | None = None
    draft: bool = False
    looked_up: openness.Openness = field(default_factory=openness.Openness)
    files: artefacts.FilesChecked | None = None

    def assessed_from(self, check_field: str) -> AssessedFrom | None:
        """What a check of `check_field` was made on: none for a draft."""
        if self.draft:
            return None
        if self.resolved is not None and check_field in self.resolved.registered_fields:
            return AssessedFrom.registered
        return AssessedFrom.given


class FairAssessor:
    spec = AgentSpec(
        agent_id="advisor.fairness",
        version="0.7.0a1",
        title="FAIR Assessor",
        icon="🌱",
        description=(
            "Alpha. Checks a dataset's metadata against a short list of FAIR-related presence "
            "checks: a published record the researcher gives, or, at any time, the project's draft "
            "metadata record. It says what is already met first, tallies the checks for each of "
            "F, A, I and R, names the next steps most worth taking and, for a draft, what is newly "
            "met since the version approved. With a model configured, the recommendations are "
            "tailored to the record. Given a published record's identifier and an artefact checks "
            "server, it also checks the record's files for the basics of reuse, a data "
            "dictionary, well-formed tables and units, and judges open formats and the open data "
            "stars from the formats identified in the files. Given a DOI and "
            "a DOI resolver, it checks the record the registration agency holds and says where it "
            "differs from what was given. Each check names the RDA and FAIRsFAIR indicators it "
            "bears on, and the report rates the data on the 5-star open data scheme. Given the "
            "SPDX licence list, it counts any licence it marks free or open source as open; given "
            "the Library of Congress's format descriptions, it cites them for the formats "
            "declared. Not a FAIRness evaluation; changes no record."
        ),
        action_class="advise",
        accepts=(ClassSchema.of(PublishedRecord), ClassSchema.of(ProjectMetadataDraft)),
        grounding_mode=GroundingMode.RETRIEVAL,
        tools=(*artefacts.USES, *resolve.USES, *openness.USES),
        payload=ClassSchema.of(FairnessReport),
        derivations={
            "checks.principle": Derived(Derivation.TEMPLATE),
            "checks.check": Derived(Derivation.TEMPLATE),
            "checks.indicators": Derived(Derivation.TEMPLATE),
            "checks.maturity": Derived(Derivation.TEMPLATE),
            "checks.met": Derived(Derivation.LEXICAL),
            "checks.after_deposit": Derived(Derivation.LEXICAL),
            "checks.newly_met": Derived(Derivation.LEXICAL),
            "checks.assessed_from": Derived(Derivation.LEXICAL),
            "checks.recommendation": Derived(
                Derivation.MODEL, recorded_in="recommendation_derivation"
            ),
            "principle_tallies": Derived(Derivation.LEXICAL),
            "next_steps": Derived(Derivation.LEXICAL),
            "registry_outcome": Derived(Derivation.REGISTRY),
            "record_differences": Derived(Derivation.LEXICAL),
            "artefact_fetch_outcome": Derived(Derivation.REGISTRY),
            "artefact_checks.artefact_check": Derived(Derivation.REGISTRY),
            "artefact_checks.artefact_status": Derived(Derivation.REGISTRY),
            "artefact_checks.artefact_evidence": Derived(Derivation.REGISTRY),
            "licence_outcome": Derived(Derivation.REGISTRY),
            "format_descriptions": Derived(Derivation.REGISTRY),
            "open_data_stars": Derived(Derivation.LEXICAL),
            "open_data_stars_from": Derived(Derivation.LEXICAL),
            "next_star_needs": Derived(Derivation.TEMPLATE),
            "limitations": Derived(Derivation.TEMPLATE),
        },
        serves=("deposit.fairness", "post.fairness", "post.retrofit"),
    )

    def __init__(self, writer: Writer | None = None, rules: list[Rule] | None = None) -> None:
        self.writer = writer or TemplateWriter()
        self.rules = rules if rules is not None else load_checks()
        self.stars: list[Star] = load_stars(checks=[rule.check for rule in self.rules])

    def run(self, request: InvocationRequest, ctx: RunContext) -> AgentResult:
        given = request.input
        if isinstance(given, ProjectMetadataDraft):
            assessed = self._draft(given, ctx.tools)
        else:
            assert isinstance(given, PublishedRecord)  # the conductor checked spec.accepts
            assessed = self._published(given, ctx)
        if isinstance(assessed, AgentResult):
            return assessed
        # The agent reads its input itself, and in retrieval mode a cited input needs a retrieval
        # span (G2). The files, where checked, are retrieved and recorded by the gateway.
        with retrieval_span(ctx.tracer, ctx.input_ref, ctx.input_hash):
            pass
        return self._report(assessed, ctx, draft=isinstance(given, ProjectMetadataDraft))

    def _published(self, given: PublishedRecord, ctx: RunContext) -> Assessment | AgentResult:
        if not given.identifier and not given.title:
            return abstain(
                ReasonCode.INSUFFICIENT_INPUT, "Give the published dataset's identifier or title."
            )
        resolved = resolve.resolve(ctx.tools, given) if given.identifier else None
        record = resolved.record or given if resolved else given
        looked_up = openness.look_up(ctx.tools, [record.licence], record.formats)
        open_ids = looked_up.open_licences
        files = (
            artefacts.check_files(ctx.tools, given.identifier.strip()) if given.identifier else None
        )
        return Assessment(
            record,
            judge(self.rules, record, draft=False, open_licences=open_ids, files=files),
            (*LIMITATIONS, resolved.limitation if resolved else NOT_RESOLVED),
            resolved=resolved,
            looked_up=looked_up,
            files=files,
        )

    def _draft(self, given: ProjectMetadataDraft, tools: Tools | None) -> Assessment | AgentResult:
        draft = given.project_metadata_draft
        text = draft.document_text if draft is not None else given.draft_text
        if not text or not text.strip():
            return abstain(ReasonCode.INSUFFICIENT_INPUT, NO_DRAFT)
        try:
            record = PublishedRecord.model_validate(datacite.fields(text))
        except datacite.NotDataCiteError as exc:
            return abstain(
                ReasonCode.INSUFFICIENT_INPUT,
                f"The metadata record cannot be read as DataCite JSON: {exc}.",
            )
        approved, compared_with = self._approved(given)
        licences = [record.licence, approved.licence if approved else None]
        looked_up = openness.look_up(tools, licences, record.formats)
        verdicts = judge(
            self.rules,
            record,
            draft=True,
            approved=approved,
            open_licences=looked_up.open_licences,
        )
        limitations: tuple[str, ...] = DRAFT_LIMITATIONS
        if any(v.after_deposit for v in verdicts):
            limitations = (*limitations, AFTER_DEPOSIT_LIMITATION)
        return Assessment(
            record,
            verdicts,
            limitations,
            assessed_version=draft.version_ref if draft is not None else None,
            compared_with=compared_with,
            draft=True,
            looked_up=looked_up,
        )

    @staticmethod
    def _approved(
        given: ProjectMetadataDraft,
    ) -> tuple[PublishedRecord | None, DocumentVersionRef | None]:
        """The approved version to compare the draft with, read as a record, and its reference;
        neither when none was approved, it is the version assessed, or it cannot be read."""
        approved = given.project_metadata_approved
        draft = given.project_metadata_draft
        if approved is None or (draft is not None and draft.version_ref == approved.version_ref):
            return None, None
        try:
            fields = datacite.fields(approved.document_text)
        except datacite.NotDataCiteError:
            return None, None
        return PublishedRecord.model_validate(fields), approved.version_ref

    def _report(
        self,
        assessed: Assessment,
        ctx: RunContext,
        *,
        draft: bool,
    ) -> AgentResult:
        files = assessed.files
        verdicts = assessed.verdicts
        to_act_on = [v for v in verdicts if v.to_act_on]
        writing = self.writer.write(
            assessed.record,
            [Unmet(v.rule.principle, v.rule.check, v.rule.recommendation) for v in to_act_on],
            ctx,
        )
        written = dict(zip((v.rule.check for v in to_act_on), writing.recommendations, strict=True))
        counted = tallies(verdicts)
        steps = next_steps(verdicts)
        rating = stars.rate(self.stars, verdicts, assessed.record, files)
        looked_up = assessed.looked_up
        by_model = any(r.derivation == Derivation.MODEL for r in writing.recommendations)
        limitations = [
            *assessed.limitations,
            *((MODEL_LIMITATION,) if by_model else ()),
            *((files.limitation,) if files else ()),
            *looked_up.limitations,
            *((STARS_AFTER_DEPOSIT,) if rating.after_deposit else ()),
            *((DECLARED_FORMATS,) if not draft and not rating.from_files else ()),
        ]
        resolved = assessed.resolved
        cited = (
            *(resolved.records if resolved else ()),
            *looked_up.records,
            *(files.records if files else ()),
        )
        whose, verb = _whose(draft=draft, resolved=resolved)
        calls = writing.calls
        return AgentResult(
            outcome=Outcome(
                status=OutcomeStatus.SUCCEEDED,
                statement=(
                    f"{summary(whose, verb, verdicts, counted, steps)} {_how_written(writing)} "
                    f"{_differences_said(resolved)}{_files_said(files)}{_stars_said(rating)}"
                    "This is not a FAIRness evaluation."
                ),
            ),
            payload=FairnessReport(
                checks=_checks(verdicts, written, assessed),
                principle_tallies=counted,
                next_steps=steps,
                assessed_version=assessed.assessed_version,
                compared_with=assessed.compared_with,
                registry_outcome=resolved.outcome if resolved else None,
                record_differences=list(resolved.differences) if resolved else [],
                artefact_fetch_outcome=files.outcome if files else None,
                artefact_checks=list(files.checks) if files else [],
                licence_outcome=looked_up.licence_outcome,
                format_descriptions=list(looked_up.format_descriptions),
                open_data_stars=rating.stars,
                open_data_stars_from=_stars_from(rating, assessed),
                next_star_needs=rating.next_needs,
                limitations=limitations,
                grounded_on=[input_ref(ctx), *(r.ref() for r in cited)],
            ),
            evidence=[input_evidence(ctx), *(r.evidence() for r in cited)],
            model_id=writing.model_id,
            input_tokens=writing.usage.input_tokens,
            output_tokens=writing.usage.output_tokens,
            model_calls=calls.calls if calls is not None else (),
            prompts=calls.prompts if calls is not None else {},
        )


def _checks(
    verdicts: Sequence[Verdict], written: dict[str, Recommendation], assessed: Assessment
) -> list[FairCheck]:
    checks = []
    for verdict in verdicts:
        got = written.get(verdict.rule.check)
        checks.append(
            FairCheck(
                principle=verdict.rule.principle,
                check=verdict.rule.check,
                indicators=list(verdict.rule.indicators),
                maturity=IndicatorMaturity(verdict.rule.maturity)
                if verdict.rule.maturity
                else None,
                met=verdict.met,
                after_deposit=verdict.after_deposit or None,
                newly_met=verdict.newly_met,
                assessed_from=AssessedFrom.files
                if verdict.from_files
                else assessed.assessed_from(verdict.rule.field),
                recommendation=got.text if got else None,
                recommendation_derivation=got.derivation if got else None,
            )
        )
    return checks


def _stars_from(rating: Rating, assessed: Assessment) -> AssessedFrom | None:
    """What the format stars were rated on: the files, or the declared formats' record."""
    return AssessedFrom.files if rating.from_files else assessed.assessed_from("formats")


def _whose(*, draft: bool, resolved: resolve.Resolved | None) -> tuple[str, str]:
    """Whose metadata the statement says were checked, and the verb that agrees with it."""
    if draft:
        return "Your draft metadata record", "meets"
    if resolved is not None and resolved.record is not None:
        return "The registered record", "meets"
    return "The metadata given", "meet"


def _differences_said(resolved: resolve.Resolved | None) -> str:
    """What the statement says about where the metadata given and the registered record differ."""
    if resolved is None or not resolved.differences:
        return ""
    named = ", ".join(resolved.differences)
    return f"The metadata given differ from the registered record in: {named}. "


def _files_said(files: artefacts.FilesChecked | None) -> str:
    """What the statement says about the record's files, when they were checked."""
    if files is None or not files.checks:
        return ""
    applies = [c for c in files.checks if c.artefact_status != "not_applicable"]
    met = sum(c.artefact_status == "met" for c in applies)
    return f"Its files meet {met} of the {len(applies)} reuse checks that apply to them. "


def _stars_said(rating: Rating) -> str:
    """What the statement says about the 5-star open data rating."""
    said = f"As open data, it rates {rating.stars} of 5 stars."
    return f"{said} Next: {rating.next_needs} " if rating.next_needs else f"{said} "


def _how_written(writing: Writing) -> str:
    """What the statement says about the writer: whether a model wrote the recommendations, and
    what was not used."""
    if not writing.recommendations:
        return "There is nothing to recommend."
    if writing.model_id is None:
        return "No model is configured, so each recommendation is the rule table's own."
    if writing.unused:
        return (
            f"Each recommendation is the rule table's own, because {writing.unused} "
            f"({writing.model_id})."
        )
    by_model = sum(r.derivation == Derivation.MODEL for r in writing.recommendations)
    said = (
        f"A model ({writing.model_id}) tailored {by_model} of "
        f"{_count(len(writing.recommendations), 'recommendation')} to the record"
    )
    if writing.dropped:
        said += (
            f"; {_count(len(writing.dropped), 'item')} it returned "
            f"{'was' if len(writing.dropped) == 1 else 'were'} not used ("
            + "; ".join(writing.dropped)
            + ")"
        )
    return said + ". Review each before acting on it."


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def build() -> FairAssessor:
    """The template assessor. `factory.build` reads the agent's settings."""
    return FairAssessor()
