"""How a statement offers access, by rule (access_rules.toml).

The classes, in the order the first to apply wins:

- `repository`: in a repository or database, by identifier or by name;
- `linked`: at a DOI or URL that is not a known repository (a lab's website, say);
- `restricted`: not openly available, whether or not access can be asked for;
- `on_request`: from the authors on request;
- `within_paper`: in the article or its supplementary material;
- `not_applicable`: no data or code to share;
- `unclear`: no rule applies.

A statement can say several things ("raw data are restricted; processed data are in Zenodo"), so
every class that applies is kept as well as the first.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Literal

from dd_availability_statements.identifiers import Identifier

type Access = Literal[
    "repository",
    "linked",
    "restricted",
    "on_request",
    "within_paper",
    "not_applicable",
    "unclear",
]

CLASSES: tuple[Access, ...] = (
    "repository",
    "linked",
    "restricted",
    "on_request",
    "within_paper",
    "not_applicable",
)


@dataclass(frozen=True)
class Rule:
    id: str
    pattern: re.Pattern[str]
    access: Access | None = None


@dataclass(frozen=True)
class Classification:
    access: Access
    """The first class, in CLASSES order, that applies; `unclear` when none does."""
    classes: tuple[Access, ...]
    """Every class that applies, in CLASSES order."""
    rules: tuple[str, ...]
    """The id of every rule that matched, including `repository-identifier` and
    `other-identifier` for the identifiers cited."""
    reasons: tuple[str, ...]
    """For a restricted statement, the reasons it gives (personal data, ethics or consent, a
    third party or licence, security or law); empty otherwise."""

    @property
    def justified(self) -> bool | None:
        """Whether a restricted statement gives a reason; None when access is not restricted."""
        return bool(self.reasons) if "restricted" in self.classes else None


@cache
def rules() -> tuple[tuple[Rule, ...], tuple[Rule, ...]]:
    """The access rules and the reason rules, from the packaged table."""
    table = tomllib.loads(
        files("dd_availability_statements").joinpath("access_rules.toml").read_text("utf-8")
    )
    access = tuple(
        Rule(r["id"], re.compile(r["pattern"], re.IGNORECASE), r["access"]) for r in table["rule"]
    )
    for rule in access:
        if rule.access not in CLASSES:
            raise ValueError(f"access_rules.toml: {rule.id} names no class: {rule.access!r}")
    reasons = tuple(Rule(r["id"], re.compile(r["pattern"], re.IGNORECASE)) for r in table["reason"])
    return access, reasons


def classify(text: str, identifiers: list[Identifier]) -> Classification:
    access_rules, reason_rules = rules()
    fired: list[Rule] = [rule for rule in access_rules if rule.pattern.search(text)]
    named = [r.id for r in fired]
    found = {r.access for r in fired}
    if any(i.at_repository() for i in identifiers):
        found.add("repository")
        named.append("repository-identifier")
    if any(not i.at_repository() for i in identifiers):
        found.add("linked")
        named.append("other-identifier")
    classes = tuple(c for c in CLASSES if c in found)
    reasons = (
        tuple(r.id for r in reason_rules if r.pattern.search(text))
        if "restricted" in classes
        else ()
    )
    return Classification(classes[0] if classes else "unclear", classes, tuple(named), reasons)
