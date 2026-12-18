"""The data checks: a data dictionary, well-formed tables, units, and each file's format read
from its content. They need the `data` extra (Frictionless, dd-units, dd-formats and
dd-format-id); without it they are left out of the report and its limitations say so.

Each check answers `met`, `not_met` or `not_applicable` with evidence, as the code checks do
(`checks.py`), and quotes no cell of a table: only paths, column names, row numbers and codes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache, lru_cache
from importlib.util import find_spec
from pathlib import PurePosixPath
from typing import Any

from dd_artefact_checks.checks import Evidence, result
from dd_artefact_checks.walk import Folder

EXTRA = ("frictionless", "dd_units", "dd_formats", "dd_format_id")
# At most this many tables are read, and none larger than this.
MAX_TABLES = 50
MAX_TABLE_BYTES = 50_000_000
# At most this many files have their format identified.
MAX_IDENTIFIED = 2000
# Numeric columns that need no unit: identifiers, codes and calendar parts.
UNITLESS_NAME = re.compile(
    r"(^|[\s_\-.])(id|ids|identifier|index|idx|code|no|number|year|yr|month|day|week|rank)$",
    re.I,
)
# A unit written at the end of a column's name, in brackets: `mass (kg)`, `depth [m]`.
BRACKETED_UNIT = re.compile(r"[(\[]\s*([^()\[\]]+?)\s*[)\]]\s*$")
# A unit written after the last underscore: `mass_kg`. Only a UCUM code of two or more
# characters counts, since a one-letter suffix such as `_a` is more often a label than a unit.
SUFFIX_UNIT = re.compile(r"_([A-Za-z0-9/.\-]{2,})$")

LIMITATIONS = (
    f"Tables (CSV and TSV only) are read up to {MAX_TABLES} files of at most "
    f"{MAX_TABLE_BYTES:,} bytes each; types are inferred from a sample of rows.",
    "A data dictionary is found by name or by naming a table's columns; whether it explains "
    "them well is not judged.",
    "A unit is read from a data package, a data dictionary's units column or a column's name; a "
    "numeric identifier, code or calendar column needs none.",
    "A file's format is identified from its content against PRONOM, falling back to its "
    "extension; a format the openness table does not list is not judged.",
)


def missing() -> str | None:
    """Why the data checks cannot run here, or None if they can."""
    absent = [name for name in EXTRA if find_spec(name) is None]
    if not absent:
        return None
    return (
        f"The data checks were not run: {', '.join(absent)} is not installed. Install "
        "data-director-artefact-checks[data] to run them."
    )


@cache
def _identifier() -> tuple[Any, str | None]:
    from dd_format_id import default_identifier

    return default_identifier()


@dataclass(frozen=True)
class Survey:
    """What the data checks read from a folder, read once for all four."""

    tables: tuple[Any, ...]  # tables.Table
    skipped: tuple[str, ...]
    explained_by: dict[PurePosixPath, PurePosixPath]
    units: dict[str, str]
    formats: tuple[dict[str, Any], ...]


@lru_cache(maxsize=4)
def survey(folder: Folder) -> Survey:
    from dd_artefact_checks import dictionary
    from dd_artefact_checks.tables import is_table, read_table

    # A codebook kept as a CSV file describes the tables; it is not one of them.
    candidates = [p for p in folder.files if is_table(p) and not dictionary.is_dictionary(p)]
    readable = [p for p in candidates if folder.path(p).stat().st_size <= MAX_TABLE_BYTES]
    read = readable[:MAX_TABLES]
    skipped = [str(p) for p in candidates if p not in read]
    tables = tuple(read_table(folder.root, p) for p in read)
    found = dictionary.find(folder, {t.path: t.columns for t in tables})
    notes = (f"These tables were not read: {', '.join(skipped)}.",) if skipped else ()
    formats, unidentified = _formats(folder)
    return Survey(tables, notes + unidentified, found.explained_by, found.units, formats)


def _formats(folder: Folder) -> tuple[tuple[dict[str, Any], ...], tuple[str, ...]]:
    from dd_artefact_checks.openness import judge
    from dd_formats import lookup

    identifier, unavailable = _identifier()
    notes = [unavailable] if unavailable else []
    data_files = _data_files(folder)
    if len(data_files) > MAX_IDENTIFIED:
        notes.append(f"Only the first {MAX_IDENTIFIED} files' formats were identified.")
    described = []
    for path in data_files[:MAX_IDENTIFIED]:
        found = identifier.identify(folder.path(path))
        judged = judge(found.pronom_ids)
        puid = judged[0] if judged else (found.pronom_ids[0] if found.pronom_ids else None)
        record = lookup(puid) if puid else None
        described.append(
            {
                "path": str(path),
                "puid": puid,
                "format_name": record.name if record else None,
                "method": found.method,
                "media_type": found.media_type,
                "open": judged[1].open if judged else None,
                "structured": judged[1].structured if judged else None,
            }
        )
    return tuple(described), tuple(notes)


def _data_files(folder: Folder) -> list[PurePosixPath]:
    """Every file but code and notebooks."""
    code = set(folder.code()) | set(folder.notebooks())
    return [p for p in folder.files if p not in code]


def formats(folder: Folder) -> list[dict[str, Any]]:
    """Each data file's format as identified, and whether it is open and structured (None
    where the openness table does not list it), for a caller to rate the folder by."""
    return list(survey(folder).formats)


def data_dictionary(folder: Folder) -> dict[str, Any]:
    """Each table's columns explained, by a data package, CSVW, a codebook or data dictionary,
    or a text file naming them (FAIR R1, R1.3: data are richly described; UKRI: supporting
    documentation)."""
    found = survey(folder)
    if not found.tables:
        return result("data_dictionary", "not_applicable")
    evidence: list[Evidence] = []
    for table in found.tables:
        source = found.explained_by.get(table.path)
        if source is None:
            evidence.append({"path": str(table.path), "reason": "no_dictionary"})
        else:
            evidence.append({"path": str(source), "table": str(table.path)})
    unexplained = any("reason" in e for e in evidence)
    return result("data_dictionary", "not_met" if unexplained else "met", evidence)


def tables_well_formed(folder: Folder) -> dict[str, Any]:
    """Every CSV and TSV file valid as a Frictionless table: one header row with no blank or
    duplicate names, every row as wide as the header, no blank rows, and in each column one
    spelling of a missing value (FAIR R1.3: community standards; Frictionless Table Schema)."""
    found = survey(folder)
    if not found.tables:
        return result("tables_well_formed", "not_applicable")
    evidence: list[Evidence] = []
    for table in found.tables:
        evidence.extend(table.errors)
        evidence.extend(
            {"path": str(table.path), "column": c, "error": "mixed-missing-values"}
            for c in table.mixed_missing
        )
    return result("tables_well_formed", "not_met" if evidence else "met", evidence)


def units(folder: Folder) -> dict[str, Any]:
    """Every numeric column's unit given, as something that reads as a UCUM code (FAIR R1, I2:
    a qualified reference for each measurement). Identifier, code and calendar columns are not
    asked for one."""
    from dd_units import means_no_unit, ucum_code

    found = survey(folder)
    columns = [
        (t.path, c) for t in found.tables for c in t.numeric() if not UNITLESS_NAME.search(c)
    ]
    if not columns:
        return result("units", "not_applicable")
    evidence: list[Evidence] = []
    for path, column in columns:
        written = _unit_written(column, found.units)
        if written is None:
            evidence.append({"path": str(path), "column": column, "reason": "no_unit"})
        elif means_no_unit(written):
            evidence.append({"path": str(path), "column": column, "unit_code": "1"})
        elif (code := ucum_code(written)) is not None:
            evidence.append({"path": str(path), "column": column, "unit_code": code.code})
        else:
            evidence.append({"path": str(path), "column": column, "reason": "not_ucum"})
    missed = any("reason" in e for e in evidence)
    return result("units", "not_met" if missed else "met", evidence)


def _unit_written(column: str, given: dict[str, str]) -> str | None:
    """The unit the folder gives for `column`, as written, or None."""
    from dd_units import ucum_code

    if column.lower() in given:
        return given[column.lower()]
    if bracketed := BRACKETED_UNIT.search(column):
        return bracketed.group(1)
    suffix = SUFFIX_UNIT.search(column)
    if suffix and (code := ucum_code(suffix.group(1))) is not None and code.matched_by == "code":
        return suffix.group(1)
    return None


def file_formats(folder: Folder) -> dict[str, Any]:
    """No data file in a proprietary format, as identified from its content against PRONOM
    rather than from its name (FAIR I1; 5-star open data: an open format; UKRI:
    non-proprietary formats)."""
    found = survey(folder)
    if not found.formats:
        return result("file_formats", "not_applicable")
    evidence: list[Evidence] = [
        {"path": f["path"], "puid": f["puid"], "reason": "proprietary_format"}
        for f in found.formats
        if f["open"] is False
    ]
    return result("file_formats", "not_met" if evidence else "met", evidence)


DATA_CHECKS = (data_dictionary, tables_well_formed, units, file_formats)
