"""Whether a dataset's formats are open and structured: from the formats identified in its files
where they were inspected (`artefacts.py`), and otherwise from the media types its metadata
declare (`formats.yaml`). The open format check (I1) and the 2-star and 3-star open data rating
both read this, so they cannot disagree."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

import yaml

FORMATS = Path(__file__).with_name("formats.yaml")

type Need = Literal["structured", "open"]


@dataclass(frozen=True)
class Kind:
    """What is known of one format: None where the table does not judge it."""

    open: bool | None
    structured: bool | None


@cache
def table(path: Path = FORMATS) -> dict[str, Kind]:
    with path.open(encoding="utf-8") as fh:
        rows = yaml.safe_load(fh)
    found: dict[str, Kind] = {}
    for row in rows:
        media_type = str(row["media_type"]).lower()
        if media_type in found:
            raise ValueError(f"{path}: {media_type} is listed twice")
        found[media_type] = Kind(bool(row["open"]), bool(row["structured"]))
    return found


def declared(media_types: Iterable[str]) -> list[Kind]:
    """The kinds of the declared media types the table judges."""
    known = table()
    return [known[t] for t in (m.strip().lower() for m in media_types) if t in known]


def open_format(kinds: Sequence[Kind], *, from_files: bool) -> bool:
    """Whether the formats meet the open format check. From files, at least one is open and
    none is judged proprietary; from declared types, at least one is open."""
    some_open = any(k.open for k in kinds)
    if from_files:
        return some_open and not any(k.open is False for k in kinds)
    return some_open


def has(kinds: Sequence[Kind], need: Need) -> bool:
    """Whether the formats meet a star's need: structured data (2 stars), or structured data in
    an open format (3 stars), such as CSV alongside a spreadsheet."""
    structured = [k for k in kinds if k.structured]
    if need == "structured":
        return bool(structured)
    return any(k.open for k in structured)
