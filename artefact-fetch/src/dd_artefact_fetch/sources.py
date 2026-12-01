"""Which host holds an artefact, read from its identifier by rule.

A Zenodo or figshare DOI names one record on that host, and a GitHub URL names a repository (and,
optionally, a branch, tag or release). Any other identifier is not supported: the caller reports
it, and never guesses where the files might be.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote

type Host = Literal["zenodo", "figshare", "github"]

_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ZENODO_DOI = re.compile(r"^10\.5281/zenodo\.(\d+)$", re.IGNORECASE)
_ZENODO_URL = re.compile(
    r"^https?://(?:www\.)?zenodo\.org/(?:records?|deposit)/(\d+)(?:[/?#].*)?$", re.IGNORECASE
)
# figshare DOIs may name a version (".v2"); the record's files are those of that version.
_FIGSHARE_DOI = re.compile(r"^10\.6084/m9\.figshare\.(\d+)(?:\.v(\d+))?$", re.IGNORECASE)
_FIGSHARE_URL = re.compile(
    r"^https?://(?:[\w-]+\.)?figshare\.com/articles/(?:[^/]+/)*?(\d+)(?:/(\d+))?/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_GITHUB_URL = re.compile(
    r"^https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?"
    r"(?:/(?:tree|releases/tag|archive/refs/tags)/([^?#]+?))?/?(?:[?#].*)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Source:
    """An artefact's place on its host: a record number, or a repository and ref."""

    host: Host
    record: str
    """Zenodo's or figshare's record number, or `owner/repo` on GitHub."""
    version: str | None = None
    """A figshare version, or a GitHub branch or tag; None for the record's own or default."""

    def describe(self) -> str:
        at = f"@{self.version}" if self.version else ""
        return f"{self.host}:{self.record}{at}"


def resolve(identifier: str) -> Source | None:
    """The host and record `identifier` names, or None when no rule here reads it."""
    text = identifier.strip()
    doi = _DOI_PREFIX.sub("", text)
    if m := _ZENODO_DOI.match(doi) or _ZENODO_URL.match(text):
        return Source("zenodo", m.group(1))
    if m := _FIGSHARE_DOI.match(doi) or _FIGSHARE_URL.match(text):
        return Source("figshare", m.group(1), m.group(2))
    if m := _GITHUB_URL.match(text):
        ref = unquote(m.group(3).rstrip("/")) if m.group(3) else None
        return Source("github", f"{m.group(1)}/{m.group(2)}", ref)
    return None
