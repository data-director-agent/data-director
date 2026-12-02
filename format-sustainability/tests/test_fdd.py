"""A build is read whole once it matches its manifest, and a description is found by each
identifier it lists; no build is a configuration error, not an empty answer."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest
from fdd_samples import build_sample

import dd_format_sustainability as fdd
from dd_format_sustainability.fdd import ENV, Release, Snapshot


@pytest.fixture
def built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Release:
    return build_sample(tmp_path, monkeypatch)


def test_a_build_says_what_it_holds(built: Release) -> None:
    assert fdd.installed()
    assert fdd.release() == built
    assert built.snapshot_ref == "loc-fdd:2026-12"
    assert [d.fdd_id for d in fdd.records()] == ["fdd000001", "fdd000002", "fdd000003"]


def test_every_description_names_its_format_and_links_to_its_page(built: Release) -> None:
    for d in fdd.records():
        assert d.name and d.fdd_id in d.url
        assert set(d.factors) == set(fdd.FACTORS)
        assert fdd.FormatDescription.from_dict(d.as_dict()) == d


@pytest.mark.usefixtures("built")
def test_a_description_is_found_by_each_identifier_it_lists() -> None:
    csv = {d.fdd_id for d in fdd.by_extension(".CSV")}
    assert csv == {"fdd000001", "fdd000002"}
    assert {d.fdd_id for d in fdd.by_media_type("TEXT/csv; charset=utf-8")} == csv
    assert [d.fdd_id for d in fdd.by_puid("x-fmt/18")] == ["fdd000001"]
    found = fdd.lookup("FDD000003")
    assert found is not None and found.puids == ("fmt/353",)


@pytest.mark.usefixtures("built")
def test_an_unknown_identifier_finds_nothing() -> None:
    assert fdd.lookup("fdd999999") is None
    assert fdd.by_puid("fmt/999999") == ()
    assert fdd.by_media_type("application/x-not-a-format") == ()
    assert fdd.by_extension("notanextension") == ()


def test_no_build_is_reported_not_answered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV, str(tmp_path / "empty"))
    assert not fdd.installed()
    with pytest.raises(fdd.NotBuiltError):
        fdd.by_puid("x-fmt/18")


def test_records_that_do_not_match_their_manifest_are_refused(
    built: Release, tmp_path: Path
) -> None:
    (tmp_path / "data" / built.file).write_bytes(gzip.compress(b"{}\n"))
    with pytest.raises(fdd.PinError):
        Snapshot.open(tmp_path / "data")
