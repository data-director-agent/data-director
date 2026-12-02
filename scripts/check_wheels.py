"""Check that each built wheel installs on its own and imports.

The uv workspace installs every member together, so a package that imports a library it does not
declare still passes the test suite. This script installs each wheel in `DIST` into a fresh
virtual environment, with only what the wheel declares (other workspace members are found among
the wheels beside it), and imports every top-level package the wheel contains.

    uv build --all-packages -o dist && uv run python scripts/check_wheels.py dist

With `--index-url`, it checks what was published instead: each wheel's distribution is installed
at the wheel's version from that index, with its requirements from the indexes too, and the
packages the wheel contains are imported. `release.yaml` runs it after each upload, retrying while
the index catches up. An `--extra-index-url` is asked first for each package, and the index is used
for a version it does not have (uv's `unsafe-first-match`), so that a TestPyPI check takes every
third-party requirement from PyPI:

    uv run python scripts/check_wheels.py dist --index-url https://test.pypi.org/simple/ \
        --extra-index-url https://pypi.org/simple/

It exits 1 if any wheel fails to install or import, after checking every wheel.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

# How often, and how far apart, an install from an index is tried before it counts as failed: a
# new upload can take a few minutes to appear in the index's simple API.
ATTEMPTS = 6
WAIT_SECONDS = 30.0


def top_level_packages(wheel: Path) -> list[str]:
    """The importable packages at the root of `wheel`."""
    with zipfile.ZipFile(wheel) as zf:
        names = zf.namelist()
    return sorted(
        {n.split("/", 1)[0] for n in names if n.count("/") == 1 and n.endswith("/__init__.py")}
    )


def published_requirement(wheel: Path) -> str:
    """`name==version` for the distribution and version a wheel's file name gives."""
    name, version = wheel.name.split("-")[:2]
    return f"{name}=={version}"


def install_source(
    wheel: Path, dist: Path, index_url: str | None, extra_index_url: str | None
) -> list[str]:
    """The arguments to `uv pip install` that install `wheel`, or its published form."""
    if index_url is None:
        return ["--find-links", str(dist), str(wheel)]
    indexes = ["--refresh", "--index-url", index_url, "--index-strategy", "unsafe-first-match"]
    if extra_index_url is not None:
        indexes += ["--extra-index-url", extra_index_url]
    return [*indexes, published_requirement(wheel)]


def _run(step: list[str], attempts: int) -> str | None:
    """None once `step` succeeds, within `attempts` tries; else its last error."""
    for attempt in range(attempts):
        if attempt:
            time.sleep(WAIT_SECONDS)
        run = subprocess.run(step, capture_output=True, text=True, check=False)
        if run.returncode == 0:
            return None
    return f"`{' '.join(step[:3])} …` failed:\n{run.stderr.strip()}"


def check(
    wheel: Path,
    dist: Path,
    uv: str,
    index_url: str | None = None,
    extra_index_url: str | None = None,
) -> str | None:
    """None if `wheel` (or its published form) installs alone and its packages import."""
    packages = top_level_packages(wheel)
    if not packages:
        return "contains no package"
    source = install_source(wheel, dist, index_url, extra_index_url)
    with tempfile.TemporaryDirectory(prefix="dd-wheel-") as tmp:
        venv = Path(tmp) / "venv"
        python = venv / "bin" / "python"
        # The interpreter running this script, so the wheel's requires-python is honoured.
        steps = [
            ([uv, "venv", "--quiet", "--python", sys.executable, str(venv)], 1),
            ([uv, "pip", "install", "--quiet", "--python", str(python), *source],
             1 if index_url is None else ATTEMPTS),
            ([str(python), "-c", "; ".join(f"import {p}" for p in packages)], 1),
        ]  # fmt: skip
        for step, attempts in steps:
            problem = _run(step, attempts)
            if problem is not None:
                return problem
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("dist", type=Path, help="the directory holding the built wheels")
    parser.add_argument("--index-url", help="check the wheels' published forms on this index")
    parser.add_argument("--extra-index-url", help="an index asked first, with --index-url")
    args = parser.parse_args(argv)
    if args.extra_index_url is not None and args.index_url is None:
        parser.error("--extra-index-url needs --index-url")
    dist = args.dist.resolve()
    wheels = sorted(dist.glob("*.whl"))
    uv = shutil.which("uv")
    if not wheels or uv is None:
        print(f"no wheels in {dist}" if not wheels else "uv is not on PATH", file=sys.stderr)
        return 2
    failed = 0
    for wheel in wheels:
        problem = check(wheel, dist, uv, args.index_url, args.extra_index_url)
        print(
            f"{'FAIL' if problem else 'ok'}    {wheel.name}" + (f"\n{problem}" if problem else "")
        )
        failed += problem is not None
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
