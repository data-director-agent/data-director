"""The 5-star open data rating (`stars.yaml`), from the rule table's verdicts and the record's
formats. Every value is decided by rule. It rates how open the data are, not how FAIR (R4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from dd_agent_advisor_fairness.classes import PublishedRecord
from dd_agent_advisor_fairness.feedback import Verdict

STARS = Path(__file__).with_name("stars.yaml")


@dataclass(frozen=True)
class Star:
    star: int
    needs: str
    checks: tuple[str, ...] = ()
    formats: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Rating:
    """How many stars a record has; what the next one needs; and whether that waits for the
    repository to supply something at deposit, as a draft's DOI does."""

    stars: int
    next_needs: str | None = None
    after_deposit: bool = False


def load_stars(path: Path = STARS, checks: Sequence[str] = ()) -> list[Star]:
    """The table, in order of stars. With `checks`, every check a star names must be one."""
    with path.open(encoding="utf-8") as fh:
        table = yaml.safe_load(fh)
    stars = [
        Star(
            star=int(entry["star"]),
            needs=" ".join(str(entry["needs"]).split()),
            checks=tuple(str(c) for c in entry.get("checks", ())),
            formats=frozenset(str(f).lower() for f in entry.get("formats", ())),
        )
        for entry in table
    ]
    if [s.star for s in stars] != list(range(1, 6)):
        raise ValueError(f"{path}: the stars must be 1 to 5, in order")
    for star in stars:
        if bool(star.checks) == bool(star.formats):
            raise ValueError(f"{path}: star {star.star} needs either checks or formats")
        if checks and (unknown := set(star.checks) - set(checks)):
            raise ValueError(f"{path}: star {star.star} names unknown checks {sorted(unknown)}")
    return stars


def rate(stars: Sequence[Star], verdicts: Sequence[Verdict], record: PublishedRecord) -> Rating:
    """The stars `record` has: each up to the first it does not meet."""
    by_check = {v.rule.check: v for v in verdicts}
    formats = {f.strip().lower() for f in record.formats}
    earned = 0
    for star in stars:
        named = [by_check[c] for c in star.checks if c in by_check]
        if star.formats:
            met = bool(formats & star.formats)
        else:
            met = len(named) == len(star.checks) and all(v.met for v in named)
        if not met:
            waits = any(v.after_deposit for v in named)
            return Rating(earned, star.needs, after_deposit=waits)
        earned = star.star
    return Rating(earned)
