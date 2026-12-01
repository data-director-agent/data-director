"""The files of an artefact folder, as the checks read them: relative paths, sorted, without
version-control and tool directories, and never following a symbolic link."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

# Directories that tools make and an artefact's author did not write. Any other directory whose
# name starts with a dot is skipped too, but noted, since it may hold something that matters.
TOOL_DIRECTORIES = frozenset(
    {".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv", ".ipynb_checkpoints"}
)

CODE_EXTENSIONS = frozenset(
    {
        "py", "r", "jl", "m", "sh", "bash", "zsh", "ps1", "bat", "js", "mjs", "ts", "java",
        "scala", "kt", "c", "h", "cc", "cpp", "hpp", "cxx", "f", "f90", "f95", "for", "go",
        "rs", "pl", "rb", "php", "lua", "swift", "cs", "sas", "do", "ado", "sps", "nf", "smk",
        "wdl", "cwl",
    }
)  # fmt: skip
NOTEBOOK_EXTENSIONS = frozenset({"ipynb", "rmd", "qmd"})


def extension(path: PurePosixPath) -> str:
    """The last extension, lower case and without its dot ("" for none)."""
    return path.suffix[1:].lower()


@dataclass(frozen=True)
class Folder:
    """An artefact folder's files, each as a path relative to `root`."""

    root: Path
    files: tuple[PurePosixPath, ...]
    top_directories: frozenset[str]
    """The names of the directories directly under `root`, hidden ones included."""
    skipped: tuple[str, ...] = field(default=())
    """What the walk left out, as sentences for the report's limitations."""

    def top_level(self) -> list[PurePosixPath]:
        return [f for f in self.files if len(f.parts) == 1]

    def code(self) -> list[PurePosixPath]:
        return [f for f in self.files if extension(f) in CODE_EXTENSIONS]

    def notebooks(self) -> list[PurePosixPath]:
        return [f for f in self.files if extension(f) in NOTEBOOK_EXTENSIONS]

    def path(self, relative: PurePosixPath) -> Path:
        return self.root.joinpath(*relative.parts)


def read_folder(root: Path) -> Folder:
    """Every regular file under `root`, sorted by path."""
    files: list[PurePosixPath] = []
    hidden: set[str] = set()
    links = 0
    top = frozenset(e.name for e in root.iterdir() if e.is_dir() and not e.is_symlink())
    for directory, subdirectories, names in os.walk(root, followlinks=False):
        here = PurePosixPath(Path(directory).relative_to(root).as_posix())
        kept = []
        for name in sorted(subdirectories):
            if name in TOOL_DIRECTORIES:
                continue
            if name.startswith("."):
                hidden.add(str(here / name) if here.parts else name)
                continue
            kept.append(name)
        subdirectories[:] = kept
        for name in names:
            full = Path(directory) / name
            if full.is_symlink():
                links += 1
            elif full.is_file():
                files.append(here / name if here.parts else PurePosixPath(name))
    return Folder(root, tuple(sorted(files)), top, _skipped(hidden, links))


def _skipped(hidden: set[str], links: int) -> tuple[str, ...]:
    notes = [
        "Version-control and tool directories (such as .git, __pycache__ and node_modules) "
        "are not read."
    ]
    if hidden:
        notes.append(f"Hidden directories are not read: {', '.join(sorted(hidden))}.")
    if links:
        notes.append(f"{links} symbolic link(s) are not followed or checked.")
    return tuple(notes)
