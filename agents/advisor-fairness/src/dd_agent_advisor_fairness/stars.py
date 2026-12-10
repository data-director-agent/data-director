"""The 5-star open data rating (`stars.yaml`), from the rule table's verdicts and the dataset's
formats: those identified in its files where they were checked, and otherwise those its metadata
declare (`formats.py`). Every value is decided by rule. It rates how open the data are, not how
FAIR (R4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import yaml

from dd_agent_advisor_fairness import formats
from dd_agent_advisor_fairness.artefacts import FilesChecked
from dd_agent_advisor_fairness.classes import PublishedRecord
from dd_agent_advisor_fairness.feedback import Verdict
from dd_agent_advisor_fairness.formats import Need

STARS = Path(__file__).with_name("stars.yaml")


@dataclass(frozen=True)
class Star:
    star: int
    needs: str
    checks: tuple[str, ...] = ()
    formats: Need | None = None


@dataclass(frozen=True)
class Rating:
    """How many stars a record has; what the next one needs; whether that waits for the
    repository to supply something at deposit, as a draft's DOI does; and whether the formats
    identified in the files, rather than those declared, decided the format stars."""

    stars: int
    next_needs: str | None = None
    after_deposit: bool = False
    from_files: bool = False


def load_stars(path: Path = STARS, checks: Sequence[str] = ()) -> list[Star]:
    """The table, in order of stars. With `checks`, every check a star names must be one."""
    with path.open(encoding="utf-8") as fh:
        table = yaml.safe_load(fh)
    stars = [
        Star(
            star=int(entry["star"]),
            needs=" ".join(str(entry["needs"]).split()),
            checks=tuple(str(c) for c in entry.get("checks", ())),
            formats=entry.get("formats"),
        )
        for entry in table
    ]
    if [s.star for s in stars] != list(range(1, 6)):
        raise ValueError(f"{path}: the stars must be 1 to 5, in order")
    for star in stars:
        if bool(star.checks) == (star.formats is not None):
            raise ValueError(f"{path}: star {star.star} needs either checks or formats")
        if star.formats is not None and star.formats not in get_args(Need.__value__):
            raise ValueError(f"{path}: star {star.star} needs formats {get_args(Need.__value__)}")
        if checks and (unknown := set(star.checks) - set(checks)):
            raise ValueError(f"{path}: star {star.star} names unknown checks {sorted(unknown)}")
    return stars


def rate(
    stars: Sequence[Star],
    verdicts: Sequence[Verdict],
    record: PublishedRecord,
    files: FilesChecked | None = None,
) -> Rating:
    """The stars `record` has: each up to the first it does not meet."""
    by_check = {v.rule.check: v for v in verdicts}
    from_files = files is not None and files.decide_formats
    kinds = list(files.formats) if files is not None and from_files else []
    if not from_files:
        kinds = formats.declared(record.formats)
    earned = 0
    for star in stars:
        named = [by_check[c] for c in star.checks if c in by_check]
        if star.formats is not None:
            met = formats.has(kinds, star.formats)
        else:
            met = len(named) == len(star.checks) and all(v.met for v in named)
        if not met:
            waits = any(v.after_deposit for v in named)
            return Rating(earned, star.needs, after_deposit=waits, from_files=from_files)
        earned = star.star
    return Rating(earned, from_files=from_files)
