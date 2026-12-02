"""A build from LoC's zip: downloaded once with no network in the test, reproducible, checked."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fdd_samples import build_sample, sample

from dd_format_sustainability import PinError
from dd_format_sustainability.build import FDD_ZIP_URL, MAX_DOWNLOAD, build, fetch, main, problem
from dd_format_sustainability.fdd import MANIFEST, Release


@pytest.fixture
def built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Release:
    return build_sample(tmp_path, monkeypatch)


def test_fetch_downloads_the_zip_and_builds_from_it(tmp_path: Path) -> None:
    asked: list[str] = []

    def opener(url: str) -> bytes:
        asked.append(url)
        return sample()

    built = fetch(tmp_path / "data", tmp_path / "cache", opener=opener, month="2026-12")
    assert asked == [FDD_ZIP_URL]
    assert built.count == 3 and built.snapshot_ref == "loc-fdd:2026-12"
    assert problem(tmp_path / "data") is None
    again = fetch(tmp_path / "again", tmp_path / "cache", opener=opener, month="2026-12")
    assert asked == [FDD_ZIP_URL] and again == built
    fetch(tmp_path / "later", tmp_path / "cache", opener=opener, month="2027-01")
    assert len(asked) == 2


def test_a_download_too_large_to_be_the_zip_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PinError):
        fetch(tmp_path, opener=lambda _url: b"x" * (MAX_DOWNLOAD + 1), month="2026-12")


def test_the_same_zip_builds_the_same_bytes(tmp_path: Path) -> None:
    zipped = tmp_path / "fddXML.zip"
    zipped.write_bytes(sample())
    first = build(zipped, tmp_path / "a", "2026-12")
    second = build(zipped, tmp_path / "b", "2026-12")
    assert first == second
    assert (tmp_path / "a" / first.file).read_bytes() == (tmp_path / "b" / second.file).read_bytes()


def test_a_missing_or_altered_build_is_a_problem(built: Release, tmp_path: Path) -> None:
    assert problem(tmp_path / "nowhere") is not None
    data = tmp_path / "data"
    manifest = json.loads((data / MANIFEST).read_text())
    manifest["records"]["count"] = built.count + 1
    (data / MANIFEST).write_text(json.dumps(manifest))
    assert problem(data) is not None


def test_check_says_whether_a_build_is_there(
    built: Release, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["check"]) == 0
    assert built.snapshot_ref in capsys.readouterr().out
    assert main(["check", "--data-dir", str(tmp_path / "nowhere")]) == 1
