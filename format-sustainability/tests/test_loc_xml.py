"""LoC's XML read as records: plain text, the signifiers listed, a document type refused."""

from __future__ import annotations

import zipfile
from io import BytesIO

import pytest
from fdd_samples import archive, description, sample

from dd_format_sustainability import FACTORS
from dd_format_sustainability.loc_xml import UnsafeXmlError, record, records


def test_a_description_is_read_as_plain_text() -> None:
    disclosure = "<p>Fully <a href='#x'>documented</a>.</p><ul><li>One</li><li>Two</li></ul>"
    row = record(description("fdd000001", disclosure=disclosure))
    assert row["fdd_id"] == "fdd000001"
    assert str(row["url"]).endswith("/fdd000001.shtml")
    assert row["updated"] == "2024-05-06"
    assert row["short_description"] == "A short description."
    assert (row["puids"], row["media_types"], row["extensions"]) == (
        ["x-fmt/18"],
        ["text/csv"],
        ["csv"],
    )
    factors = row["factors"]
    assert isinstance(factors, dict) and set(factors) == set(FACTORS)
    first, *items = factors["disclosure"].split("\n\n")
    assert first == "Fully documented."
    assert items and all(i.startswith("- ") for i in items)
    assert factors["transparency"] is None


def test_a_document_type_is_refused() -> None:
    hostile = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with pytest.raises(UnsafeXmlError):
        record(hostile)


def test_a_document_type_quoted_as_text_is_kept() -> None:
    quoted = '<p><![CDATA[<!DOCTYPE note SYSTEM "note.dtd">]]></p>'
    row = record(description("fdd000002", disclosure=quoted))
    assert row["factors"]["disclosure"] == '<!DOCTYPE note SYSTEM "note.dtd">'  # type: ignore[index]


def test_every_description_in_a_zip_is_read_in_order() -> None:
    with zipfile.ZipFile(BytesIO(sample())) as opened:
        rows = records(opened)
    assert [r["fdd_id"] for r in rows] == ["fdd000001", "fdd000002", "fdd000003"]
    assert rows[1]["puids"] == []


def test_a_member_too_large_to_be_a_description_is_refused() -> None:
    big = description("fdd000001", disclosure="<p>" + "x" * (5 * 1024 * 1024) + "</p>")
    with (
        zipfile.ZipFile(BytesIO(archive(**{"fdd000001.xml": big}))) as opened,
        pytest.raises(UnsafeXmlError),
    ):
        records(opened)
