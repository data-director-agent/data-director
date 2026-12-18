"""A survey record as rows of criteria: one row per paper and artefact cited, and one row with
no artefact for a paper that cites none (README.md, "Criteria").

A criterion is `met`, `not_met`, `not_applicable` (it does not arise: no artefact, say) or
`unknown` (it could not be judged: the full text or a host could not be read). A few columns
hold a value instead: the access class, the artefact's type, its SPDX licence and the fetch's
outcome.
"""

from __future__ import annotations

from typing import Any

CHECKS = (
    "readme",
    "licence",
    "citation",
    "dependencies",
    "environment",
    "relative_paths",
    "text_formats",
    "data_dictionary",
    "tables_well_formed",
    "units",
    "file_formats",
)
COLUMNS = (
    "paper",
    "artefact",
    "article_type",
    "statement_present",
    "statement_access",
    "identifier_cited",
    "identifier_resolves",
    "artefact_type",
    "licence_declared",
    "licence_spdx",
    "links_back",
    "versioned",
    "fetch_outcome",
    *CHECKS,
)
KEYS = ("paper", "artefact")


YES_NO = {True: "met", False: "not_met", None: "unknown"}


def _resolves(artefact: dict[str, Any]) -> str:
    kind = artefact["identifier"]["kind"]
    fetched = (artefact.get("fetch") or {}).get("outcome") == "fetched"
    if kind == "doi":
        return {"found": "met", "not_found": "not_met"}.get(artefact["record_outcome"], "unknown")
    return "met" if fetched else "unknown"


def _spdx(licences: list[str]) -> str:
    """The first licence named by an SPDX identifier rather than a URI."""
    return next((lic for lic in licences if ":" not in lic and "/" not in lic), "")


def _paper_columns(result: dict[str, Any]) -> dict[str, str]:
    read = result["full_text"]["outcome"] == "found"
    statements = result["statements"]
    accesses = list(dict.fromkeys(s["access"] for s in statements))
    if not read:
        present = access = cited = "unknown"
    else:
        present = YES_NO[bool(statements)]
        access = ";".join(accesses) if accesses else "none"
        cited = YES_NO[result["artefacts_cited"] > 0]
    return {
        "paper": result["paper"],
        "article_type": result.get("article_type") or "",
        "statement_present": present,
        "statement_access": access,
        "identifier_cited": cited,
    }


def _artefact_columns(artefact: dict[str, Any]) -> dict[str, str]:
    record = artefact.get("record")
    checks = {c["check"]: c["status"] for c in (artefact.get("checks") or {}).get("checks", [])}
    licences = record["licences"] if record else []
    return {
        "artefact": artefact["identifier"]["value"],
        "statement_access": artefact["statement_access"],
        "identifier_resolves": _resolves(artefact),
        "artefact_type": (record or {}).get("type") or "",
        "licence_declared": YES_NO[bool(licences) if record else None],
        "licence_spdx": _spdx(licences),
        "links_back": YES_NO[artefact.get("links_back")],
        "versioned": YES_NO[artefact.get("versioned")],
        "fetch_outcome": (artefact.get("fetch") or {}).get("outcome") or "not_attempted",
        **{check: checks.get(check, "unknown") for check in CHECKS},
    }


def _no_artefact(*, known: bool) -> dict[str, str]:
    absent = "not_applicable" if known else "unknown"
    columns = ("identifier_resolves", "licence_declared", "links_back", "versioned", *CHECKS)
    return {
        "artefact": "",
        **dict.fromkeys(columns, absent),
        "artefact_type": "",
        "licence_spdx": "",
        "fetch_outcome": "",
    }


def rows(result: dict[str, Any]) -> list[dict[str, str]]:
    """The criteria rows for one survey record, each with every column in COLUMNS."""
    paper = _paper_columns(result)
    if not result["artefacts"]:
        row = {**paper, **_no_artefact(known=result["full_text"]["outcome"] == "found")}
        return [{column: row[column] for column in COLUMNS}]
    found = []
    for artefact in result["artefacts"]:
        row = {**paper, **_artefact_columns(artefact)}
        found.append({column: row[column] for column in COLUMNS})
    return found
