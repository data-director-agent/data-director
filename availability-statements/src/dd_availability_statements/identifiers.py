"""The identifiers a statement cites: DOIs, URLs and marked-up accession numbers.

A DOI is kept bare and lower-case (DOIs are case-insensitive), whether it was written as
`10.…`, `doi:10.…` or a doi.org URL, so that it compares exactly with a DataCite or Crossref
record. A URL is kept as written, less trailing punctuation that belongs to the sentence. Each
identifier is listed once, in the order the statement gives them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote

type Kind = Literal["doi", "url", "accession"]

DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+")
URL = re.compile(r"\bhttps?://[^\s\"<>]+", re.IGNORECASE)
DOI_URL = re.compile(r"^https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/\S+)$", re.IGNORECASE)
# Punctuation that ends a sentence or closes a bracket, not the identifier.
TRAILING = ".,;:)]}'\u2019\u201d"

# Repositories, by host and by DOI prefix, so that a link to one can be told from a link to a
# lab's own website. A host ending in a dot is a prefix, for institutional data repositories
# (`researchdata.example.ac.uk`). Extend by adding an entry; nothing else reads a host's name.
REPOSITORY_HOSTS = (
    "zenodo.org", "figshare.com", "datadryad.org", "osf.io", "github.com", "gitlab.com",
    "bitbucket.org", "codeocean.com", "softwareheritage.org", "dataverse.harvard.edu",
    "dataverse.org", "ncbi.nlm.nih.gov", "ebi.ac.uk", "pangaea.de", "kaggle.com",
    "huggingface.co", "openneuro.org", "physionet.org", "data.mendeley.com", "ukdataservice.ac.uk",
    "researchdata.", "rdr.", "data.",
)  # fmt: skip
REPOSITORY_DOI_PREFIXES = (
    "10.5281/", "10.6084/", "10.5061/", "10.17605/", "10.7910/", "10.24433/", "10.17632/",
    "10.5255/", "10.15131/", "10.1594/", "10.18112/", "10.25405/", "10.15129/", "10.17863/",
)  # fmt: skip


@dataclass(frozen=True)
class Identifier:
    kind: Kind
    value: str
    scheme: str | None = None
    """For an accession number, its database as the JATS markup names it (such as `gen`)."""

    def at_repository(self) -> bool:
        """Whether it points at a known repository (REPOSITORY_HOSTS, REPOSITORY_DOI_PREFIXES).
        An accession number is held by a database, so it counts as one."""
        if self.kind == "accession":
            return True
        if self.kind == "doi":
            return self.value.startswith(REPOSITORY_DOI_PREFIXES)
        host = re.sub(r"^https?://", "", self.value.lower()).split("/", 1)[0].split(":", 1)[0]
        return any(_host_matches(host, entry) for entry in REPOSITORY_HOSTS)

    def document(self) -> dict[str, str | None]:
        return {"kind": self.kind, "value": self.value, "scheme": self.scheme}


def _host_matches(host: str, entry: str) -> bool:
    """An entry ending in a dot is a prefix (an institution's `researchdata.` site); any other is
    the host itself or a domain above it."""
    if entry.endswith("."):
        return host.startswith(entry)
    return host == entry or host.endswith(f".{entry}")


def _trim(value: str) -> str:
    return value.rstrip(TRAILING)


def bare_doi(value: str) -> str | None:
    """`value` as a bare, lower-case DOI, or None if it is not one."""
    text = _trim(unquote(value.strip()))
    if m := DOI_URL.match(text):
        text = m.group(1)
    text = re.sub(r"^doi:\s*", "", text, flags=re.IGNORECASE)
    return text.lower() if re.fullmatch(r"10\.\d{4,9}/\S+", text) else None


def identifier_from_link(href: str) -> Identifier | None:
    """A link's target as an identifier: a DOI where it is one, else a URL."""
    if doi := bare_doi(href):
        return Identifier("doi", doi)
    if URL.fullmatch(href.strip()):
        return Identifier("url", _trim(href.strip()))
    return None


def identifiers_in_text(text: str) -> list[Identifier]:
    """Every DOI and URL written in `text`, in order. A doi.org URL is read as its DOI."""
    found: list[tuple[int, Identifier]] = []
    for m in URL.finditer(text):
        if ident := identifier_from_link(m.group(0)):
            found.append((m.start(), ident))
    url_spans = [m.span() for m in URL.finditer(text)]
    for m in DOI.finditer(text):
        if any(start <= m.start() < end for start, end in url_spans):
            continue  # part of a URL already read
        if doi := bare_doi(m.group(0)):
            found.append((m.start(), Identifier("doi", doi)))
    return [ident for _, ident in sorted(found, key=lambda pair: pair[0])]


def unique(identifiers: list[Identifier]) -> list[Identifier]:
    seen: set[tuple[str, str]] = set()
    kept = []
    for ident in identifiers:
        key = (ident.kind, ident.value.lower())
        if key not in seen:
            seen.add(key)
            kept.append(ident)
    return kept
