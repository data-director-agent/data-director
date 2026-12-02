"""Where a folder explains its tables' columns, and the units it gives for them.

A table's columns are explained by any of:

- a Frictionless data package (`datapackage.json`) or CSVW metadata (`*-metadata.json`,
  `*.csvw.json`) that describes the table's fields;
- a file named as a codebook, data dictionary or list of variables, in any format;
- another text file (such as a README) that names most of the table's columns.

A data dictionary that is a table with a column of variable names and a column of units also
gives each variable's unit.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import PurePosixPath
from typing import Any

from dd_artefact_checks.walk import Folder, extension

# File names that say the file describes variables, whatever its format.
DICTIONARY_NAMES = (
    "*codebook*", "*code book*", "*code_book*", "*dictionary*", "*variables*",
    "*variable_list*", "*variable list*", "*data_description*", "*schema*.json",
)  # fmt: skip
PACKAGE_NAMES = ("datapackage.json", "*-metadata.json", "*.csvw.json", "csv-metadata.json")
# Text files read for column names.
TEXT_EXTENSIONS = frozenset(
    {"md", "txt", "rst", "html", "htm", "csv", "tsv", "json", "yaml", "yml", "xml", ""}
)
# A text file explains a table if it names at least this share of the table's columns.
COVERAGE = 0.8
# Files over this size are not read for column names or units.
MAX_READ_BYTES = 1_000_000
VARIABLE_HEADER = re.compile(r"^(variable|column|field|attribute)?\s*(name|label)?$", re.I)
UNIT_HEADER = re.compile(r"^units?(\s+of\s+measure(ment)?)?$", re.I)


@dataclass(frozen=True)
class Dictionaries:
    """What explains each table, and the units the folder's dictionaries give."""

    explained_by: dict[PurePosixPath, PurePosixPath] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=dict)
    """A unit as written, by variable name in lower case."""


def find(folder: Folder, tables: dict[PurePosixPath, list[str]]) -> Dictionaries:
    """What explains each of `tables` (columns by table path), and the units given."""
    explained: dict[PurePosixPath, PurePosixPath] = {}
    units: dict[str, str] = {}
    for path in folder.files:
        if _named(path, PACKAGE_NAMES):
            described, given = _described_in_package(folder, path, tables)
            for table in described:
                explained.setdefault(table, path)
            units.update(given)
    for path in folder.files:
        if is_dictionary(path):
            for table in tables:
                explained.setdefault(table, path)
            units.update(_units(folder, path))
    for path in folder.files:
        if extension(path) not in TEXT_EXTENSIONS or path in tables:
            continue
        unexplained = {t: c for t, c in tables.items() if t not in explained}
        if not unexplained:
            break
        text = _read(folder, path)
        for table in _named_columns(text, unexplained) if text else []:
            explained[table] = path
    return Dictionaries(explained, units)


def is_dictionary(path: PurePosixPath) -> bool:
    """Whether the file is named as a codebook, data dictionary or list of variables."""
    return _named(path, DICTIONARY_NAMES)


def _named(path: PurePosixPath, patterns: Iterable[str]) -> bool:
    return any(fnmatch(path.name.lower(), p) for p in patterns)


def _read(folder: Folder, path: PurePosixPath) -> str | None:
    full = folder.path(path)
    if full.stat().st_size > MAX_READ_BYTES:
        return None
    data = full.read_bytes()
    return None if b"\0" in data[:8192] else data.decode("utf-8", errors="replace")


def _named_columns(text: str, tables: dict[PurePosixPath, list[str]]) -> list[PurePosixPath]:
    """The tables most of whose columns `text` names, each as a whole word, ignoring case."""
    lowered = text.lower()
    found = []
    for table, columns in tables.items():
        if not columns:
            continue
        named = sum(1 for c in columns if _mentions(lowered, c.lower()))
        if named / len(columns) >= COVERAGE:
            found.append(table)
    return found


def _mentions(text: str, name: str) -> bool:
    return bool(name) and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


def _package_entries(folder: Folder, path: PurePosixPath) -> list[dict[str, Any]]:
    """A data package's resources, or a CSVW file's tables (or the file itself, for one table)."""
    text = _read(folder, path)
    try:
        document = json.loads(text) if text else None
    except json.JSONDecodeError:
        return []
    if not isinstance(document, dict):
        return []
    entries = document.get("resources") or document.get("tables") or [document]
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def _fields(entry: dict[str, Any]) -> list[dict[str, Any]]:
    schema = entry.get("schema") or entry.get("tableSchema")
    if not isinstance(schema, dict):
        return []
    fields = schema.get("fields") or schema.get("columns") or []
    return [f for f in fields if isinstance(f, dict)] if isinstance(fields, list) else []


def _described_in_package(
    folder: Folder, path: PurePosixPath, tables: dict[PurePosixPath, list[str]]
) -> tuple[list[PurePosixPath], dict[str, str]]:
    """The tables a data package or CSVW file describes with at least one field, and the units
    its fields give (a field's `unit`, a common extension of Table Schema)."""
    described: list[PurePosixPath] = []
    units: dict[str, str] = {}
    for entry in _package_entries(folder, path):
        target = entry.get("path") or entry.get("url")
        fields = _fields(entry)
        resolved = _resolve(path.parent, target) if isinstance(target, str) else None
        if fields and resolved in tables:
            described.append(resolved)
        for f in fields:
            if isinstance(f.get("name"), str) and isinstance(f.get("unit"), str):
                units[f["name"].lower()] = f["unit"]
    return described, units


def _resolve(base: PurePosixPath, target: str) -> PurePosixPath | None:
    parts: list[str] = list(base.parts)
    for part in PurePosixPath(target).parts:
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in (".", "/"):
            parts.append(part)
    return PurePosixPath(*parts) if parts else None


def _units(folder: Folder, path: PurePosixPath) -> dict[str, str]:
    """Each variable's unit, from a dictionary that is a table with a units column."""
    delimiter = {"csv": ",", "tsv": "\t", "tab": "\t"}.get(extension(path))
    text = _read(folder, path) if delimiter else None
    if not text:
        return {}
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter or ","))
    if not rows:
        return {}
    header = [h.strip() for h in rows[0]]
    names = [i for i, h in enumerate(header) if h and VARIABLE_HEADER.match(h)]
    units = [i for i, h in enumerate(header) if UNIT_HEADER.match(h)]
    if not names or not units:
        return {}
    found: dict[str, str] = {}
    for row in rows[1:]:
        if len(row) > max(names[0], units[0]) and row[names[0]].strip() and row[units[0]].strip():
            found[row[names[0]].strip().lower()] = row[units[0]].strip()
    return found
