"""LoC's format descriptions are declared as a built source, so `dd-sources prepare` builds them
where the File Archivist is installed, never from a committed copy."""

from __future__ import annotations

from pathlib import Path

import pytest

from dd_agent_advisor_files import fdd_source
from dd_format_sustainability import PinError, Release
from dd_format_sustainability.build import FDD_ZIP_URL
from dd_sdk.sources import SourceBuildError


def test_the_descriptions_are_declared_as_a_built_source_pinned_by_month() -> None:
    assert fdd_source.SOURCE.name == "loc-fdd"
    url, month = fdd_source.SOURCE.pin().rsplit("@", 1)
    assert url == FDD_ZIP_URL
    assert len(month) == len("2026-12") and month[4] == "-"


def test_no_build_is_a_problem_to_prepare(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DD_FORMAT_SUSTAINABILITY_DATA", str(tmp_path / "none"))
    assert fdd_source.SOURCE.problem() is not None


def test_prepare_builds_into_the_cache_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[Path | None] = []

    def fetches(cache_dir: Path | None = None) -> Release:
        asked.append(cache_dir)
        return Release("2026-12", "test", "fdd.jsonl.gz", "0" * 64, 0)

    monkeypatch.setattr(fdd_source, "fetch", fetches)
    fdd_source.SOURCE.prepare(tmp_path)
    assert asked == [tmp_path]


@pytest.mark.parametrize("raised", [PinError("not the zip"), OSError("no route to host")])
def test_a_build_that_fails_is_a_source_build_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raised: Exception
) -> None:
    def fails(cache_dir: Path | None = None) -> Release:
        raise raised

    monkeypatch.setattr(fdd_source, "fetch", fails)
    with pytest.raises(SourceBuildError):
        fdd_source.SOURCE.prepare(tmp_path)
