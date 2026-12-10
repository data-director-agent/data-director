"""The data checks over small folders made for each case (README.md, "The checks")."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dd_artefact_checks import check_folder, checks, data, report

STATUSES = {"met", "not_met", "not_applicable"}
DATA_CHECKS = ("data_dictionary", "tables_well_formed", "units", "file_formats")


def make(root: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    return root


def by_check(found: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["check"]: c for c in found["checks"]}


@pytest.fixture
def data_project(tmp_path: Path) -> Path:
    return make(
        tmp_path / "survey",
        {
            "README.md": "# Soil survey\n",
            "data/soil.csv": "site_id,depth [m],mass (kg),ph\nA,0.1,2.5,6.1\nB,0.2,NA,\n",
            "data/broken.csv": "a,b,b\n1,2\n3,4,5,6\n",
            "data/codebook.csv": "variable,description,unit\nph,acidity,pH\n",
            "data/results.xlsx": b"PK\x03\x04seeded",
        },
    )


def test_the_data_checks_answer_with_evidence(data_project: Path) -> None:
    checks = by_check(check_folder(data_project))
    for name in DATA_CHECKS:
        assert checks[name]["status"] in STATUSES, name
        assert all(isinstance(e["path"], str) for e in checks[name]["evidence"]), name


def test_a_codebook_explains_every_table(data_project: Path) -> None:
    result = by_check(check_folder(data_project))["data_dictionary"]
    assert result["status"] == "met"
    assert {e["path"] for e in result["evidence"]} == {"data/codebook.csv"}
    assert {e["table"] for e in result["evidence"]} == {"data/soil.csv", "data/broken.csv"}


def test_a_readme_that_names_the_columns_explains_a_table(tmp_path: Path) -> None:
    folder = make(
        tmp_path / "t",
        {"README.md": "Columns: `site` and `count`.\n", "t.csv": "site,count\nA,1\n"},
    )
    result = by_check(check_folder(folder))["data_dictionary"]
    assert result["status"] == "met"
    assert result["evidence"] == [{"path": "README.md", "table": "t.csv"}]


def test_a_table_nothing_explains_is_listed(tmp_path: Path) -> None:
    folder = make(tmp_path / "t", {"t.csv": "site,count\nA,1\n"})
    result = by_check(check_folder(folder))["data_dictionary"]
    assert result["status"] == "not_met"
    assert result["evidence"] == [{"path": "t.csv", "reason": "no_dictionary"}]


def test_a_data_package_describing_a_table_explains_it(tmp_path: Path) -> None:
    package = {"resources": [{"path": "t.csv", "schema": {"fields": [{"name": "site"}]}}]}
    folder = make(
        tmp_path / "t",
        {"datapackage.json": json.dumps(package), "t.csv": "site,count\nA,1\n"},
    )
    assert by_check(check_folder(folder))["data_dictionary"]["status"] == "met"


def test_structural_errors_are_reported_by_row_and_column(data_project: Path) -> None:
    result = by_check(check_folder(data_project))["tables_well_formed"]
    assert result["status"] == "not_met"
    broken = [e for e in result["evidence"] if e["path"] == "data/broken.csv"]
    assert {"duplicate-label", "missing-cell", "extra-cell"} <= {e["error"] for e in broken}
    assert all(set(e) <= {"path", "error", "row", "column"} for e in result["evidence"])


def test_a_column_with_two_missing_value_markers_is_reported(data_project: Path) -> None:
    result = by_check(check_folder(data_project))["tables_well_formed"]
    mixed = {e["column"] for e in result["evidence"] if e["error"] == "mixed-missing-values"}
    assert "mass (kg)" not in mixed
    folder = make(data_project.parent / "m", {"m.csv": "a,b\n1,NA\n2,\n3,-999\n"})
    result = by_check(check_folder(folder))["tables_well_formed"]
    assert {e.get("column") for e in result["evidence"]} == {"b"}


def test_units_come_from_names_and_the_dictionary(data_project: Path) -> None:
    result = by_check(check_folder(data_project))["units"]
    found = {e["column"]: e for e in result["evidence"] if e["path"] == "data/soil.csv"}
    assert found["depth [m]"]["unit_code"] == "m"
    assert found["mass (kg)"]["unit_code"] == "kg"
    assert "site_id" not in found


def test_a_numeric_column_with_no_unit_is_flagged(tmp_path: Path) -> None:
    folder = make(tmp_path / "t", {"t.csv": "year,depth,mass_kg\n2020,1.5,3\n"})
    result = by_check(check_folder(folder))["units"]
    assert result["status"] == "not_met"
    reasons = {e["column"]: e.get("reason") for e in result["evidence"]}
    assert reasons == {"depth": "no_unit", "mass_kg": None}


def test_formats_are_read_from_the_files_and_judged(data_project: Path) -> None:
    found = check_folder(data_project)
    formats = {f["path"]: f for f in found["formats"]}
    assert formats["data/soil.csv"]["puid"] == "x-fmt/18"
    assert formats["data/soil.csv"]["open"] is True
    assert formats["data/soil.csv"]["structured"] is True
    assert formats["data/results.xlsx"]["open"] is False
    result = by_check(found)["file_formats"]
    assert result["status"] == "not_met"
    assert [e["path"] for e in result["evidence"]] == ["data/results.xlsx"]


def test_a_folder_without_tables_needs_no_dictionary_or_units(tmp_path: Path) -> None:
    folder = make(tmp_path / "code", {"run.py": "print(1)\n"})
    checks = by_check(check_folder(folder))
    for name in DATA_CHECKS:
        assert checks[name]["status"] == "not_applicable", name


def test_without_the_extra_the_data_checks_are_left_out_and_said(
    data_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data, "find_spec", lambda name: None)
    reason = data.missing()
    assert reason is not None
    monkeypatch.setattr(report, "CHECKS", checks.CODE_CHECKS)
    found = check_folder(data_project)
    assert not set(DATA_CHECKS) & set(by_check(found))
    assert "formats" not in found
    assert reason in found["limitations"]
