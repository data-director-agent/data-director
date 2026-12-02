"""The format descriptions built for this installation, read from the data directory."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

# The sustainability factors, by LoC's own element names, in the order LoC gives them.
FACTORS = (
    "disclosure",
    "documentation",
    "adoption",
    "licensingAndPatents",
    "transparency",
    "selfDocumentation",
    "externalDependencies",
    "techProtection",
)
SOURCE = "Library of Congress, Sustainability of Digital Formats"
RECORDS = "fdd.jsonl.gz"
MANIFEST = "manifest.json"
ENV = "DD_FORMAT_SUSTAINABILITY_DATA"
PACKAGED = Path(__file__).with_name("data")


class PinError(Exception):
    """The records do not match their manifest, or cannot be built: a damaged or partial build,
    not a problem with what is looked up."""


class NotBuiltError(PinError):
    """No records are built here: an installation step was skipped."""


def data_dir() -> Path:
    """Where the records are built and read: `DD_FORMAT_SUSTAINABILITY_DATA`, or `data/` beside
    this module."""
    named = os.environ.get(ENV, "").strip()
    return Path(named) if named else PACKAGED


@dataclass(frozen=True)
class FormatDescription:
    """One format description (FDD) as LoC's XML gives it.

    `factors` maps each name in `FACTORS` to LoC's text for it, markup taken out and paragraphs
    separated by a blank line, or None where the description gives none. The text is LoC's
    assessment in prose: it says nothing in a form a program can read as "open" or "not open".
    `puids` are the PRONOM identifiers the description lists; many list none, and some only at
    the level of a subtype. `status` is LoC's own (such as Full, Partial or Preliminary) and
    `updated` the date of its latest change. `url` is the description's page.
    """

    fdd_id: str
    name: str
    short_name: str | None
    short_description: str | None
    status: str | None
    updated: str | None
    url: str
    puids: tuple[str, ...]
    media_types: tuple[str, ...]
    extensions: tuple[str, ...]
    factors: Mapping[str, str | None]

    def as_dict(self) -> dict[str, Any]:
        """The description as it is stored: one line of the records file."""
        return {
            "fdd_id": self.fdd_id,
            "name": self.name,
            "short_name": self.short_name,
            "short_description": self.short_description,
            "status": self.status,
            "updated": self.updated,
            "url": self.url,
            "puids": list(self.puids),
            "media_types": list(self.media_types),
            "extensions": list(self.extensions),
            "factors": {f: self.factors.get(f) for f in FACTORS},
        }

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> FormatDescription:
        factors = row.get("factors") or {}
        return cls(
            fdd_id=str(row["fdd_id"]),
            name=str(row["name"]),
            short_name=row.get("short_name"),
            short_description=row.get("short_description"),
            status=row.get("status"),
            updated=row.get("updated"),
            url=str(row["url"]),
            puids=tuple(row.get("puids") or ()),
            media_types=tuple(row.get("media_types") or ()),
            extensions=tuple(row.get("extensions") or ()),
            factors={f: factors.get(f) for f in FACTORS},
        )


@dataclass(frozen=True)
class Release:
    """What a build holds: the month LoC's zip was retrieved in (LoC gives it no version), such as
    `2026-12`, and the SHA-256 and count of the records built from it."""

    retrieved: str
    source: str
    file: str
    sha256: str
    count: int

    @property
    def snapshot_ref(self) -> str:
        """The label evidence cites this build under, such as `loc-fdd:2026-12`."""
        return f"loc-fdd:{self.retrieved}"

    @classmethod
    def read(cls, directory: Path) -> Release:
        """The build in `directory`, from its manifest. Raises FileNotFoundError if none."""
        manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
        return cls(
            retrieved=str(manifest["retrieved"]),
            source=str(manifest["source"]),
            file=str(manifest["records"]["file"]),
            sha256=str(manifest["records"]["sha256"]),
            count=int(manifest["records"]["count"]),
        )

    def check(self, raw: bytes) -> list[FormatDescription]:
        """The descriptions in `raw`, the gzipped records file, once it is shown to be this
        build's."""
        if hashlib.sha256(raw).hexdigest() != self.sha256:
            raise PinError(f"{self.file} does not match its manifest")
        lines = gzip.decompress(raw).decode("utf-8").splitlines()
        every = [FormatDescription.from_dict(json.loads(line)) for line in lines if line]
        if len(every) != self.count:
            raise PinError(f"{self.file} holds {len(every)} records, not {self.count}")
        return every


def _grouped(
    pairs: Iterable[tuple[str, FormatDescription]],
) -> dict[str, tuple[FormatDescription, ...]]:
    grouped: dict[str, list[FormatDescription]] = defaultdict(list)
    for key, description in pairs:
        grouped[key].append(description)
    return {k: tuple(v) for k, v in grouped.items()}


class Snapshot:
    """The descriptions of one build, by identifier and by each signifier they list."""

    def __init__(self, release: Release, descriptions: Iterable[FormatDescription]) -> None:
        self.release = release
        every = sorted(descriptions, key=lambda d: d.fdd_id)
        self._by_id = {d.fdd_id: d for d in every}
        self._by_puid = _grouped((p, d) for d in every for p in d.puids)
        self._by_media_type = _grouped((m, d) for d in every for m in d.media_types)
        self._by_extension = _grouped((e, d) for d in every for e in d.extensions)

    @classmethod
    def open(cls, directory: Path) -> Snapshot:
        """The build in `directory`. Raises NotBuiltError if there is none, PinError if it does not
        match its manifest."""
        try:
            release = Release.read(directory)
            raw = (directory / release.file).read_bytes()
        except FileNotFoundError:
            raise NotBuiltError(
                f"the format descriptions are not built in {directory}: run "
                "`dd-format-sustainability fetch`, or `dd-sources prepare`"
            ) from None
        return cls(release, release.check(raw))

    def lookup(self, fdd_id: str) -> FormatDescription | None:
        """The description with LoC's identifier `fdd_id`, such as `fdd000323`, or None."""
        return self._by_id.get(fdd_id.strip().lower())

    def by_puid(self, puid: str) -> tuple[FormatDescription, ...]:
        """The descriptions that list the PRONOM identifier `puid`, such as `x-fmt/18`."""
        return self._by_puid.get(puid.strip(), ())

    def by_media_type(self, media_type: str) -> tuple[FormatDescription, ...]:
        """The descriptions that list `media_type`, matched without its parameters or regard to
        case."""
        return self._by_media_type.get(media_type.split(";")[0].strip().lower(), ())

    def by_extension(self, extension: str) -> tuple[FormatDescription, ...]:
        """The descriptions that list the file extension, with or without its dot, in any case."""
        return self._by_extension.get(extension.strip().lstrip(".").lower(), ())

    def records(self) -> Iterator[FormatDescription]:
        """Every description, in identifier order."""
        return iter(self._by_id.values())


@cache
def _opened(directory: Path) -> Snapshot:
    return Snapshot.open(directory)


def snapshot() -> Snapshot:
    """The build in the data directory, read once. Raises NotBuiltError if there is none."""
    return _opened(data_dir())


def installed() -> bool:
    """Whether the data directory holds a build."""
    return (data_dir() / MANIFEST).is_file()


def release() -> Release:
    """What the build in the data directory holds."""
    return snapshot().release


def lookup(fdd_id: str) -> FormatDescription | None:
    """`Snapshot.lookup` on the build in the data directory."""
    return snapshot().lookup(fdd_id)


def by_puid(puid: str) -> tuple[FormatDescription, ...]:
    """`Snapshot.by_puid` on the build in the data directory."""
    return snapshot().by_puid(puid)


def by_media_type(media_type: str) -> tuple[FormatDescription, ...]:
    """`Snapshot.by_media_type` on the build in the data directory."""
    return snapshot().by_media_type(media_type)


def by_extension(extension: str) -> tuple[FormatDescription, ...]:
    """`Snapshot.by_extension` on the build in the data directory."""
    return snapshot().by_extension(extension)


def records() -> Iterator[FormatDescription]:
    """Every description of the build in the data directory, in identifier order."""
    return snapshot().records()
