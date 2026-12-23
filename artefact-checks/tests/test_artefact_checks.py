"""The checks over small folders made for each case (README.md)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dd_artefact_checks import CHECKS, check_folder
from dd_artefact_checks.cli import main

STATUSES = {"met", "not_met", "not_applicable"}


def make(root: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    return root


def by_check(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["check"]: c for c in report["checks"]}


def paths(result: dict[str, Any]) -> set[str]:
    return {e["path"] for e in result["evidence"]}


@pytest.fixture
def code_project(tmp_path: Path) -> Path:
    return make(
        tmp_path / "analysis",
        {
            "README.md": "# Analysis\n",
            "LICENSE": "MIT License\n",
            "CITATION.cff": "cff-version: 1.2.0\n",
            "requirements.txt": "pandas==2.2.0\n",
            "Dockerfile": "FROM python:3.14\n",
            "src/clean.py": "import pandas as pd\n\ndf = pd.read_csv('data/raw.csv')\n",
            "src/plot.py": (
                "x = 1\nsrc = r'C:\\Users\\me\\data.csv'\nother = \"/home/me/out.png\"\n"
            ),
            "data/raw.csv": "a,b\n1,2\n",
            "data/results.xlsx": b"PK\x03\x04",
            "data/model.bin": b"\x00\x01\x02",
            ".git/config": "[core]\n",
            ".private/notes.txt": "kept out\n",
        },
    )


def test_every_check_answers_one_status_with_evidence(code_project: Path) -> None:
    report = check_folder(code_project)
    assert [c["check"] for c in report["checks"]] == [c.__name__ for c in CHECKS]
    for result in report["checks"]:
        assert result["status"] in STATUSES
        assert all(isinstance(e["path"], str) for e in result["evidence"])
    assert report["folder"] == "analysis"
    assert report["limitations"]


def test_a_documented_code_project_meets_the_presence_checks(code_project: Path) -> None:
    checks = by_check(check_folder(code_project))
    for name in ("readme", "licence", "citation", "dependencies", "environment"):
        assert checks[name]["status"] == "met", name
    assert paths(checks["dependencies"]) == {"requirements.txt"}
    assert "Dockerfile" in paths(checks["environment"])


def test_absolute_paths_are_reported_by_file_and_line_never_by_content(
    code_project: Path,
) -> None:
    result = by_check(check_folder(code_project))["relative_paths"]
    assert result["status"] == "not_met"
    assert [(e["path"], e["line"]) for e in result["evidence"]] == [
        ("src/plot.py", 2),
        ("src/plot.py", 3),
    ]
    assert all(set(e) == {"path", "line"} for e in result["evidence"])


def test_binary_and_proprietary_files_are_listed_with_why(code_project: Path) -> None:
    result = by_check(check_folder(code_project))["text_formats"]
    assert result["status"] == "not_met"
    assert {(e["path"], e["reason"]) for e in result["evidence"]} == {
        ("data/results.xlsx", "proprietary_format"),
        ("data/model.bin", "binary"),
    }


def test_tool_and_hidden_directories_are_not_read_but_noted(code_project: Path) -> None:
    report = check_folder(code_project)
    every = {e["path"] for c in report["checks"] for e in c["evidence"]}
    assert not any(p.startswith((".git/", ".private/")) for p in every)
    assert any(".private" in note for note in report["limitations"])
    assert report["files"]["code"] == 2


def test_a_data_only_folder_needs_no_dependencies_or_environment(tmp_path: Path) -> None:
    folder = make(tmp_path / "data", {"measurements.csv": "t,v\n0,1\n"})
    checks = by_check(check_folder(folder))
    for name in ("dependencies", "environment", "relative_paths"):
        assert checks[name]["status"] == "not_applicable", name
    for name in ("readme", "licence", "citation"):
        assert checks[name]["status"] == "not_met", name
    assert checks["text_formats"]["status"] == "met"


def test_an_spdx_line_in_a_top_level_file_counts_as_a_licence(tmp_path: Path) -> None:
    folder = make(
        tmp_path / "script",
        {"run.py": "# SPDX-License-Identifier: Apache-2.0\nprint('hi')\n"},
    )
    result = by_check(check_folder(folder))["licence"]
    assert result["status"] == "met"
    assert result["evidence"] == [{"path": "run.py", "spdx_id": "Apache-2.0"}]


def test_a_notebook_needs_dependencies_and_an_environment_directory_counts(tmp_path: Path) -> None:
    folder = make(
        tmp_path / "nb",
        {"analysis.ipynb": '{"cells": []}\n', ".devcontainer/devcontainer.json": "{}\n"},
    )
    checks = by_check(check_folder(folder))
    assert checks["dependencies"]["status"] == "not_met"
    assert checks["environment"]["status"] == "met"
    assert paths(checks["environment"]) == {".devcontainer"}


def test_an_empty_folder_has_nothing_to_check_for_formats(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    checks = by_check(check_folder(tmp_path / "empty"))
    assert checks["text_formats"]["status"] == "not_applicable"
    assert checks["readme"]["status"] == "not_met"


def test_a_path_that_is_not_a_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError):
        check_folder(tmp_path / "missing")


def test_the_command_writes_the_report_as_json(code_project: Path, tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    assert main([str(code_project), "-o", str(out)]) == 0
    assert by_check(json.loads(out.read_text()))["readme"]["status"] == "met"
    with pytest.raises(SystemExit):
        main([str(tmp_path / "missing")])


@pytest.mark.parametrize(
    "name", ["Climate Companions_ReadMe.docx.txt", "DataReadMe.md", "00-read me.txt", "a.README"]
)
def test_a_readme_named_within_a_longer_name_is_found(tmp_path: Path, name: str) -> None:
    folder = make(tmp_path / "deposit", {name: "About these data\n", "t.csv": "a\n1\n"})
    result = by_check(check_folder(folder))["readme"]
    assert result["status"] == "met"
    assert result["evidence"] == [{"path": name, "reason": "name_contains_readme"}]


@pytest.mark.parametrize("name", ["spreadmetrics.csv", "thread_measures.csv", "ThreadMeans.csv"])
def test_letters_inside_another_word_are_not_a_readme(tmp_path: Path, name: str) -> None:
    folder = make(tmp_path / "deposit", {name: "a\n1\n"})
    assert by_check(check_folder(folder))["readme"]["status"] == "not_met"
