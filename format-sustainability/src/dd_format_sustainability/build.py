"""Download LoC's format descriptions and build the records this library reads, where they are used.

No copy of the descriptions is committed or packaged: the Library of Congress states no terms for
reusing them (`data/SOURCE.md`, TODO(#1656)), so each installation builds its own.

    dd-format-sustainability fetch     # download fddXML.zip and build data/fdd.jsonl.gz
    dd-format-sustainability check     # say whether a build is there and matches its manifest

LoC rebuilds `fddXML.zip` after each change to a description and gives it no version, so a build
cannot be pinned to the bytes of a download. It is named instead by the month it was retrieved
(`loc-fdd:2026-12`): `fetch` keeps that month's zip and downloads it only once. Each build records,
in its own `manifest.json`, that month, the SHA-256 of the zip and the SHA-256 and count of the
records it built, and the loader refuses records that do not match it. The same zip always builds
the same bytes. A build from an earlier month is still read; `fetch` builds this month's.

The data directory is `data/` beside this module, or the directory `DD_FORMAT_SUSTAINABILITY_DATA`
names.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from dd_format_sustainability.fdd import MANIFEST, RECORDS, SOURCE, PinError, Release, data_dir
from dd_format_sustainability.loc_xml import records

FDD_ZIP_URL = "https://www.loc.gov/preservation/digital/formats/fddXML.zip"
# fddXML.zip is about 4 MB; a download many times that is not it.
MAX_DOWNLOAD = 64 * 1024 * 1024
FETCH = "dd-format-sustainability fetch"

type Opener = Callable[[str], bytes]


def build(archive: Path, target: Path, retrieved: str) -> Release:
    """Build the records from the zip at `archive` into `target`, with their manifest, and say
    what was built."""
    raw = archive.read_bytes()
    with zipfile.ZipFile(archive) as opened:
        found = records(opened)
    lines = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in found)
    data = gzip.compress(lines.encode("utf-8"), compresslevel=9, mtime=0)
    target.mkdir(parents=True, exist_ok=True)
    (target / RECORDS).write_bytes(data)
    manifest = {
        "retrieved": retrieved,
        "source": SOURCE,
        "derived_from": {"url": FDD_ZIP_URL, "sha256": hashlib.sha256(raw).hexdigest()},
        "records": {
            "file": RECORDS,
            "sha256": hashlib.sha256(data).hexdigest(),
            "count": len(found),
        },
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return Release.read(target)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:
        body: bytes = response.read(MAX_DOWNLOAD + 1)
    return body


def this_month() -> str:
    """The month a download now would be retrieved in, such as `2026-12`."""
    return datetime.now(UTC).strftime("%Y-%m")


def fetch(
    target: Path | None = None,
    cache_dir: Path | None = None,
    opener: Opener = _download,
    month: str | None = None,
) -> Release:
    """Build the records in `target` (the data directory by default) from LoC's zip as it is in
    `month` (this month by default). The zip is kept in `cache_dir` (`target` by default) as
    `fddXML-<month>.zip` and downloaded only if that is not there, so the build is retrieved at
    most once a month and the same month builds the same bytes."""
    target = target or data_dir()
    month = month or this_month()
    archive = (cache_dir or target) / f"fddXML-{month}.zip"
    if not archive.is_file():
        body = opener(FDD_ZIP_URL)
        if len(body) > MAX_DOWNLOAD:
            raise PinError(f"{FDD_ZIP_URL} gave more than {MAX_DOWNLOAD} bytes: not fddXML.zip")
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(body)
    return build(archive, target, month)


def problem(target: Path | None = None) -> str | None:
    """Why the records in `target` cannot be read, or None when they are built and match their
    manifest."""
    target = target or data_dir()
    try:
        pinned = Release.read(target)
        pinned.check((target / pinned.file).read_bytes())
    except FileNotFoundError:
        return f"the format descriptions are not built in {target}: run `{FETCH}`"
    except (PinError, KeyError, ValueError) as exc:
        return f"the format descriptions in {target} cannot be read ({exc}): run `{FETCH}`"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    """Console script `dd-format-sustainability`."""
    top = argparse.ArgumentParser(
        prog="dd-format-sustainability", description=(__doc__ or "").split("\n")[0]
    )
    commands = top.add_subparsers(dest="command", required=True)
    fetching = commands.add_parser("fetch", help="download fddXML.zip and build the records")
    checking = commands.add_parser("check", help="say whether the records are built")
    for command in (fetching, checking):
        command.add_argument("--data-dir", type=Path, default=None)
    fetching.add_argument("--cache-dir", type=Path, default=None)
    args = top.parse_args(argv)
    if args.command == "fetch":
        built = fetch(args.data_dir, args.cache_dir)
        sys.stdout.write(f"built {built.count} format descriptions, {built.snapshot_ref}\n")
        return 0
    found = problem(args.data_dir)
    sys.stdout.write(
        (found or f"built: {Release.read(args.data_dir or data_dir()).snapshot_ref}") + "\n"
    )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
