"""DOIs, resolved by the registration agency that holds them: DataCite or Crossref.

Each agency's REST API answers for its own DOIs only, and both need no account
(https://support.datacite.org/docs/api, https://www.crossref.org/documentation/retrieve-metadata/rest-api/).
A DOI the agency does not hold is not found there; the caller may ask the other.

Both are cut to one record shape, `DoiRecord`, so a citing agent reads either the same way. The
publication year is kept as text, so no record holds an integer.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict

from dd_mcp_pid.http import Http, UnavailableError

DATACITE_API = "https://api.datacite.org/dois"
# A record names its first creators only, so a work with thousands of authors stays small.
MAX_CREATORS = 25
# A record names its first related works only: a popular article is cited by thousands.
MAX_RELATED = 100
# A record names its first subjects and formats only.
MAX_SUBJECTS = 50
MAX_FORMATS = 25
CROSSREF_API = "https://api.crossref.org/works"

# A DOI: the 10. prefix, a registrant code and any suffix without spaces.
DOI = re.compile(r"^10\.\d{4,9}/\S+$")
DOI_RESOLVER = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)

type Agency = Literal["DataCite", "Crossref"]


def bare_doi(value: str) -> str | None:
    """`value` as a bare, lower-case DOI (DOIs are case-insensitive), or None if it is not one."""
    doi = DOI_RESOLVER.sub("", value.strip()).lower()
    return doi if DOI.match(doi) else None


class RelatedIdentifier(BaseModel):
    """Another work the agency records as related to this one, such as the article a dataset
    supplements or a later version of it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    relation: str
    """As the agency names it: DataCite's relationType (such as IsSupplementTo, HasVersion) or
    Crossref's relation type (such as is-supplement-to, has-version)."""
    identifier: str
    """The related work's identifier; a DOI bare and lower-case."""
    identifier_type: str | None = None
    """Such as DOI, URL or arXiv, as the agency names the scheme."""


class DoiRecord(BaseModel):
    """What a DOI names, as its registration agency describes it, cut to what linking and assessing
    it need."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    doi: str
    """The bare DOI, lower-case: what the record is cited by."""
    agency: Agency
    title: str | None = None
    type: str | None = None
    """DataCite's resourceTypeGeneral (such as Dataset), or Crossref's type (such as
    journal-article)."""
    publisher: str | None = None
    publication_year: str | None = None
    creators: list[str] = []
    """The first `MAX_CREATORS` creators, as the agency names them."""
    url: str | None = None
    """Where the DOI resolves to, as the agency records it."""
    version: str | None = None
    """The version the record declares, as written (DataCite only)."""
    licences: list[str] = []
    """Each licence the record declares, once: an SPDX identifier where DataCite gives one,
    otherwise the licence's URI."""
    related: list[RelatedIdentifier] = []
    """The first `MAX_RELATED` related works, in the agency's order."""
    subjects: list[str] = []
    """The first `MAX_SUBJECTS` subjects or keywords, each once (DataCite only)."""
    formats: list[str] = []
    """The first `MAX_FORMATS` formats, such as media types, as written (DataCite only)."""
    creator_identifiers: list[str] = []
    """The first identifier of each creator who has one, such as an ORCID iD as a URL, in the
    order of `creators` (DataCite only)."""
    has_description: bool = False
    """Whether the record gives an abstract (DataCite only). The text is not given."""

    def document(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def _first_text(values: Any, key: str | None = None) -> str | None:
    for value in values or []:
        text = value.get(key) if key and isinstance(value, dict) else value
        if isinstance(text, str) and text.strip():
            return " ".join(text.split())
    return None


def _as_text(value: Any) -> str | None:
    return str(value) if isinstance(value, int | str) and str(value).strip() else None


def _related(relation: Any, identifier: Any, identifier_type: Any) -> RelatedIdentifier | None:
    if not (isinstance(relation, str) and relation and isinstance(identifier, str)):
        return None
    identifier = identifier.strip()
    if not identifier:
        return None
    kind = identifier_type if isinstance(identifier_type, str) and identifier_type else None
    if kind is not None and kind.lower() == "doi":
        identifier = bare_doi(identifier) or identifier
    return RelatedIdentifier(relation=relation, identifier=identifier, identifier_type=kind)


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v for v in values if v))


def _datacite_licence(rights: Any) -> str:
    if not isinstance(rights, dict):
        return ""
    scheme = str(rights.get("rightsIdentifierScheme") or "").upper()
    if scheme == "SPDX" and isinstance(rights.get("rightsIdentifier"), str):
        return str(rights["rightsIdentifier"]).strip()
    return str(rights.get("rightsUri") or "").strip()


def _texts(values: Any, key: str | None = None) -> list[str]:
    """Each non-empty text in `values`, or in each item's `key`, once, in order."""
    found = (value.get(key) if key and isinstance(value, dict) else value for value in values or [])
    return _unique([" ".join(text.split()) for text in found if isinstance(text, str)])


def _creator_identifiers(creators: Any) -> list[str]:
    found = []
    for creator in (creators or [])[:MAX_CREATORS]:
        if not isinstance(creator, dict) or not creator.get("name"):
            continue
        identifiers = _texts(creator.get("nameIdentifiers"), "nameIdentifier")
        if identifiers:
            found.append(identifiers[0])
    return found


def _has_abstract(descriptions: Any) -> bool:
    return any(
        isinstance(d, dict)
        and d.get("descriptionType") == "Abstract"
        and isinstance(d.get("description"), str)
        and d["description"].strip()
        for d in descriptions or []
    )


def _datacite_related(attrs: dict[str, Any]) -> list[RelatedIdentifier]:
    found = (
        _related(r.get("relationType"), r.get("relatedIdentifier"), r.get("relatedIdentifierType"))
        for r in attrs.get("relatedIdentifiers") or []
        if isinstance(r, dict)
    )
    return [r for r in found if r is not None][:MAX_RELATED]


def _crossref_related(msg: dict[str, Any]) -> list[RelatedIdentifier]:
    relations = msg.get("relation")
    if not isinstance(relations, dict):
        return []
    found = (
        _related(relation, item.get("id"), item.get("id-type"))
        for relation, items in relations.items()
        for item in items or []
        if isinstance(item, dict)
    )
    return [r for r in found if r is not None][:MAX_RELATED]


def _datacite_record(doi: str, attrs: dict[str, Any]) -> DoiRecord:
    publisher = attrs.get("publisher")
    if isinstance(publisher, dict):  # the API gives an object when asked with publisher=true
        publisher = publisher.get("name")
    return DoiRecord(
        doi=str(attrs.get("doi") or doi).lower(),
        agency="DataCite",
        title=_first_text(attrs.get("titles"), "title"),
        type=(attrs.get("types") or {}).get("resourceTypeGeneral") or None,
        publisher=publisher if isinstance(publisher, str) and publisher else None,
        publication_year=_as_text(attrs.get("publicationYear")),
        creators=[c["name"] for c in attrs.get("creators") or [] if c.get("name")][:MAX_CREATORS],
        url=attrs.get("url") or None,
        version=_as_text(attrs.get("version")),
        licences=_unique([_datacite_licence(r) for r in attrs.get("rightsList") or []]),
        related=_datacite_related(attrs),
        subjects=_texts(attrs.get("subjects"), "subject")[:MAX_SUBJECTS],
        formats=_texts(attrs.get("formats"))[:MAX_FORMATS],
        creator_identifiers=_creator_identifiers(attrs.get("creators")),
        has_description=_has_abstract(attrs.get("descriptions")),
    )


def _crossref_name(author: dict[str, Any]) -> str | None:
    if author.get("name"):
        return str(author["name"])
    family, given = author.get("family"), author.get("given")
    if family and given:
        return f"{family}, {given}"
    return family or given or None


def _crossref_record(doi: str, msg: dict[str, Any]) -> DoiRecord:
    parts = (msg.get("issued") or {}).get("date-parts") or [[]]
    year = parts[0][0] if parts and parts[0] else None
    return DoiRecord(
        doi=str(msg.get("DOI") or doi).lower(),
        agency="Crossref",
        title=_first_text(msg.get("title")),
        type=msg.get("type") or None,
        publisher=msg.get("publisher") or None,
        publication_year=_as_text(year),
        creators=[n for a in msg.get("author") or [] if (n := _crossref_name(a))][:MAX_CREATORS],
        url=msg.get("URL") or None,
        licences=_unique(
            [
                str(lic.get("URL") or "").strip()
                for lic in msg.get("license") or []
                if isinstance(lic, dict)
            ]
        ),
        related=_crossref_related(msg),
    )


class DataCite:
    """DataCite's REST API, for DOIs DataCite holds."""

    def __init__(self, http: Http | None = None, contact: str | None = None) -> None:
        self.http = http or Http(
            "DataCite", headers={"Accept": "application/vnd.api+json"}, contact=contact
        )

    def get(self, doi: str) -> DoiRecord | None:
        """The DOI's record, or None when DataCite holds no such DOI."""
        resp = self.http.get(f"{DATACITE_API}/{quote(doi, safe='/')}")
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise UnavailableError(f"DataCite: HTTP {resp.status_code}")
        try:
            attrs = self.http.json(resp)["data"]["attributes"]
            return _datacite_record(doi, attrs)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise UnavailableError(f"DataCite: an answer that cannot be read ({exc})") from None


class Crossref:
    """Crossref's REST API, for DOIs Crossref holds."""

    def __init__(self, http: Http | None = None, contact: str | None = None) -> None:
        self.http = http or Http("Crossref", contact=contact)

    def get(self, doi: str) -> DoiRecord | None:
        """The DOI's record, or None when Crossref holds no such DOI."""
        resp = self.http.get(f"{CROSSREF_API}/{quote(doi, safe='/')}")
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise UnavailableError(f"Crossref: HTTP {resp.status_code}")
        try:
            return _crossref_record(doi, self.http.json(resp)["message"])
        except (KeyError, TypeError, AttributeError, ValueError, IndexError) as exc:
            raise UnavailableError(f"Crossref: an answer that cannot be read ({exc})") from None
