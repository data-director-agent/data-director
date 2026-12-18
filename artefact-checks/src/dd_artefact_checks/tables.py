"""A delimited table read with Frictionless: its fields, its structural errors and its cells'
missing-value markers. The one module that imports Frictionless.

Only CSV and TSV files are read. Frictionless infers each field's type from a sample of rows, so
a type is a guess that later rows may contradict; the rows validated are capped too.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from dd_artefact_checks.walk import extension

TABLE_EXTENSIONS = {"csv": ",", "tsv": "\t", "tab": "\t"}
# Rows sampled to infer types and look for missing-value markers.
SAMPLE_ROWS = 1000
# Rows validated, and errors kept, per table.
VALIDATE_ROWS = 10_000
MAX_ERRORS = 20
# Cells read as missing when types are inferred, so that a numeric column with gaps written `NA`
# is not typed as a string. Frictionless's own default is the empty cell alone.
MISSING_VALUES = ("", "NA", "N/A", "NaN", "null")
# Spellings of "no value". A column that uses more than one of them is ambiguous to a reader.
MISSING_MARKERS = frozenset(
    {*MISSING_VALUES, "n/a", "na", "nan", "NULL", "None", ".", "-", "-999", "-9999"}
)
NUMERIC_TYPES = frozenset({"integer", "number"})


@dataclass(frozen=True)
class Table:
    path: PurePosixPath
    fields: tuple[tuple[str, str], ...]
    """Each column's name and inferred Table Schema type, in order."""
    errors: tuple[dict[str, Any], ...] = ()
    """Each structural error, as evidence: path, Frictionless's error type and, where it has
    them, the row and column."""
    mixed_missing: tuple[str, ...] = field(default=())
    """The columns whose sampled cells use more than one missing-value marker."""

    @property
    def columns(self) -> list[str]:
        return [name for name, _ in self.fields]

    def numeric(self) -> list[str]:
        return [name for name, kind in self.fields if kind in NUMERIC_TYPES]


def is_table(path: PurePosixPath) -> bool:
    return extension(path) in TABLE_EXTENSIONS


def read_table(root: Path, relative: PurePosixPath) -> Table:
    """The table at `relative` under `root`. Frictionless is given the path relative to `root`
    as its base, so it reads nothing outside the folder."""
    from frictionless import Detector, Dialect, FrictionlessException, Resource, formats

    control = formats.CsvControl(delimiter=TABLE_EXTENSIONS[extension(relative)])

    def resource() -> Any:
        return Resource(
            path=str(relative),
            basepath=str(root),
            format="csv",
            dialect=Dialect(controls=[control]),
            detector=Detector(sample_size=SAMPLE_ROWS, field_missing_values=list(MISSING_VALUES)),
        )

    report = resource().validate(limit_rows=VALIDATE_ROWS, limit_errors=MAX_ERRORS)
    errors = tuple(_evidence(relative, e) for task in report.tasks for e in task.errors)
    described = resource()
    try:
        described.infer()
    except FrictionlessException:
        return Table(relative, (), errors or ({"path": str(relative), "error": "unreadable"},))
    fields = tuple((f.name, f.type) for f in described.schema.fields)
    headers = len(described.dialect.header_rows) if described.dialect.header else 0
    mixed = _mixed_missing([n for n, _ in fields], described.sample[headers:])
    return Table(relative, fields, errors, mixed)


def _evidence(relative: PurePosixPath, error: Any) -> dict[str, Any]:
    found: dict[str, Any] = {"path": str(relative), "error": error.type}
    if getattr(error, "row_number", None):
        found["row"] = error.row_number
    if getattr(error, "field_name", None):
        found["column"] = error.field_name
    return found


def _mixed_missing(columns: list[str], rows: list[list[Any]]) -> tuple[str, ...]:
    seen: dict[int, set[str]] = defaultdict(set)
    for row in rows:
        for index, cell in enumerate(row[: len(columns)]):
            text = "" if cell is None else str(cell).strip()
            if text in MISSING_MARKERS:
                seen[index].add(text)
    return tuple(columns[i] for i in sorted(seen) if len(seen[i]) > 1)
