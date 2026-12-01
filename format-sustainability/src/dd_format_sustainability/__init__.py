"""File formats' sustainability factors, from the Library of Congress's format descriptions.

The Library of Congress's *Sustainability of Digital Formats* describes each file format it
assesses (an FDD, such as `fdd000323` for CSV) against eight sustainability factors: disclosure,
documentation, adoption, licensing and patents, transparency, self-documentation, external
dependencies and technical protection. This library builds the descriptions from LoC's XML where
it is installed (`dd-format-sustainability fetch`), then looks one up by its identifier, or by a
PRONOM identifier, media type or extension it lists, with no network and sending nothing anywhere.
The factors are LoC's prose; whether that makes a format open is for the caller to judge.
"""

from dd_format_sustainability.fdd import (
    FACTORS,
    FormatDescription,
    NotBuiltError,
    PinError,
    Release,
    Snapshot,
    by_extension,
    by_media_type,
    by_puid,
    data_dir,
    installed,
    lookup,
    records,
    release,
    snapshot,
)

__all__ = [
    "FACTORS",
    "FormatDescription",
    "NotBuiltError",
    "PinError",
    "Release",
    "Snapshot",
    "by_extension",
    "by_media_type",
    "by_puid",
    "data_dir",
    "installed",
    "lookup",
    "records",
    "release",
    "snapshot",
]
