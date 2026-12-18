"""Whether a file format is open and structured, by its PRONOM identifier (`openness.json`).

PRONOM names a format but says nothing about whether it is open or holds structured data, so
this table does, for the formats research data most often come in. A format not in the table is
not judged: the check that uses it neither passes nor fails a file in that format.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from importlib.resources import files


@dataclass(frozen=True)
class Openness:
    name: str
    open: bool
    """Its specification is published and it can be read without proprietary software."""
    structured: bool
    """It holds machine-readable data, such as a table or an array, not a document or image."""


@cache
def table() -> dict[str, Openness]:
    """Each PUID the table names, with what it says about that format."""
    text = (files("dd_artefact_checks") / "openness.json").read_text(encoding="utf-8")
    by_puid: dict[str, Openness] = {}
    for entry in json.loads(text)["formats"]:
        judged = Openness(entry["name"], entry["open"], entry["structured"])
        for puid in entry["puids"]:
            if puid in by_puid:
                raise ValueError(f"openness.json names {puid} twice")
            by_puid[puid] = judged
    return by_puid


def judge(puids: Iterable[str]) -> tuple[str, Openness] | None:
    """The first of `puids` the table names, with its judgement; None if it names none."""
    known = table()
    for puid in puids:
        if puid in known:
            return puid, known[puid]
    return None
