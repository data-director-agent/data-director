"""`dd-availability-statements PAPER`: a paper's availability statements as JSON.

PAPER is a JATS file, a DOI or a PMCID; a DOI or PMCID is read from Europe PMC.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dd_availability_statements.europe_pmc import EuropePmc
from dd_availability_statements.jats import NotJatsError, article_type, statements


def report(paper: str, client: EuropePmc) -> dict[str, Any]:
    """The report for `paper`: the outcome of reading it, and its statements when it was read."""
    path = Path(paper)
    jats: bytes | None
    if path.is_file():
        jats, pmcid, outcome, detail = path.read_bytes(), None, "found", None
    else:
        text = client.full_text(paper)
        jats, pmcid, outcome, detail = text.jats, text.pmcid, text.outcome, text.detail
    found: list[dict[str, Any]] = []
    kind: str | None = None
    if jats is not None:
        try:
            found = [s.document() for s in statements(jats)]
            kind = article_type(jats)
        except NotJatsError as exc:
            outcome, detail = "not_jats", str(exc)
    return {
        "paper": paper,
        "pmcid": pmcid,
        "outcome": outcome,
        "detail": detail,
        "article_type": kind,
        "statement_present": bool(found) if outcome == "found" else None,
        "statements": found,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dd-availability-statements",
        description="Find a paper's data and code availability statements; print them as JSON.",
    )
    parser.add_argument("paper", help="a JATS XML file, a DOI or a PMCID")
    args = parser.parse_args(argv)
    client = EuropePmc(contact=os.environ.get("DD_REGISTRY_CONTACT") or None)
    try:
        result = report(args.paper, client)
    finally:
        client.close()
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0 if result["outcome"] == "found" else 1


if __name__ == "__main__":
    raise SystemExit(main())
