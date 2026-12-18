"""The rule table (`checks.yaml`): whether a record meets each check is decided here, by rule and
never by a model."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from dd_agent_advisor_fairness import formats
from dd_agent_advisor_fairness.artefacts import FilesChecked
from dd_agent_advisor_fairness.classes import ArtefactStatus, PublishedRecord

CHECKS = Path(__file__).with_name("checks.yaml")
TESTS = frozenset(
    {"present", "doi", "one_of", "any_in", "covered", "open_licence", "open_format", "artefact"}
)
# The artefact checks a rule may name (mcp-artefact-checks, its data checks).
ARTEFACT_CHECKS = frozenset({"data_dictionary", "tables_well_formed", "units"})
MATURITY = frozenset({"essential", "important", "useful"})
# An indicator of the RDA FAIR Data Maturity Model (RDA-F1-01M) or a FAIRsFAIR metric (FsF-F1-01D).
INDICATOR = re.compile(
    r"^(?:RDA-[FAIR]\d(?:\.\d)?-\d{2}[MD]|FsF-[FAIR]\d(?:\.\d)?-\d{2}(?:M|D|MD))$"
)
# A DOI, bare or as a resolver URL: the 10. prefix, a registrant code, a slash and a suffix.
DOI = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?10\.\d{4,9}/\S+$", re.IGNORECASE)


@dataclass(frozen=True)
class Rule:
    principle: str
    check: str
    test: str
    field: str
    recommendation: str
    priority: int
    after_deposit: bool = False
    values: frozenset[str] = frozenset()
    by: str | None = None
    indicators: tuple[str, ...] = ()
    maturity: str | None = None
    artefact: str | None = None


@dataclass(frozen=True)
class Seen:
    """What a rule may read besides the record: the licences the SPDX licence list marks as open
    (lower case), and the record's files, where they were checked."""

    open_licences: frozenset[str] = field(default_factory=frozenset)
    files: FilesChecked | None = None

    @property
    def files_decide(self) -> bool:
        return self.files is not None and self.files.decide_formats


@dataclass(frozen=True)
class Answer:
    """A rule's verdict on a record, and whether the record's files decided it."""

    met: bool
    from_files: bool = False


def load_checks(path: Path = CHECKS) -> list[Rule]:
    with path.open(encoding="utf-8") as fh:
        table = yaml.safe_load(fh)
    rules = []
    for entry in table:
        rule = Rule(
            principle=str(entry["principle"]),
            check=str(entry["check"]),
            test=str(entry["test"]),
            field=str(entry.get("field", "")),
            recommendation=" ".join(str(entry["recommendation"]).split()),
            priority=int(entry["priority"]),
            after_deposit=bool(entry.get("after_deposit", False)),
            values=frozenset(str(v).lower() for v in entry.get("values", ())),
            by=entry.get("by"),
            indicators=tuple(str(i) for i in entry.get("indicators", ())),
            maturity=entry.get("maturity"),
            artefact=entry.get("artefact"),
        )
        _check_rule(path, rule)
        rules.append(rule)
    return rules


def _check_rule(path: Path, rule: Rule) -> None:
    if rule.test not in TESTS:
        raise ValueError(f"{path}: check {rule.check!r} has unknown test {rule.test!r}")
    if rule.test == "artefact":
        if rule.artefact not in ARTEFACT_CHECKS:
            raise ValueError(f"{path}: check {rule.check!r} needs `artefact`, a check of files")
    elif rule.field not in PublishedRecord.model_fields:
        raise ValueError(f"{path}: check {rule.check!r} names unknown field {rule.field!r}")
    if rule.test == "covered" and rule.by not in PublishedRecord.model_fields:
        raise ValueError(f"{path}: check {rule.check!r} needs `by`, a field of the record")
    if not rule.principle or rule.principle[0] not in "FAIR":
        raise ValueError(f"{path}: check {rule.check!r} names no FAIR principle")
    if not rule.indicators or not all(INDICATOR.match(i) for i in rule.indicators):
        raise ValueError(f"{path}: check {rule.check!r} names no RDA or FsF indicator")
    if rule.maturity not in MATURITY:
        raise ValueError(f"{path}: check {rule.check!r} has no maturity of {sorted(MATURITY)}")


def meets(rule: Rule, record: PublishedRecord, seen: Seen | None = None) -> Answer | None:
    """Whether `record` meets `rule`, and whether its files decided it; None where the rule
    reads files that were not checked."""
    seen = seen or Seen()
    if rule.test == "artefact":
        status = seen.files.status(str(rule.artefact)) if seen.files else None
        if status is None or status == ArtefactStatus.not_applicable:
            return None
        return Answer(status == ArtefactStatus.met, from_files=True)
    if rule.test == "open_format" and seen.files_decide:
        assert seen.files is not None
        return Answer(formats.open_format(seen.files.formats, from_files=True), from_files=True)
    return Answer(_RECORD_TESTS[rule.test](rule, getattr(record, rule.field), record, seen))


def _doi(rule: Rule, value: str | None, record: PublishedRecord, seen: Seen) -> bool:
    return value is not None and DOI.match(value.strip()) is not None


def _one_of(rule: Rule, value: str | None, record: PublishedRecord, seen: Seen) -> bool:
    return value is not None and value.strip().lower() in rule.values


def _any_in(rule: Rule, value: list[str], record: PublishedRecord, seen: Seen) -> bool:
    return any(item.strip().lower() in rule.values for item in value)


def _open_licence(rule: Rule, value: str | None, record: PublishedRecord, seen: Seen) -> bool:
    return value is not None and value.strip().lower() in rule.values | seen.open_licences


def _open_format(rule: Rule, value: list[str], record: PublishedRecord, seen: Seen) -> bool:
    return formats.open_format(formats.declared(value), from_files=False)


def _covered(rule: Rule, value: list[str], record: PublishedRecord, seen: Seen) -> bool:
    assert rule.by is not None  # load_checks requires it
    return bool(value) and len(getattr(record, rule.by)) >= len(value)


_RECORD_TESTS: dict[str, Callable[[Rule, Any, PublishedRecord, Seen], bool]] = {
    "present": lambda rule, value, record, seen: bool(value),
    "doi": _doi,
    "one_of": _one_of,
    "any_in": _any_in,
    "open_licence": _open_licence,
    "open_format": _open_format,
    "covered": _covered,
}
