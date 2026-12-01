"""LoC's format descriptions read from their XML, as the records this library keeps.

The Library of Congress publishes each format description (FDD) as XML against its schema
(https://www.loc.gov/preservation/digital/formats/schemas/fdd/v1/fdd-v1-2.xsd), and all of them in
one zip. A record keeps what identifies a format (name, status, date, PRONOM identifiers, media
types, extensions) and the text of its eight sustainability factors, with the markup taken out;
the quality and functionality factors, notes and references are left out. The same XML always
gives the same record.
"""

from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree
from xml.parsers import expat

from dd_format_sustainability.fdd import FACTORS

FDD = "{http://www.loc.gov/preservation/digital/formats/schemas/fdd/v1}"
PAGE_URL = "https://www.loc.gov/preservation/digital/formats/fdd/{fdd_id}.shtml"
# No description is near this size; a member that is may be a decompression bomb.
MAX_MEMBER = 4 * 1024 * 1024
MEMBER = re.compile(r"(?:^|/)(fdd\d{6})\.xml$")
PUID = re.compile(r"^(?:x-)?fmt/\d+$")
# Markup that starts a new paragraph in LoC's text.
BLOCKS = frozenset({"p", "ul", "ol", "li", "div", "table", "tr", "h1", "h2", "h3", "h4", "br"})


class UnsafeXmlError(Exception):
    """A description declares a document type: refused, as it could expand entities."""


def _refuse(*_: object) -> None:
    raise UnsafeXmlError("a format description declares a document type")


def _name(expat_name: str) -> str:
    """Expat's `uri}local` as ElementTree's `{uri}local`."""
    return "{" + expat_name if "}" in expat_name else expat_name


def parse(xml: bytes) -> ElementTree.Element:
    """The description's root element. A document type declaration, and with it any entity, is
    refused when the parser reaches it, before anything it declares is read."""
    builder = ElementTree.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartDoctypeDeclHandler = _refuse
    parser.EntityDeclHandler = _refuse
    parser.StartElementHandler = lambda name, attrs: builder.start(
        _name(name), {_name(k): v for k, v in attrs.items()}
    )
    parser.EndElementHandler = lambda name: builder.end(_name(name))
    parser.CharacterDataHandler = builder.data
    parser.Parse(xml, True)  # noqa: FBT003 (expat takes isfinal by position only)
    return builder.close()


def _squash(text: str) -> str:
    return " ".join(text.split())


def _paragraphs(element: ElementTree.Element) -> list[str]:
    """The element's text as paragraphs: each block of markup starts one, inline markup does not."""
    paragraphs: list[str] = []
    current: list[str] = [element.text or ""]
    for child in element:
        if child.tag in BLOCKS:
            paragraphs.append(_squash("".join(current)))
            prefix = "- " if child.tag == "li" else ""
            if child.tag in {"ul", "ol"} or any(c.tag in BLOCKS for c in child):
                paragraphs += _paragraphs(child)
            else:
                paragraphs.append(prefix + _squash("".join(child.itertext())))
            current = [child.tail or ""]
        else:
            current += ["".join(child.itertext()), child.tail or ""]
    paragraphs.append(_squash("".join(current)))
    return [p for p in paragraphs if p and p != "-"]


def text(element: ElementTree.Element | None) -> str | None:
    """Plain text with LoC's markup taken out, paragraphs separated by a blank line; None if
    empty."""
    if element is None:
        return None
    return "\n\n".join(_paragraphs(element)) or None


def _values(group: ElementTree.Element, path: str) -> list[str]:
    return [_squash("".join(v.itertext())) for v in group.iterfind(f"{path}//{FDD}sigValue")]


def _signifiers(root: ElementTree.Element) -> tuple[list[str], list[str], list[str]]:
    """The PRONOM identifiers, media types and extensions the description lists. An identifier
    LoC gives only as a note ("See note.") is not one."""
    puids: set[str] = set()
    media_types: set[str] = set()
    extensions: set[str] = set()
    for group in root.iterfind(f"{FDD}fileTypeSignifiers/{FDD}signifiersGroup"):
        extensions |= {e.lower().lstrip(".") for e in _values(group, f"{FDD}filenameExtension")}
        media_types |= {m.lower() for m in _values(group, f"{FDD}internetMediaType")}
        for other in group.iterfind(f"{FDD}other"):
            if _squash(other.findtext(f"{FDD}tag") or "").lower() == "pronom puid":
                puids |= {p for p in _values(other, ".") if PUID.match(p)}
    return (
        sorted(puids),
        sorted(m for m in media_types if "/" in m),
        sorted(e for e in extensions if e),
    )


def record(xml: bytes) -> dict[str, object]:
    """One FDD's XML as a dd_format_sustainability record."""
    root = parse(xml)
    fdd_id = root.attrib["id"]
    about = root.find(f"{FDD}identificationAndDescription")
    factors = root.find(f"{FDD}sustainabilityFactors")
    dates = [
        _squash(d.text or "") for d in root.iterfind(f"{FDD}properties/{FDD}updates/{FDD}date")
    ]
    puids, media_types, extensions = _signifiers(root)
    return {
        "fdd_id": fdd_id,
        "name": _squash(root.attrib.get("titleName", "")),
        "short_name": _squash(root.attrib.get("shortName", "")) or None,
        "short_description": text(None if about is None else about.find(f"{FDD}shortDescription")),
        "status": _squash(root.findtext(f"{FDD}properties/{FDD}draftStatus") or "") or None,
        "updated": max((d for d in dates if d), default=None),
        "url": PAGE_URL.format(fdd_id=fdd_id),
        "puids": puids,
        "media_types": media_types,
        "extensions": extensions,
        "factors": {
            f: text(None if factors is None else factors.find(f"{FDD}{f}")) for f in FACTORS
        },
    }


def records(archive: zipfile.ZipFile) -> list[dict[str, object]]:
    """Every description in the zip, in identifier order. A member larger than any description
    could be is refused rather than read."""
    found = []
    for info in sorted(archive.infolist(), key=lambda i: i.filename):
        if not MEMBER.search(info.filename):
            continue
        if info.file_size > MAX_MEMBER:
            raise UnsafeXmlError(
                f"{info.filename} is {info.file_size} bytes, more than a description"
            )
        found.append(record(archive.read(info)))
    return sorted(found, key=lambda r: str(r["fdd_id"]))
