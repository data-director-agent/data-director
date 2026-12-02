"""The report on a folder: what it holds, each check's answer, each data file's format, and the
limits of the checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dd_artefact_checks import checks, data
from dd_artefact_checks.walk import read_folder

CHECKS = checks.CODE_CHECKS + (data.DATA_CHECKS if data.missing() is None else ())
"""Every check this installation runs: the code checks, and the data checks with the `data`
extra."""


def check_folder(root: Path) -> dict[str, Any]:
    """The report on the folder at `root`: what it holds, each check's answer and the limits.

    With the `data` extra, it also lists each data file's format under `formats`."""
    if not root.is_dir():
        raise NotADirectoryError(root)
    folder = read_folder(root)
    report: dict[str, Any] = {
        "tool": f"dd-artefact-checks {checks.version_of_tool()}",
        "folder": root.resolve().name,
        "files": {
            "total": len(folder.files),
            "code": len(folder.code()),
            "notebooks": len(folder.notebooks()),
        },
        "checks": [check(folder) for check in CHECKS],
    }
    limitations = [*folder.skipped, *checks.LIMITATIONS]
    if (why := data.missing()) is None:
        survey = data.survey(folder)
        report["files"]["tables"] = len(survey.tables)
        report["formats"] = data.formats(folder)
        limitations += [*survey.skipped, *data.LIMITATIONS]
    else:
        limitations.append(why)
    report["limitations"] = limitations
    return report
