"""The Library of Congress's format descriptions (`dd-format-sustainability`) as a source built
outside git (dd_sdk.sources), so that `dd-sources prepare` builds them with the other sources. The
File Archivist cites the descriptions that list a file's PRONOM identifier. They are built where
they are used, never committed, as the Library states no terms for redistributing them (#952,
TODO(#1656)); `dd-format-sustainability` uses nothing of the Data Director's own, so it is
registered here."""

from __future__ import annotations

from pathlib import Path

from dd_format_sustainability import PinError
from dd_format_sustainability.build import FDD_ZIP_URL, fetch, problem, this_month
from dd_sdk.sources import BuiltSource, SourceBuildError


def _prepare(cache_dir: Path | None) -> None:
    try:
        fetch(cache_dir=cache_dir)
    except (PinError, OSError) as exc:
        raise SourceBuildError(f"loc-fdd: {exc}") from None


def _pin() -> str:
    """LoC versions nothing, so a build is pinned to the month it is retrieved in."""
    return f"{FDD_ZIP_URL}@{this_month()}"


# Registered under the `dd.sources` entry point (pyproject.toml).
SOURCE = BuiltSource(name="loc-fdd", pin=_pin, problem=lambda: problem(), prepare=_prepare)
