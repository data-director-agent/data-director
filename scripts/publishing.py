"""Which workspace members are published to which package index, and whether each meets the bar.

A member opts in to publication in its own `pyproject.toml`, so that moving it out of this
repository is still a copy:

    [tool.data-director.publish]
    channels = ["testpypi", "pypi"]

`docs/specs/system.md` (Publishing) decides which assets go where and the bar each meets before it
is first published; `RELEASING.md` has the jobs. The channels are TestPyPI and PyPI, GHCR for an
MCP server's image, and the MCP Registry for an MCP server's entry (`scripts/mcp_registry.py`).
Three commands:

    publishing.py targets --channel pypi --released '["units", "app"]'
        The JSON list of the released paths that declare the channel (`release.yaml`); with
        `--all` instead of `--released`, of every member that does (`mcp-images.yml`).
    publishing.py check [--dist dist]
        Checks the bar every publishing member can be checked for before it is built: a README
        and licence, its own release-please component, and only first-party requirements that are
        published on the same channel. With `--dist`, then prints the built files of the
        publishing members, one per line, for `twine check --strict`. For a member listed in the
        MCP Registry, it also checks its `server.json`.
    publishing.py server-json PATH [--image REF]
        The `server.json` to publish for the MCP server in PATH (`release.yaml`).

    uv run --no-project --python 3.14 scripts/publishing.py check

`check` prints one problem per line and exits 1 if there is any.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mcp_registry
from check_members import ROOT, _requirement_name, members

# The channels a member may be published to, each with the ones it must also be published to:
# every release reaches PyPI only after the same build has been rehearsed on TestPyPI; an entry in
# the MCP Registry names a package on PyPI; and an MCP server's image is listed in its entry.
CHANNELS: dict[str, frozenset[str]] = {
    "testpypi": frozenset(),
    "pypi": frozenset({"testpypi"}),
    "mcp-registry": frozenset({"pypi"}),
    "ghcr": frozenset({"mcp-registry"}),
}
# The channels a requirement must be on too, since an installer fetches it from the same index.
INDEXES = frozenset({"testpypi", "pypi"})


@dataclass(frozen=True)
class Publication:
    path: str  # The member's directory, from the root, such as `units`.
    distribution: str  # Its `[project].name`.
    version: str  # Its `[project].version`, as release-please writes it.
    channels: frozenset[str]
    requires: frozenset[str]  # The first-party distributions it requires at run time.
    project: dict[str, Any]  # Its whole `[project]` table.


def publications(root: Path = ROOT) -> list[Publication]:
    """Every workspace member, with the channels it declares (none for most)."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    found = members(root, config)
    first_party = {member.distribution for member in found}
    result: list[Publication] = []
    for member in found:
        data = tomllib.loads((root / member.path / "pyproject.toml").read_text(encoding="utf-8"))
        project = data["project"]
        publish = data.get("tool", {}).get("data-director", {}).get("publish", {})
        requires = {_requirement_name(item) for item in project.get("dependencies", [])}
        result.append(
            Publication(
                path=member.path,
                distribution=member.distribution,
                version=project["version"],
                channels=frozenset(publish.get("channels", [])),
                requires=frozenset(requires & first_party),
                project=project,
            )
        )
    return result


def targets(channel: str, released: list[str], root: Path = ROOT) -> list[str]:
    """The paths among `released` that are published to `channel`, in the order given."""
    published = {item.path for item in publications(root) if channel in item.channels}
    return [path for path in released if path in published]


def _bar_problems(item: Publication, root: Path, components: dict[str, Any]) -> list[str]:
    where = root / item.path
    report: list[str] = []
    unknown = item.channels - CHANNELS.keys()
    report += [f"{item.path}: unknown channel {name!r}" for name in sorted(unknown)]
    for channel in sorted(item.channels & CHANNELS.keys()):
        report += [
            f"{item.path}: published to {channel} but not to {needed}"
            for needed in sorted(CHANNELS[channel] - item.channels)
        ]
    for key in ("description", "readme", "license", "license-files", "urls"):
        if not item.project.get(key):
            report.append(f"{item.path}: [project].{key} is not set")
    if not (where / "README.md").is_file():
        report.append(f"{item.path}: has no README.md")
    report += [
        f"{item.path}: has no licence file {name}"
        for name in item.project.get("license-files", [])
        if not (where / name).is_file()
    ]
    if item.path not in components["packages"]:
        report.append(f"{item.path}: has no release-please component (release-please-config.json)")
    return report


def problems(root: Path = ROOT) -> list[str]:
    """What stops a member that declares a channel from meeting the bar for publishing."""
    found = publications(root)
    channels_of = {item.distribution: item.channels for item in found}
    components = json.loads((root / "release-please-config.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / ".release-please-manifest.json").read_text(encoding="utf-8"))
    report: list[str] = []
    for item in found:
        if not item.channels:
            continue
        report += _bar_problems(item, root, components)
        if "mcp-registry" in item.channels:
            report += mcp_registry.problems(item.path, root / item.path, item.project)
        if manifest.get(item.path) != item.version:
            report.append(
                f"{item.path}: version {item.version} is not the one in .release-please-manifest.json"
            )
        for requirement in sorted(item.requires):
            missing = (item.channels & INDEXES) - channels_of[requirement]
            report += [
                f"{item.path}: requires {requirement}, which is not published to {channel}"
                for channel in sorted(missing)
            ]
    return report


def built_files(dist: Path, root: Path = ROOT) -> list[Path]:
    """The wheels and sdists in `dist` of the members that declare a channel."""
    names = {
        re.sub(r"[-_.]+", "_", item.distribution).lower()
        for item in publications(root)
        if item.channels
    }
    return sorted(
        path
        for path in dist.iterdir()
        if path.suffix in {".whl", ".gz"} and path.name.split("-", 1)[0].lower() in names
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    choose = commands.add_parser("targets", help="the released paths published to a channel")
    choose.add_argument("--channel", required=True, choices=sorted(CHANNELS))
    chosen = choose.add_mutually_exclusive_group()
    chosen.add_argument("--released", default="[]", help="release-please's paths_released")
    chosen.add_argument("--all", action="store_true", help="every member, released or not")
    check = commands.add_parser("check", help="check the bar for publishing")
    check.add_argument("--dist", type=Path, help="then print the publishing members' built files")
    entry = commands.add_parser("server-json", help="the MCP Registry entry to publish")
    entry.add_argument("path", help="the MCP server's directory, such as mcp-spdx")
    entry.add_argument("--image", help="the image reference to list beside the PyPI package")
    args = parser.parse_args(argv)
    if args.command == "targets":
        released = (
            [item.path for item in publications()]
            if args.all
            else json.loads(args.released or "[]")
        )
        print(json.dumps(targets(args.channel, released)))
        return 0
    if args.command == "server-json":
        print(json.dumps(mcp_registry.release_entry(ROOT / args.path, args.image), indent=2))
        return 0
    report = problems()
    for line in report:
        print(line, file=sys.stderr)
    if report:
        print(f"{len(report)} publishing problem(s); see RELEASING.md", file=sys.stderr)
        return 1
    if args.dist is not None:
        files = built_files(args.dist)
        if not files:
            print(f"no built files of a publishing member in {args.dist}", file=sys.stderr)
            return 1
        print("\n".join(str(path) for path in files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
