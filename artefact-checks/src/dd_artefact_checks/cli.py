"""`dd-artefact-checks PATH [-o report.json]`: check a folder and write the report as JSON."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from dd_artefact_checks.report import check_folder


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dd-artefact-checks",
        description="Check a code or data folder for the basics of reuse and print a JSON report.",
    )
    parser.add_argument(
        "folder", type=Path, help="the artefact's folder, such as an unzipped archive"
    )
    parser.add_argument("-o", "--output", type=Path, help="write the report here, not to stdout")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        parser.error(f"not a folder: {args.folder}")
    text = json.dumps(check_folder(args.folder), indent=2, ensure_ascii=False) + "\n"
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
