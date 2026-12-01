"""A small fddXML.zip of synthetic descriptions, so that no test reads LoC's real descriptions or
the network."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from dd_format_sustainability.build import build
from dd_format_sustainability.fdd import ENV, Release

NS = "http://www.loc.gov/preservation/digital/formats/schemas/fdd/v1"


def description(
    fdd_id: str,
    *,
    puid: str = "x-fmt/18",
    media_type: str = "Text/CSV",
    extension: str = ".CSV",
    disclosure: str = "<p>Fully documented.</p>",
) -> bytes:
    """One description as LoC writes it, with the parts this library reads."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<fdd:FDD id="{fdd_id}" titleName="Example {fdd_id}" shortName="EX" xmlns:fdd="{NS}">
  <fdd:properties>
    <fdd:updates><fdd:date>2020-01-02</fdd:date><fdd:date>2024-05-06</fdd:date></fdd:updates>
    <fdd:draftStatus>Full</fdd:draftStatus>
  </fdd:properties>
  <fdd:identificationAndDescription>
    <fdd:shortDescription>A <i>short</i> description.</fdd:shortDescription>
  </fdd:identificationAndDescription>
  <fdd:sustainabilityFactors>
    <fdd:disclosure>{disclosure}</fdd:disclosure>
    <fdd:licensingAndPatents>None.</fdd:licensingAndPatents>
  </fdd:sustainabilityFactors>
  <fdd:fileTypeSignifiers><fdd:signifiersGroup>
    <fdd:filenameExtension><fdd:sigValues><fdd:sigValue>{extension}</fdd:sigValue></fdd:sigValues>
    </fdd:filenameExtension>
    <fdd:internetMediaType><fdd:sigValues><fdd:sigValue>{media_type}</fdd:sigValue></fdd:sigValues>
    </fdd:internetMediaType>
    <fdd:other><fdd:tag>Pronom PUID</fdd:tag>
      <fdd:values><fdd:sigValues><fdd:sigValue>{puid}</fdd:sigValue></fdd:sigValues></fdd:values>
    </fdd:other>
    <fdd:other><fdd:tag>Pronom PUID</fdd:tag>
      <fdd:values><fdd:sigValueNA>See note.</fdd:sigValueNA></fdd:values>
    </fdd:other>
  </fdd:signifiersGroup></fdd:fileTypeSignifiers>
</fdd:FDD>
""".encode()


def archive(**members: bytes) -> bytes:
    """A zip laid out as LoC's, with `members` under `fddXML/`."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as written:
        for name, content in members.items():
            written.writestr(f"fddXML/{name}", content)
    return buffer.getvalue()


def sample() -> bytes:
    """Two descriptions of CSV-like formats, a third of another, and LoC's editor's notes."""
    return archive(
        **{
            "fdd000002.xml": description("fdd000002", puid="See note."),
            "fdd000001.xml": description("fdd000001"),
            "fdd000003.xml": description(
                "fdd000003", puid="fmt/353", media_type="image/tiff", extension="tif"
            ),
            "_notes/dwsync.xml": b"<dwsync/>",
        }
    )


def build_sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Release:
    """`sample()` built in a data directory of its own, which the environment then names."""
    zipped = tmp_path / "fddXML.zip"
    zipped.write_bytes(sample())
    monkeypatch.setenv(ENV, str(tmp_path / "data"))
    return build(zipped, tmp_path / "data", "2026-12")
