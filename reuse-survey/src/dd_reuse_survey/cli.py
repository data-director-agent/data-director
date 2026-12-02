"""`dd-reuse-survey run` and `dd-reuse-survey agree` (README.md)."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dd_reuse_survey.agree import agreement
from dd_reuse_survey.criteria import COLUMNS, rows
from dd_reuse_survey.services import Services
from dd_reuse_survey.survey import Options, survey_paper

RESULTS = "results.jsonl"
CRITERIA = "criteria.csv"
PAPER_COLUMNS = ("paper", "doi", "pmcid")
# Full-text outcomes a later run should try again: the service failed, not the paper.
RETRIED = frozenset({"unavailable"})


def papers(path: Path) -> list[str]:
    """The papers listed in `path`, a CSV with a `paper`, `doi` or `pmcid` column, in order and
    each once."""
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        column = next((c for c in PAPER_COLUMNS if c in (reader.fieldnames or ())), None)
        if column is None:
            raise ValueError(f"{path}: no column named {', '.join(PAPER_COLUMNS)}")
        listed = [(row.get(column) or "").strip() for row in reader]
    return list(dict.fromkeys(p for p in listed if p))


def _results(out: Path) -> Iterator[dict[str, Any]]:
    path = out / RESULTS
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    yield json.loads(line)


def write_criteria(out: Path) -> int:
    """`criteria.csv` rebuilt from every record in `results.jsonl`; the number of rows."""
    written = 0
    with (out / CRITERIA).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        for result in _results(out):
            for row in rows(result):
                writer.writerow(row)
                written += 1
    return written


@dataclass(frozen=True)
class Pace:
    """How a run proceeds: whether it resumes, and how long it waits between papers."""

    resume: bool = False
    delay: float = 1.0
    sleep: Callable[[float], None] = time.sleep
    log: Callable[[str], None] = lambda _: None


def _settled(out: Path) -> set[str]:
    """The papers in `results.jsonl` whose full text Europe PMC answered for. Any other record,
    one Europe PMC could not be asked about, is dropped from the file, so that it is surveyed
    again rather than left `unknown` for good by a passing outage."""
    kept = [r for r in _results(out) if r["full_text"]["outcome"] not in RETRIED]
    path = out / RESULTS
    if path.exists():
        lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in kept]
        path.write_text("".join(lines), encoding="utf-8")
    return {r["paper"] for r in kept}


def run(listed: list[str], out: Path, services: Services, options: Options, pace: Pace) -> int:
    """Survey each paper not yet settled in `out/results.jsonl` (all of them unless
    `pace.resume`); the number surveyed now."""
    out.mkdir(parents=True, exist_ok=True)
    done = _settled(out) if pace.resume else set()
    if not pace.resume:
        (out / RESULTS).unlink(missing_ok=True)
    todo = [p for p in listed if p not in done]
    for n, paper in enumerate(todo, start=1):
        if n > 1 and pace.delay > 0:
            pace.sleep(pace.delay)
        pace.log(f"[{n}/{len(todo)}] {paper}")
        result = survey_paper(paper, services, options)
        with (out / RESULTS).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
    return len(todo)


def _progress(line: str) -> None:
    sys.stderr.write(line + "\n")


def _run(args: argparse.Namespace) -> int:
    out: Path = args.out
    services = Services.build(out / "cache", args.contact)
    options = Options(
        work=out / "artefacts",
        max_artefacts=args.max_artefacts,
        max_bytes=args.max_bytes,
        keep=args.keep,
    )
    try:
        pace = Pace(resume=args.resume, delay=args.delay, log=_progress)
        surveyed = run(papers(args.papers), out, services, options, pace)
    finally:
        services.close()
    count = write_criteria(out)
    sys.stdout.write(f"surveyed {surveyed} paper(s); {count} criteria row(s) in {out / CRITERIA}\n")
    return 0


def _agree(args: argparse.Namespace) -> int:
    report = agreement(args.labels, args.criteria)
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [f"{'criterion':<22}{'n':>5}{'agreement':>11}{'kappa':>8}"]
    for column, found in report["criteria"].items():
        agree = "-" if found["agreement"] is None else f"{found['agreement']:.2f}"
        kappa = "-" if found["kappa"] is None else f"{found['kappa']:.2f}"
        lines.append(f"{column:<22}{found['n']:>5}{agree:>11}{kappa:>8}")
    if report["unmatched"]:
        lines.append(f"{len(report['unmatched'])} labelled row(s) not in the criteria file")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dd-reuse-survey", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    survey = sub.add_parser("run", help="survey a list of papers")
    survey.add_argument("papers", type=Path, help="a CSV with a paper, doi or pmcid column")
    survey.add_argument("-o", "--out", type=Path, required=True, help="the output folder")
    survey.add_argument("--resume", action="store_true", help="skip papers already surveyed")
    survey.add_argument("--keep", action="store_true", help="keep downloaded artefacts")
    survey.add_argument("--max-artefacts", type=int, default=5, help="per paper")
    survey.add_argument("--max-bytes", type=int, default=100 * 1024 * 1024, help="per artefact")
    survey.add_argument("--delay", type=float, default=1.0, help="seconds between papers")
    survey.add_argument(
        "--contact",
        default=os.environ.get("DD_REGISTRY_CONTACT") or None,
        help="an operators' address sent as mailto: (default: DD_REGISTRY_CONTACT)",
    )
    agree = sub.add_parser("agree", help="compare hand-coded labels with the criteria")
    agree.add_argument("labels", type=Path)
    agree.add_argument("criteria", type=Path)
    agree.add_argument("-o", "--output", type=Path, help="write the full report as JSON")
    args = parser.parse_args(argv)
    if args.command == "run":
        if args.max_artefacts < 0 or args.max_bytes <= 0 or args.delay < 0:
            parser.error("--max-artefacts, --max-bytes and --delay must not be negative")
        return _run(args)
    return _agree(args)


if __name__ == "__main__":
    raise SystemExit(main())
