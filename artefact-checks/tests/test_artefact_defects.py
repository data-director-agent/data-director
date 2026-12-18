"""Each seeded defect turns exactly its own check to `not_met`, and leaves every other alone."""

from __future__ import annotations

from pathlib import Path

import pytest

from dd_artefact_checks import check_folder
from dd_artefact_checks.defects import DEFECTS, OVERLAPS, seed


@pytest.fixture
def good(tmp_path: Path) -> Path:
    """A folder that meets every check."""
    root = tmp_path / "good"
    files = {
        "README.md": "# Analysis\n",
        "LICENSE": "MIT License\n",
        "CITATION.cff": "cff-version: 1.2.0\n",
        "requirements.txt": "pandas==2.2.0\n",
        "uv.lock": "version = 1\n",
        "src/run.py": "import csv\n\nopen('data/table.csv')\n",
        "data/table.csv": "site,mass (kg)\nA,2.5\nB,3.1\n",
        "data/codebook.md": "site: where the sample was taken\nmass: dry mass\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def statuses(folder: Path) -> dict[str, str]:
    return {c["check"]: c["status"] for c in check_folder(folder)["checks"]}


def test_the_good_folder_meets_every_check(good: Path) -> None:
    assert set(statuses(good).values()) == {"met"}


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_a_seeded_defect_breaks_exactly_its_check(defect: str, good: Path, tmp_path: Path) -> None:
    targets = {DEFECTS[defect][0], *OVERLAPS.get(defect, ())}
    before = statuses(good)
    after = statuses(seed(good, defect, tmp_path / defect))
    assert {after[t] for t in targets} == {"not_met"}
    assert {k: v for k, v in after.items() if k not in targets} == {
        k: v for k, v in before.items() if k not in targets
    }


def test_every_check_has_a_defect() -> None:
    from dd_artefact_checks import CHECKS

    targets = {target for target, _ in DEFECTS.values()}.union(*OVERLAPS.values())
    assert {check.__name__ for check in CHECKS} == targets


def test_an_unknown_defect_is_refused(good: Path, tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        seed(good, "no_such_defect", tmp_path / "x")
