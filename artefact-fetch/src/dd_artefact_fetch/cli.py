"""`dd-artefact-fetch IDENTIFIER FOLDER`: download an artefact and print what happened as JSON."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from dd_artefact_fetch.fetch import DEFAULT_MAX_BYTES, fetch
from dd_artefact_fetch.hosts import Client


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dd-artefact-fetch",
        description="Download a Zenodo or figshare record, or a GitHub repository, into a folder.",
    )
    parser.add_argument("identifier", help="a Zenodo or figshare DOI or URL, or a GitHub URL")
    parser.add_argument("folder", type=Path, help="a folder that does not exist yet")
    parser.add_argument(
        "--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="refuse anything larger"
    )
    args = parser.parse_args(argv)
    if args.folder.exists():
        parser.error(f"already exists: {args.folder}")
    if args.max_bytes <= 0:
        parser.error("--max-bytes must be positive")
    client = Client(contact=os.environ.get("DD_REGISTRY_CONTACT") or None)
    try:
        result = fetch(args.identifier, args.folder, max_bytes=args.max_bytes, client=client)
    finally:
        client.close()
    sys.stdout.write(json.dumps(result.document(), indent=2) + "\n")
    return 0 if result.outcome == "fetched" else 1


if __name__ == "__main__":
    raise SystemExit(main())
