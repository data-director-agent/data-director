"""Which workspace members are published to a package index, and the bar they meet.

A member is published when its `pyproject.toml` names the indexes it goes to:

    [tool.data-director]
    publish = ["testpypi", "pypi"]

The setting moves with the member when it leaves the repository, and `release.yaml` reads it here
rather than naming packages itself ([Publishing](docs/specs/system.md#publishing)). An MCP server
also says `mcp-registry = true`: it is then published as an image on GHCR as well, and listed in
the MCP Registry from its `server.json` (`scripts/mcp_registry.py`). Six commands:

    python3 scripts/publishing.py check
        Each published member meets the bar that a script can check: a README and a licence
        file, its own release-please component, every first-party requirement bounded below and
        capped at the next breaking version of what is in the tree, and each of those published
        to the same indexes; for an MCP server, also its `server.json`, README and console
        script. One problem per line; exits 1 if there is any.

    python3 scripts/publishing.py targets < paths.json
        For release.yaml: from release-please's `paths_released` (a JSON list of member paths),
        prints `testpypi=[…]`, `pypi=[…]` and `all=[…]` (both together) for `$GITHUB_OUTPUT`, each
        entry an object with the index and the member's path, distribution name, version, import
        package and console script; and `mcp=[…]`, the released MCP servers, each with its path,
        distribution name, version and the arguments a client passes after `stdio`.

    python3 scripts/publishing.py bound
        For the release pull request, after release-please has raised versions: moves each cap
        (`<0.3`) that a first-party requirement's new version has reached to the next breaking
        version (`<0.4`). It never moves a lower bound. Prints each file it changes.

    python3 scripts/publishing.py names
        The file-name prefix of each published member's built distributions
        (`data_director_units`), one per line, so that CI can hold just those to the strict check.

    python3 scripts/publishing.py mcp-servers
        Every MCP server listed in the MCP Registry, as `targets` gives each under `mcp`, as one
        JSON list (`mcp-images.yml`).

    python3 scripts/publishing.py server-json PATH [--image REF]
        The entry to publish to the MCP Registry for the server in PATH: its `server.json`, with
        the image REF listed beside the PyPI package (`release.yaml`).

It needs only the standard library and Python 3.11, so it runs on a runner's own Python.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mcp_registry

ROOT = Path(__file__).resolve().parents[1]
INDEXES = ("testpypi", "pypi")
FIRST_PARTY = "data-director-"

# A requirement: its name, any extras, then its version specifiers, then any marker.
REQUIREMENT = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?P<extras>\[[^\]]*\])?\s*(?P<spec>[^;]*)(?P<marker>;.*)?$"
)


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def release_tuple(version: str) -> tuple[int, ...]:
    """The release segment of a version, as release-please (`0.2.0-alpha.3`) or PEP 440 writes it."""
    match = re.match(r"^\s*v?(\d+(?:\.\d+)*)", version)
    if match is None:
        raise ValueError(f"not a version: {version!r}")
    return tuple(int(part) for part in match.group(1).split("."))


def cap_for(version: str) -> str:
    """The first version that may break what is compatible with `version`.

    Before 1.0 a breaking change raises the minor version (RELEASING.md), so `0.2.x` is capped at
    `0.3`; from 1.0 it raises the major version, so `1.4.x` is capped at `2`.
    """
    release = (*release_tuple(version), 0, 0)
    major, minor = release[0], release[1]
    return f"0.{minor + 1}" if major == 0 else str(major + 1)


@dataclass(frozen=True)
class Requirement:
    text: str  # As written in pyproject.toml.
    name: str  # Normalised distribution name.
    lower: str | None  # The version after `>=`, if any.
    cap: str | None  # The version after `<`, if any.


def parse_requirement(text: str) -> Requirement:
    match = REQUIREMENT.match(text.strip())
    if match is None:
        raise ValueError(f"not a requirement: {text!r}")
    lower = cap = None
    for clause in (part.strip() for part in match.group("spec").split(",")):
        if clause.startswith(">="):
            lower = clause[2:].strip()
        elif clause.startswith("<") and not clause.startswith("<="):
            cap = clause[1:].strip()
    return Requirement(text=text, name=normalise(match.group("name")), lower=lower, cap=cap)


@dataclass
class Member:
    path: str  # From the root, such as `mcp-pid`.
    pyproject: Path
    project: dict[str, Any]
    tool: dict[str, Any] = field(default_factory=dict)
    wheel_packages: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return normalise(self.project["name"])

    @property
    def version(self) -> str:
        return str(self.project["version"])

    @property
    def indexes(self) -> list[str]:
        return list(self.tool.get("publish", []))

    @property
    def mcp_registry(self) -> bool:
        """Whether it is an MCP server with an image on GHCR and an entry in the MCP Registry."""
        return self.tool.get("mcp-registry") is True

    def requirements(self) -> list[Requirement]:
        """Its run-time requirements, extras included, as written."""
        texts = list(self.project.get("dependencies", []))
        for extra in self.project.get("optional-dependencies", {}).values():
            texts.extend(extra)
        return [parse_requirement(text) for text in texts]

    def first_party(self) -> list[Requirement]:
        return [req for req in self.requirements() if req.name.startswith(FIRST_PARTY)]


def members(root: Path = ROOT) -> dict[str, Member]:
    """Every workspace member, by normalised distribution name."""
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    found: dict[str, Member] = {}
    for pattern in config["tool"]["uv"]["workspace"]["members"]:
        for directory in sorted(root.glob(pattern)):
            pyproject = directory / "pyproject.toml"
            if not pyproject.is_file():
                continue
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            member = Member(
                path=directory.relative_to(root).as_posix(),
                pyproject=pyproject,
                project=data["project"],
                tool=data.get("tool", {}).get("data-director", {}),
                wheel_packages=[
                    Path(package).name
                    for package in data.get("tool", {})
                    .get("hatch", {})
                    .get("build", {})
                    .get("targets", {})
                    .get("wheel", {})
                    .get("packages", [])
                ],
            )
            found[member.name] = member
    return found


def _requirement_problems(member: Member, by_name: dict[str, Member]) -> list[str]:
    problems: list[str] = []
    for req in member.first_party():
        dependency = by_name.get(req.name)
        if dependency is None:
            problems.append(f"{member.path}: requires {req.name}, which is not a workspace member")
            continue
        expected = cap_for(dependency.version)
        if req.lower is None or req.cap != expected:
            problems.append(
                f"{member.path}: `{req.text}` needs a lower bound and the cap `<{expected}` "
                f"({req.name} is {dependency.version}); RELEASING.md, versions packages require"
            )
        missing = [index for index in member.indexes if index not in dependency.indexes]
        if missing:
            problems.append(
                f"{member.path}: requires {req.name}, which is not published to {', '.join(missing)}"
            )
    return problems


def problems(root: Path = ROOT) -> list[str]:
    """Each published member's shortfalls against the bar, one line each."""
    by_name = members(root)
    config = json.loads((root / "release-please-config.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / ".release-please-manifest.json").read_text(encoding="utf-8"))
    found: list[str] = []
    for member in by_name.values():
        if not member.indexes:
            continue
        unknown = [index for index in member.indexes if index not in INDEXES]
        if unknown:
            found.append(f"{member.path}: unknown index {', '.join(unknown)}; one of {INDEXES}")
        readme = member.project.get("readme")
        if not readme or not (member.pyproject.parent / str(readme)).is_file():
            found.append(f"{member.path}: no README named by `readme`")
        licences = member.project.get("license-files", [])
        present = [name for name in licences if (member.pyproject.parent / name).is_file()]
        if not member.project.get("license") or not licences or present != licences:
            found.append(f"{member.path}: needs `license` and an existing `license-files`")
        if member.path not in config["packages"] or member.path not in manifest:
            found.append(f"{member.path}: no release-please component, or no manifest version")
        found.extend(_requirement_problems(member, by_name))
        if member.mcp_registry:
            if "pypi" not in member.indexes:
                found.append(f"{member.path}: listed in the MCP Registry, so it must name pypi")
            found.extend(
                mcp_registry.problems(member.path, member.pyproject.parent, member.project)
            )
    return found


def mcp_entry(member: Member) -> dict[str, Any]:
    """What the workflows need to build, start and list an MCP server."""
    return {
        "path": member.path,
        "name": member.name,
        "version": member.version,
        "arguments": " ".join(mcp_registry.arguments(member.pyproject.parent)),
    }


def targets(paths: list[str], root: Path = ROOT) -> dict[str, list[dict[str, str]]]:
    """For each index, the released members published to it; under `all`, every one of them."""
    by_path = {member.path: member for member in members(root).values()}
    chosen: dict[str, list[dict[str, str]]] = {index: [] for index in INDEXES}
    for path in paths:
        member = by_path.get(path)
        if member is None:
            continue
        scripts = list(member.project.get("scripts", {}))
        entry = {
            "path": member.path,
            "name": member.name,
            "version": member.version,
            "package": member.wheel_packages[0] if member.wheel_packages else "",
            "script": scripts[0] if scripts else "",
        }
        for index in member.indexes:
            chosen.setdefault(index, []).append({"index": index, **entry})
    chosen["all"] = [entry for index in INDEXES for entry in chosen[index]]
    chosen["mcp"] = [
        mcp_entry(by_path[path]) for path in paths if path in by_path and by_path[path].mcp_registry
    ]
    return chosen


def bound(root: Path = ROOT) -> list[Path]:
    """Raise each cap that a first-party requirement's version has reached; the files changed."""
    by_name = members(root)
    changed: list[Path] = []
    for member in by_name.values():
        text = member.pyproject.read_text(encoding="utf-8")
        updated = text
        for req in member.first_party():
            dependency = by_name.get(req.name)
            if dependency is None or req.cap is None:
                continue
            if release_tuple(dependency.version) < release_tuple(req.cap):
                continue
            new = re.sub(
                r"<\s*" + re.escape(req.cap) + r"(?![\d.])",
                f"<{cap_for(dependency.version)}",
                req.text,
            )
            updated = updated.replace(f'"{req.text}"', f'"{new}"')
        if updated != text:
            member.pyproject.write_text(updated, encoding="utf-8")
            changed.append(member.pyproject)
    return changed


def _server_json(argv: list[str]) -> int:
    """`server-json PATH [--image REF]`."""
    if len(argv) not in (1, 3) or (len(argv) == 3 and argv[1] != "--image"):
        print(__doc__, file=sys.stderr)
        return 2
    image = argv[2] if len(argv) == 3 else None
    print(json.dumps(mcp_registry.release_entry(ROOT / argv[0], image), indent=2))
    return 0


def _check() -> int:
    found = problems()
    for line in found:
        print(line)
    return 1 if found else 0


def _targets() -> int:
    paths = json.loads(sys.stdin.read() or "[]")
    for index, entries in targets(paths).items():
        print(f"{index}={json.dumps(entries, separators=(',', ':'))}")
    return 0


def _names() -> int:
    for member in members().values():
        if member.indexes:
            print(member.name.replace("-", "_"))
    return 0


def _bound() -> int:
    for path in bound():
        print(path.relative_to(ROOT).as_posix())
    return 0


def _mcp_servers() -> int:
    servers = [mcp_entry(member) for member in members().values() if member.mcp_registry]
    print(json.dumps(servers, separators=(",", ":")))
    return 0


COMMANDS = {
    "check": _check,
    "targets": _targets,
    "names": _names,
    "bound": _bound,
    "mcp-servers": _mcp_servers,
}


def main(argv: list[str]) -> int:
    if argv[:1] == ["server-json"]:
        return _server_json(argv[1:])
    command = COMMANDS.get(argv[0]) if len(argv) == 1 else None
    if command is None:
        print(__doc__, file=sys.stderr)
        return 2
    return command()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
