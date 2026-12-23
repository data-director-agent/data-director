"""Seeded defects: a known-good folder broken in one named way, to show that a check catches it.

Each defect is named for what it removes or adds, and maps to the one check it must turn to
`not_met` (and, in `OVERLAPS`, any other check that must catch it too). Seeding every defect into
a folder that meets every check, and checking that exactly those checks change, tests the checks
the way a study's instrument should be tested: against known answers (docs/specs/evaluation.md,
"seeded defects").
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import Path

from dd_artefact_checks.checks import (
    CITATION,
    DEPENDENCY_MANIFESTS,
    ENVIRONMENT_DIRECTORIES,
    ENVIRONMENT_FILES,
    LICENCE,
    README,
    README_WITHIN,
)
from dd_artefact_checks.dictionary import DICTIONARY_NAMES


def _remove_named(folder: Path, patterns: tuple[str, ...], *, top_only: bool) -> None:
    found = folder.iterdir() if top_only else folder.rglob("*")
    for path in list(found):
        if path.is_file() and any(fnmatch(path.name.lower(), p) for p in patterns):
            path.unlink()


def _no_readme(folder: Path) -> None:
    _remove_named(folder, README, top_only=True)
    for path in list(folder.iterdir()):  # a README may also be named within a longer name
        if path.is_file() and README_WITHIN.search(path.name):
            path.unlink()


def _no_licence(folder: Path) -> None:
    _remove_named(folder, LICENCE, top_only=True)
    for path in folder.iterdir():  # an SPDX line in a top-level file also counts as a licence
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            if "SPDX-License-Identifier" in text:
                kept = [ln for ln in text.splitlines() if "SPDX-License-Identifier" not in ln]
                path.write_text("\n".join(kept) + "\n", encoding="utf-8")


def _no_environment(folder: Path) -> None:
    _remove_named(folder, ENVIRONMENT_FILES, top_only=False)
    for name in ENVIRONMENT_DIRECTORIES:
        if (folder / name).is_dir():
            shutil.rmtree(folder / name)


def _absolute_path(folder: Path) -> None:
    (folder / "seeded_absolute_path.py").write_text(
        'DATA = "/home/someone/project/data.csv"\n', encoding="utf-8"
    )


def _proprietary_file(folder: Path) -> None:
    (folder / "seeded_results.xlsx").write_bytes(b"PK\x03\x04seeded")


def _tables(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in {".csv", ".tsv", ".tab"})


def _malformed_table(folder: Path) -> None:
    """A row wider than the header, in every table."""
    for table in _tables(folder):
        width = len(table.read_text(encoding="utf-8").splitlines()[0].split(","))
        with table.open("a", encoding="utf-8") as stream:
            stream.write(",".join(["1"] * (width + 1)) + "\n")


def _no_units(folder: Path) -> None:
    """Every unit written in a column's name taken out of it: `mass (kg)` becomes `mass`."""
    import re

    for table in _tables(folder):
        lines = table.read_text(encoding="utf-8").splitlines(keepends=True)
        lines[0] = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", lines[0])
        table.write_text("".join(lines), encoding="utf-8")


DEFECTS: dict[str, tuple[str, Callable[[Path], None]]] = {
    "no_readme": ("readme", _no_readme),
    "no_licence": ("licence", _no_licence),
    "no_citation": ("citation", lambda f: _remove_named(f, CITATION, top_only=True)),
    "no_dependencies": (
        "dependencies",
        lambda f: _remove_named(f, DEPENDENCY_MANIFESTS, top_only=False),
    ),
    "no_environment": ("environment", _no_environment),
    "absolute_path": ("relative_paths", _absolute_path),
    "proprietary_file": ("text_formats", _proprietary_file),
    "no_data_dictionary": (
        "data_dictionary",
        lambda f: _remove_named(f, DICTIONARY_NAMES, top_only=False),
    ),
    "malformed_table": ("tables_well_formed", _malformed_table),
    "no_units": ("units", _no_units),
}
"""Each defect: the check it must turn to `not_met`, and how it is applied to a folder."""

OVERLAPS: dict[str, frozenset[str]] = {
    # A proprietary format is neither text nor open, so both checks catch it.
    "proprietary_file": frozenset({"file_formats"}),
}
"""The other checks a defect must turn to `not_met`, where two checks rightly catch it."""


def seed(good: Path, defect: str, into: Path) -> Path:
    """A copy of `good` at `into` (which must not exist), with `defect` applied."""
    if defect not in DEFECTS:
        raise KeyError(f"no such defect: {defect!r}; one of {', '.join(DEFECTS)}")
    shutil.copytree(good, into, symlinks=True)
    DEFECTS[defect][1](into)
    return into
