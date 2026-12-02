"""How far the survey's criteria agree with a person's coding of the same papers.

A labels file has the criteria file's key columns (`paper`, and `artefact`, empty for a paper's
row with no artefact) and any criterion columns a person coded. For each criterion coded:

- `n`: rows both coded (a blank label is not coded, and a row the survey did not produce is
  listed in `unmatched`);
- `agreement`: the share of those rows on which they agree;
- `kappa`: Cohen's κ, agreement beyond what the two codings' own frequencies would give by
  chance (Cohen 1960); `None` when chance agreement is already total, where κ is undefined;
- `confusion`: counts by the person's label, then the survey's value;
- `disagreements`: each row where they differ.

κ needs a sample large enough for its categories: report `n` beside it, and read a κ from a few
rows as a hint, not a measurement.
"""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any

from dd_reuse_survey.criteria import COLUMNS, KEYS


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's κ for (label, predicted) pairs; None when it is undefined."""
    n = len(pairs)
    if n == 0:
        return None
    observed = sum(a == b for a, b in pairs) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[c] * second[c] for c in first.keys() | second.keys()) / (n * n)
    if expected >= 1:
        return None
    return (observed - expected) / (1 - expected)


def _key(row: dict[str, str]) -> tuple[str, str]:
    return (row.get("paper", "").strip(), (row.get("artefact") or "").strip())


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _criterion(
    column: str, labels: list[dict[str, str]], survey: dict[tuple[str, str], dict[str, str]]
) -> dict[str, Any]:
    pairs: list[tuple[str, str]] = []
    disagreements = []
    for label_row in labels:
        label = (label_row.get(column) or "").strip()
        found = survey.get(_key(label_row))
        if not label or found is None:
            continue
        predicted = found.get(column, "")
        pairs.append((label, predicted))
        if label != predicted:
            paper, artefact = _key(label_row)
            disagreements.append(
                {"paper": paper, "artefact": artefact, "label": label, "survey": predicted}
            )
    confusion: dict[str, dict[str, int]] = {}
    for label, predicted in pairs:
        confusion.setdefault(label, {}).setdefault(predicted, 0)
        confusion[label][predicted] += 1
    n = len(pairs)
    return {
        "n": n,
        "agreement": sum(a == b for a, b in pairs) / n if n else None,
        "kappa": kappa(pairs),
        "confusion": confusion,
        "disagreements": disagreements,
    }


def agreement(labels_path: Path, criteria_path: Path) -> dict[str, Any]:
    """Agreement, criterion by criterion, between a labels file and a criteria file."""
    labels = _read(labels_path)
    survey = {_key(row): row for row in _read(criteria_path)}
    coded = [c for c in (labels[0].keys() if labels else ()) if c in COLUMNS and c not in KEYS]
    return {
        "criteria": {column: _criterion(column, labels, survey) for column in coded},
        "unmatched": sorted({_key(row) for row in labels if _key(row) not in survey}),
    }
