"""A paper's availability statements, found in its JATS full text.

JATS gives no single place for them, so each of these is read, in document order:

- `<sec sec-type="…">`, `<notes notes-type="…">` and `<fn fn-type="…">` whose type names
  availability (`data-availability`, `code-availability`, `data-availability-statement`, …);
- `<custom-meta>` whose `<meta-name>` is such a title, with its `<meta-value>`;
- any `<sec>`, `<notes>`, `<fn>` or `<app>` whose `<title>` is such a title ("Data availability",
  "Availability of data and materials", "Code availability", "Data sharing statement", …).

An element inside one already read is not read again. The XML is parsed with entities, DTDs and
network access turned off: a paper's markup is someone else's file.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from lxml import etree

from dd_availability_statements.access import Classification, classify
from dd_availability_statements.identifiers import (
    Identifier,
    bare_doi,
    identifier_from_link,
    identifiers_in_text,
    unique,
)

type Kind = Literal["data", "code", "combined"]

XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
# A type attribute or title that names availability: "data-availability", "Data and code
# availability", "Availability of data and materials", "Data sharing statement", "Data access".
AVAILABILITY = re.compile(r"availab|accessib|sharing|\baccess\b", re.IGNORECASE)
SUBJECT = re.compile(r"\b(data|datasets?|code|software|materials?|resources?)\b", re.IGNORECASE)
CODE = re.compile(r"\b(code|software)\b", re.IGNORECASE)
DATA = re.compile(r"\b(data|datasets?|materials?)\b", re.IGNORECASE)
TYPED = ("sec", "notes", "fn")
TITLED = ("sec", "notes", "fn", "app", "fn-group")


@dataclass(frozen=True)
class Statement:
    kind: Kind
    source: str
    """Where it was found, such as `sec[@sec-type='data-availability']` or `sec[title]`."""
    title: str | None
    text: str
    identifiers: list[Identifier] = field(default_factory=list)
    classification: Classification | None = None
    also_at: list[str] = field(default_factory=list)
    """Other places the same text was found: Europe PMC, for one, appends a copy of a
    publisher's statement, and PLOS gives it both as metadata and as a note."""

    def document(self) -> dict[str, Any]:
        c = self.classification
        return {
            "kind": self.kind,
            "source": self.source,
            "title": self.title,
            "text": self.text,
            "identifiers": [i.document() for i in self.identifiers],
            "access": c.access if c else "unclear",
            "access_classes": list(c.classes) if c else [],
            "rules": list(c.rules) if c else [],
            "restriction_reasons": list(c.reasons) if c else [],
            "restriction_justified": c.justified if c else None,
            "also_at": list(self.also_at),
        }


class NotJatsError(ValueError):
    """The input cannot be read as XML."""


def _parser() -> Any:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
    )


def _local(tag: Any) -> str:
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def _normal(text: str) -> str:
    return " ".join(text.split())


def _names_availability(text: str | None) -> bool:
    words = (text or "").replace("-", " ").replace("_", " ")
    return bool(AVAILABILITY.search(words) and SUBJECT.search(words))


def _kind(*labels: str | None) -> Kind:
    text = " ".join(label.replace("-", " ") for label in labels if label)
    code, data = bool(CODE.search(text)), bool(DATA.search(text))
    if code and data:
        return "combined"
    return "code" if code else "data"


def _title(element: Any) -> Any | None:
    for child in element:
        if _local(child.tag) in ("title", "label"):
            return child
    return None


def _candidates(root: Any) -> Iterator[tuple[Any, str, str | None, str | None]]:
    """Each element that may hold a statement: (element, source, type, title)."""
    for element in root.iter():
        name = _local(element.tag)
        if name == "custom-meta":
            meta = {_local(c.tag): _normal("".join(c.itertext())) for c in element}
            if _names_availability(meta.get("meta-name")):
                yield element, "custom-meta", None, meta.get("meta-name")
            continue
        if name not in TITLED:
            continue
        kind = element.get(f"{name}-type") if name in TYPED else None
        title_element = _title(element)
        title = _normal("".join(title_element.itertext())) if title_element is not None else None
        if _names_availability(kind):
            yield element, f"{name}[@{name}-type='{kind}']", kind, title
        elif _names_availability(title) and len(title or "") <= 120:
            yield element, f"{name}[title]", None, title


def _text(element: Any, source: str) -> str:
    if source == "custom-meta":
        values = [c for c in element if _local(c.tag) == "meta-value"]
        return _normal(" ".join("".join(v.itertext()) for v in values))
    title = _title(element)
    parts = [
        "".join(child.itertext()) + (child.tail or "")
        for child in element
        if child is not title and isinstance(child.tag, str)
    ]
    return _normal(" ".join([element.text or "", *parts]))


def _marked_up(element: Any) -> list[Identifier]:
    found: list[Identifier] = []
    for node in element.iter():
        name = _local(node.tag)
        href = node.get(XLINK_HREF)
        if name == "ext-link":
            link_type = (node.get("ext-link-type") or "").lower()
            if href and (ident := identifier_from_link(href)):
                found.append(ident)
            elif link_type not in ("", "uri", "doi") and node.text:
                found.append(Identifier("accession", _normal(node.text), link_type))
        elif name == "uri" and (target := href or node.text):
            if ident := identifier_from_link(target.strip()):
                found.append(ident)
        elif (
            name in ("pub-id", "object-id")
            and node.get("pub-id-type", "").lower() == "doi"
            and (doi := bare_doi(node.text or ""))
        ):
            found.append(Identifier("doi", doi))
    return found


def _merged(first: Statement, kind: Kind, source: str) -> Statement:
    """`first`, also found at `source` as a `kind` statement: the same words said of data and
    of code make one statement about both."""
    both: Kind = first.kind if kind == first.kind else "combined"
    return replace(first, kind=both, also_at=[*first.also_at, source])


def parse(jats: bytes) -> Any:
    try:
        return etree.fromstring(jats, parser=_parser())
    except etree.XMLSyntaxError as exc:
        raise NotJatsError(f"not XML: {exc}") from None


def article_type(jats: bytes) -> str | None:
    """The article's JATS `article-type` (such as `research-article`, `correction` or
    `editorial`), so that a study can leave out articles that never carry a statement."""
    return parse(jats).get("article-type") or None


def statements(jats: bytes) -> list[Statement]:
    """Every availability statement in `jats`, in document order. A statement whose text repeats
    an earlier one's is not listed again: its place is added to the first one's `also_at`.
    Raises `NotJatsError` when `jats` cannot be parsed as XML: a caller's input problem, which
    the command reports as an outcome."""
    root = parse(jats)
    taken: set[Any] = set()
    found: list[Statement] = []
    for element, source, kind, title in _candidates(root):
        if any(ancestor in taken for ancestor in element.iterancestors()):
            continue
        text = _text(element, source)
        if not text:
            continue
        taken.add(element)
        repeat = next(
            (n for n, s in enumerate(found) if s.text.casefold() == text.casefold()), None
        )
        if repeat is not None:
            found[repeat] = _merged(found[repeat], _kind(kind, title), source)
            continue
        idents = unique(_marked_up(element) + identifiers_in_text(text))
        found.append(
            Statement(
                kind=_kind(kind, title),
                source=source,
                title=title,
                text=text,
                identifiers=idents,
                classification=classify(text, idents),
            )
        )
    return found
