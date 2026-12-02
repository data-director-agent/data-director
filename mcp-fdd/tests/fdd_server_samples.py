"""Descriptions made in memory for the server's tests, so that none reads a build or LoC."""

from __future__ import annotations

from dd_format_sustainability import FACTORS, FormatDescription, Release, Snapshot


def described(fdd_id: str, puid: str, media_type: str, extension: str) -> FormatDescription:
    return FormatDescription(
        fdd_id=fdd_id,
        name=f"Example {fdd_id}",
        short_name=None,
        short_description="An example.",
        status="Full",
        updated="2024-05-06",
        url=f"https://www.loc.gov/preservation/digital/formats/fdd/{fdd_id}.shtml",
        puids=(puid,),
        media_types=(media_type,),
        extensions=(extension,),
        factors={f: ("None." if f == "techProtection" else None) for f in FACTORS},
    )


def snapshot() -> Snapshot:
    """Two descriptions of CSV and one of TIFF."""
    release = Release("2026-12", "test", "fdd.jsonl.gz", "0" * 64, 3)
    return Snapshot(
        release,
        [
            described("fdd000001", "x-fmt/18", "text/csv", "csv"),
            described("fdd000002", "fmt/1", "text/csv", "csv"),
            described("fdd000003", "fmt/353", "image/tiff", "tif"),
        ],
    )
