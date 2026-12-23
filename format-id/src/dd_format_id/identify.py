"""Identify a file's format against PRONOM with fido. The one module that knows fido.

fido 1.6.1 ships PRONOM v109 (2022), so fido is given the signatures pinned in `pronom/`
instead: a fido format file built from a current PRONOM release and PRONOM's container
signatures, each checked against the SHA-256 in `pronom/manifest.json` before it is read
(`scripts/pin_pronom.py` refreshes them). Only the extension table is fido's own.

fido reads the start and end of a file and matches them against PRONOM's byte signatures, then
its container signatures for ZIP and OLE2 files, and falls back to the file's extension. Each
step can match several formats, so every PRONOM identifier (PUID) it returns is kept, with the
step that found them.

Where fido cannot be loaded, `ExtensionIdentifier` guesses a media type from the extension and
gives no PUID (docs/specs/projects.md, dependencies).
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import mimetypes
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from typing import Any, Protocol
from xml.etree import ElementTree

# How a ZIP file starts, whatever format PRONOM finds it to be.
ZIP_START = b"PK\x03\x04"
# PRONOM's generic Office Open XML format, and the start of fido's own identifiers that stand in
# for it.
OOXML, FIDO_OOXML = "fmt/189", "fido-fmt/189."

# fido's step names are the core's `IdentificationMethod` values; an empty match is `none`.
SIGNATURE, CONTAINER, EXTENSION, NONE = "signature", "container", "extension", "none"


@dataclass(frozen=True)
class Identification:
    method: str
    pronom_ids: list[str] = field(default_factory=list)
    media_type: str | None = None


class Identifier(Protocol):
    # What identified the formats, for a reader of the results to see.
    description: str

    def identify(self, path: Path) -> Identification: ...


class FidoUnavailableError(Exception):
    """fido could not be loaded; the caller records the reason."""


@dataclass(frozen=True)
class PinnedSignatures:
    """The PRONOM release in `pronom/`, its files checked against the manifest's hashes."""

    pronom_version: int
    formats: bytes  # fido's format file, uncompressed
    container: bytes
    container_date: str

    @classmethod
    def load(cls) -> PinnedSignatures:
        pinned = files("dd_format_id") / "pronom"
        manifest = json.loads((pinned / "manifest.json").read_text(encoding="utf-8"))

        def checked(entry: dict[str, str]) -> bytes:
            data = (pinned / entry["file"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError(f"{entry['file']} does not match its hash in the manifest")
            return data

        return cls(
            pronom_version=int(manifest["pronom_version"]),
            formats=gzip.decompress(checked(manifest["formats"])),
            container=checked(manifest["container"]),
            container_date=manifest["container"]["date"],
        )


@contextlib.contextmanager
def _quiet_fido() -> Iterator[None]:
    """fido tests an XML element's truth value, which Python 3.12 deprecates, and writes notices
    (an empty file, an unreadable one) to stderr itself. Neither is the caller's to see."""
    with warnings.catch_warnings(), contextlib.redirect_stderr(io.StringIO()):
        warnings.simplefilter("ignore", DeprecationWarning)
        yield


def guess_media_type(path: Path) -> str | None:
    return mimetypes.guess_type(path.name, strict=False)[0]


class ExtensionIdentifier:
    description = "file extensions only"

    def identify(self, path: Path) -> Identification:
        media_type = guess_media_type(path)
        return Identification(EXTENSION if media_type else NONE, [], media_type)


class FidoIdentifier:
    """fido's own steps, in the order its `identify_file` takes them, on a file this opens and
    closes: `identify_file` leaves every file it reads open."""

    def __init__(self) -> None:
        try:
            from fido import CONFIG_DIR
            from fido.fido import Fido
            from fido.package import OlePackage, ZipPackage
            from fido.versions import get_local_versions

            pinned = PinnedSignatures.load()
            extensions = Path(CONFIG_DIR) / get_local_versions().fido_extension_signature
            with _quiet_fido():
                # The PRONOM formats first, then fido's extension table, as fido's CLI loads them.
                self._fido = Fido(quiet=True, format_files=[])
                self._fido.load_fido_xml(io.BytesIO(pinned.formats))
                if not self._fido.formats:  # fido reports a parse error on stderr, not by raising
                    raise ValueError("no PRONOM formats could be read from the pinned file")
                self._fido.load_fido_xml(str(extensions))
                self._containers = ElementTree.parse(io.BytesIO(pinned.container))
        except Exception as exc:  # fido raises bare OSError, ParseError, ...
            raise FidoUnavailableError(f"fido could not be loaded: {exc}") from exc
        self._packages = {"zip": ("ZIP", ZipPackage), "ole": ("OLE2", OlePackage)}
        self.description = (
            f"fido {version('opf-fido')} with PRONOM signatures v{pinned.pronom_version}"
            f" and container signatures of {pinned.container_date}"
        )

    def identify(self, path: Path) -> Identification:
        fido = self._fido
        with _quiet_fido():
            size = path.stat().st_size
            with path.open("rb") as fh:
                bof, eof, _read = fido.get_buffers(fh, size, seekable=True)
            # An empty file matches RTF's signature, so fido goes by its extension instead.
            matches = fido.match_formats(bof, eof) if size else []
            # fido looks inside a file only if the format it matched is marked as a container, and
            # Office Open XML, which outranks ZIP, is not (#1748).
            container = "zip" if bof.startswith(ZIP_START) else fido.container_type(matches)
            package = self._packages.get(container)
            if package is not None:
                kind, cls = package
                inside = fido.match_container(kind, cls, str(path), self._containers)
                if inside:
                    return self._found(path, inside, CONTAINER)
            if matches:
                return self._found(path, matches, SIGNATURE)
            return self._found(path, fido.match_extensions(str(path)), EXTENSION)

    @staticmethod
    def _found(path: Path, matches: list[tuple[Any, Any]], method: str) -> Identification:
        found = [p.text for f, _sig in matches if (p := f.find("puid")) is not None and p.text]
        # fido's extension table outranks PRONOM's generic Office format with identifiers of its
        # own, which no PRONOM record explains.
        puids = list(dict.fromkeys(OOXML if p.startswith(FIDO_OOXML) else p for p in found))
        mimes = [m.text for f, _sig in matches if (m := f.find("mime")) is not None and m.text]
        media_type = mimes[0] if mimes else guess_media_type(path)
        return Identification(method if puids else NONE, puids, media_type)


def default_identifier() -> tuple[Identifier, str | None]:
    """fido, or the extension fallback and why fido was not used."""
    try:
        return FidoIdentifier(), None
    except FidoUnavailableError as exc:
        return ExtensionIdentifier(), str(exc)
