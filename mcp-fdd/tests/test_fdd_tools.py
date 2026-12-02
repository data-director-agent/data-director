"""The tools' answers (found, not found, error), every record valid against the tool's own output
schema and free of integers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fdd_server_samples import snapshot
from jsonschema import Draft202012Validator

import dd_format_sustainability as fdd
from dd_mcp_fdd.tools import FIND, GET, Tools


def tools() -> Tools:
    return Tools(snapshot())


def records(tool: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
    result = tools().call(tool, arguments)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    schema = next(t for t in tools().listed if t.name == tool).output_schema
    assert schema is not None
    Draft202012Validator(schema).validate(result.structured_content)
    found: list[dict[str, Any]] = result.structured_content["records"]
    return found


def listed() -> fdd.FormatDescription:
    found = snapshot().lookup("fdd000001")
    assert found is not None
    return found


def test_each_tool_declares_input_and_output_schemas() -> None:
    for tool in (GET, FIND):
        Draft202012Validator.check_schema(tool.input_schema)
        assert tool.output_schema is not None
        Draft202012Validator.check_schema(tool.output_schema)


def test_a_description_is_got_by_its_identifier() -> None:
    known = listed()
    [record] = records(GET.name, {"id": known.fdd_id.upper()})
    assert record["fdd_id"] == known.fdd_id
    assert set(record["factors"]) == set(fdd.FACTORS)


def test_an_unknown_identifier_has_no_records() -> None:
    assert records(GET.name, {"id": "fdd999999"}) == []


@pytest.mark.parametrize("key", ["puid", "media_type", "extension"])
def test_a_description_is_found_by_each_signifier_it_lists(key: str) -> None:
    known = listed()
    value = {"puid": known.puids, "media_type": known.media_types, "extension": known.extensions}
    found = records(FIND.name, {key: value[key][0]})
    assert known.fdd_id in {r["fdd_id"] for r in found}


def test_a_signifier_no_description_lists_finds_none() -> None:
    assert records(FIND.name, {"extension": "notanextension"}) == []


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (GET.name, {}),
        (GET.name, {"id": ""}),
        (GET.name, {"id": 4}),
        (FIND.name, {}),
        (FIND.name, {"puid": "fmt/1", "extension": "csv"}),
        (FIND.name, {"puid": ""}),
        (FIND.name, {"name": "CSV"}),
        ("search", {"text": "CSV"}),
    ],
)
def test_input_the_tools_do_not_take_is_an_error(tool: str, arguments: dict[str, Any]) -> None:
    result = tools().call(tool, arguments)
    assert result.is_error and result.structured_content is None


def _integers(value: object) -> bool:
    if isinstance(value, dict):
        return any(_integers(v) for v in value.values())
    if isinstance(value, list):
        return any(_integers(v) for v in value)
    return isinstance(value, int) and not isinstance(value, bool)


def test_a_signifier_several_descriptions_list_finds_them_all() -> None:
    found = records(FIND.name, {"media_type": "TEXT/CSV"})
    assert {r["fdd_id"] for r in found} == {"fdd000001", "fdd000002"}


def test_no_build_is_a_configuration_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DD_FORMAT_SUSTAINABILITY_DATA", str(tmp_path))
    with pytest.raises(fdd.NotBuiltError):
        Tools()


def test_every_record_is_valid_and_holds_no_integers() -> None:
    assert GET.output_schema is not None
    validate = Draft202012Validator(GET.output_schema).validate
    for description in snapshot().records():
        record = description.as_dict()
        validate({"records": [record]})
        assert not _integers(record)
