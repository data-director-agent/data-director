"""Seeded defects: a known-good folder broken in one named way, to show that a check catches it.

Each defect is named for what it removes or adds, and maps to the one check it must turn to
`not_met`. Seeding every defect into a folder that meets every check, and checking that exactly
that check changes, tests the checks the way a study's instrument should be tested: against known
answers (docs/specs/evaluation.md, "seeded defects").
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
)


def _remove_named(folder: Path, patterns: tuple[str, ...], *, top_only: bool) -> None:
    found = folder.iterdir() if top_only else folder.rglob("*")
    for path in list(found):
        if path.is_file() and any(fnmatch(path.name.lower(), p) for p in patterns):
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


DEFECTS: dict[str, tuple[str, Callable[[Path], None]]] = {
    "no_readme": ("readme", lambda f: _remove_named(f, README, top_only=True)),
    "no_licence": ("licence", _no_licence),
    "no_citation": ("citation", lambda f: _remove_named(f, CITATION, top_only=True)),
    "no_dependencies": (
        "dependencies",
        lambda f: _remove_named(f, DEPENDENCY_MANIFESTS, top_only=False),
    ),
    "no_environment": ("environment", _no_environment),
    "absolute_path": ("relative_paths", _absolute_path),
    "proprietary_file": ("text_formats", _proprietary_file),
}
"""Each defect: the check it must turn to `not_met`, and how it is applied to a folder."""


def seed(good: Path, defect: str, into: Path) -> Path:
    """A copy of `good` at `into` (which must not exist), with `defect` applied."""
    if defect not in DEFECTS:
        raise KeyError(f"no such defect: {defect!r}; one of {', '.join(DEFECTS)}")
    shutil.copytree(good, into, symlinks=True)
    DEFECTS[defect][1](into)
    return into
