"""The checks, each a fixed rule over an artefact folder's file names and contents.

Each check answers `met`, `not_met` or `not_applicable`, with evidence: the relative paths (and,
for a line of code, its line number) that the answer rests on. A check never quotes a file's
content, so a report can be shared without sharing the artefact. No check judges whether what it
found is adequate (README.md, "What it does not do").
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from fnmatch import fnmatch
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from dd_artefact_checks.walk import Folder, extension

type Status = Literal["met", "not_met", "not_applicable"]
type Evidence = dict[str, Any]

# Files at most this size are read for SPDX tags and absolute paths; larger ones are skipped.
MAX_READ_BYTES = 1_000_000
# A file is read as text unless its first block holds a NUL byte, as git and grep decide.
SNIFF_BYTES = 8192

README = ("readme*", "read_me*", "read me*")
# "readme" as a word of its own later in a name (`Survey_ReadMe.txt`, `DataReadMe.md`), not as
# letters inside another word (`spreadmetrics.csv`).
README_WITHIN = re.compile(
    r"(?:(?<![A-Za-z])|(?<=[a-z])(?=R))[Rr][Ee][Aa][Dd][ _-]?[Mm][Ee](?![a-z])"
)
LICENCE = ("licen[cs]e*", "copying*", "unlicen[cs]e*")
CITATION = ("citation.cff", "codemeta.json", ".zenodo.json")
DEPENDENCY_MANIFESTS = (
    "requirements*.txt", "pyproject.toml", "setup.py", "setup.cfg", "pipfile",
    "environment.yml", "environment.yaml", "conda*.yml", "description", "install.r",
    "renv.lock", "package.json", "project.toml", "cargo.toml", "go.mod", "pom.xml",
    "build.gradle", "build.gradle.kts", "cmakelists.txt", "makefile", "*.cabal",
    "manifest.toml", "*.nimble", "gemfile", "composer.json",
)  # fmt: skip
ENVIRONMENT_FILES = (
    "dockerfile", "*.dockerfile", "containerfile", "docker-compose.y*ml", "compose.y*ml",
    "singularity*", "apptainer*", "*.def", "environment.yml", "environment.yaml",
    "flake.nix", "shell.nix", "default.nix", "guix.scm", "uv.lock", "poetry.lock",
    "pipfile.lock", "conda-lock.y*ml", "renv.lock", "package-lock.json", "yarn.lock",
    "pnpm-lock.yaml", "manifest.toml", "cargo.lock", "go.sum", "gemfile.lock",
)  # fmt: skip
ENVIRONMENT_DIRECTORIES = frozenset({".devcontainer", "binder", ".binder"})
# Formats that need proprietary software to read, by extension, whatever their content.
PROPRIETARY_EXTENSIONS = frozenset(
    {"doc", "docx", "xls", "xlsx", "xlsm", "ppt", "pptx", "sav", "zsav", "dta", "sas7bdat",
     "mat", "mdb", "accdb", "mlx", "opju", "opj", "pzfx", "jmp"}
)  # fmt: skip
# Open formats that are not text, by extension, whatever their first bytes hold.
BINARY_EXTENSIONS = frozenset({"pdf"})

SPDX_TAG = re.compile(r"SPDX-License-Identifier:\s*([A-Za-z0-9.+\-() ]+?)\s*(?:\*/|-->|$)", re.M)
# A string literal that starts with a path on one person's computer.
ABSOLUTE_PATH = re.compile(
    r"""["'](?:/home/|/Users/|/mnt/|/media/|/Volumes/|/scratch/|/gpfs/|/lustre/|/nobackup/"""
    r"""|~/|[A-Za-z]:(?:\\|/))"""
)

LIMITATIONS = (
    "Each check is a rule over file names and contents. It says whether something is present, "
    "never whether it is adequate or correct.",
    "A licence file's text is not identified; an SPDX-License-Identifier line is reported as "
    "written.",
    f"Files over {MAX_READ_BYTES:,} bytes are not read for SPDX lines or absolute paths.",
    "A notebook's line numbers are those of the file as stored (JSON for .ipynb).",
)


def version_of_tool() -> str:
    try:
        return version("data-director-artefact-checks")
    except PackageNotFoundError:  # run from a copy of the source
        return "unknown"


def result(check: str, status: Status, evidence: Iterable[Evidence] = ()) -> dict[str, Any]:
    return {"check": check, "status": status, "evidence": list(evidence)}


def _named(paths: Iterable[PurePosixPath], patterns: tuple[str, ...]) -> list[Evidence]:
    return [{"path": str(p)} for p in paths if any(fnmatch(p.name.lower(), g) for g in patterns)]


def _present(check: str, evidence: list[Evidence]) -> dict[str, Any]:
    return result(check, "met" if evidence else "not_met", evidence)


def _text(path: Path) -> str | None:
    """The file's text, or None if it is too large or not text."""
    if path.stat().st_size > MAX_READ_BYTES:
        return None
    data = path.read_bytes()
    if b"\0" in data[:SNIFF_BYTES]:
        return None
    return data.decode("utf-8", errors="replace")


def readme(folder: Folder) -> dict[str, Any]:
    """A README at the top of the folder (TADA, SORTEE; UKRI: supporting documentation)."""
    found = _named(folder.top_level(), README) or [
        {"path": str(p), "reason": "name_contains_readme"}
        for p in folder.top_level()
        if README_WITHIN.search(p.name)
    ]
    return _present("readme", found)


def licence(folder: Folder) -> dict[str, Any]:
    """A licence at the top of the folder: a licence file, or an SPDX-License-Identifier line in
    a top-level file (UKRI, FAIR R1.1, TADA, SORTEE: a clear licence)."""
    found = _named(folder.top_level(), LICENCE)
    for path in folder.top_level():
        text = _text(folder.path(path))
        for spdx_id in SPDX_TAG.findall(text or ""):
            found.append({"path": str(path), "spdx_id": spdx_id.strip()})
    return _present("licence", found)


def citation(folder: Folder) -> dict[str, Any]:
    """Citation metadata at the top of the folder (CITATION.cff, CodeMeta or Zenodo's), where an
    artefact can name the paper it belongs to (TADA: links to the manuscript)."""
    return _present("citation", _named(folder.top_level(), CITATION))


def _needs_code(check: str, folder: Folder, rule: Callable[[], list[Evidence]]) -> dict[str, Any]:
    if not folder.code() and not folder.notebooks():
        return result(check, "not_applicable")
    return _present(check, rule())


def dependencies(folder: Folder) -> dict[str, Any]:
    """A file naming the code's dependencies, anywhere in the folder (TADA: dependencies)."""
    return _needs_code("dependencies", folder, lambda: _named(folder.files, DEPENDENCY_MANIFESTS))


def environment(folder: Folder) -> dict[str, Any]:
    """A described computational environment: a container, a lock file with exact versions, or
    an environment directory such as .devcontainer (TADA: software versions, environments)."""

    def found() -> list[Evidence]:
        dirs = sorted(ENVIRONMENT_DIRECTORIES & folder.top_directories)
        return [{"path": d} for d in dirs] + _named(folder.files, ENVIRONMENT_FILES)

    return _needs_code("environment", folder, found)


def relative_paths(folder: Folder) -> dict[str, Any]:
    """No string literal in code or notebooks that starts with a path on one person's computer,
    such as /home/…, /Users/… or C:\\… (TADA: relative file paths)."""
    scanned = folder.code() + folder.notebooks()
    if not scanned:
        return result("relative_paths", "not_applicable")
    found: list[Evidence] = []
    for path in sorted(scanned):
        text = _text(folder.path(path))
        for number, line in enumerate((text or "").splitlines(), start=1):
            if ABSOLUTE_PATH.search(line):
                found.append({"path": str(path), "line": number})
    return result("relative_paths", "not_met" if found else "met", found)


def text_formats(folder: Folder) -> dict[str, Any]:
    """Every file readable as text, in no format that needs proprietary software (TADA: files
    can be opened in a text editor; UKRI: non-proprietary formats where possible)."""
    if not folder.files:
        return result("text_formats", "not_applicable")
    found: list[Evidence] = []
    for path in folder.files:
        if extension(path) in PROPRIETARY_EXTENSIONS:
            found.append({"path": str(path), "reason": "proprietary_format"})
            continue
        if extension(path) in BINARY_EXTENSIONS:
            found.append({"path": str(path), "reason": "binary"})
            continue
        with folder.path(path).open("rb") as stream:
            if b"\0" in stream.read(SNIFF_BYTES):
                found.append({"path": str(path), "reason": "binary"})
    return result("text_formats", "not_met" if found else "met", found)


CODE_CHECKS = (readme, licence, citation, dependencies, environment, relative_paths, text_formats)
