"""An MCP server's entry in the MCP Registry: its `server.json`, checked and made ready to publish.

Each server that declares the `mcp-registry` channel (`scripts/publishing.py`) commits a
`server.json` beside its `pyproject.toml`, in the registry's format
(https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json), with one PyPI
package that `uvx` starts over stdio. release-please keeps its versions with the package's
(`release-please-config.json`, `extra-files`). The registry checks that whoever publishes the
entry owns the package: its README on PyPI says `mcp-name: <name>`, and an image's
`io.modelcontextprotocol.server.name` label does the same (`docker/mcp.Dockerfile`).

`publishing.py check` reports what is wrong with an entry; `publishing.py server-json PATH
[--image REF]` prints the entry to publish, with the image when there is one, since an OCI
package names its tag in its identifier and so cannot be committed before the release.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SCHEMA = "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
NAMESPACE = "io.github.data-director-agent"
REPOSITORY = "https://github.com/data-director-agent/data-director"
IMAGES = "ghcr.io/data-director-agent"
DESCRIPTION_LIMIT = 100  # The registry refuses a longer description.


def name(path: str) -> str:
    """The registry name of the server in `path`, such as `io.github.data-director-agent/mcp-pid`."""
    return f"{NAMESPACE}/{path}"


def image(path: str, version: str) -> str:
    """The image reference for the server in `path` at `version`, as published to GHCR."""
    return f"{IMAGES}/{path}:{version}"


def load(where: Path) -> dict[str, Any] | None:
    """The committed `server.json` in `where`, or None if there is none."""
    file = where / "server.json"
    if not file.is_file():
        return None
    data = json.loads(file.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _pypi_package(entry: dict[str, Any]) -> dict[str, Any]:
    packages = [p for p in entry.get("packages", []) if p.get("registryType") == "pypi"]
    return packages[0] if len(packages) == 1 else {}


def problems(path: str, where: Path, project: dict[str, Any]) -> list[str]:
    """What stops the server in `where` from being listed, as `path: problem` lines."""
    entry = load(where)
    if entry is None:
        return [f"{path}: has no server.json"]
    distribution = project["name"]
    version = project["version"]
    package = _pypi_package(entry)
    expected = {
        "$schema": (entry.get("$schema"), SCHEMA),
        "name": (entry.get("name"), name(path)),
        "version": (entry.get("version"), version),
        "repository.url": (entry.get("repository", {}).get("url"), REPOSITORY),
        "repository.subfolder": (entry.get("repository", {}).get("subfolder"), path),
        "the pypi package's identifier": (package.get("identifier"), distribution),
        "the pypi package's version": (package.get("version"), version),
        "the pypi package's transport": (package.get("transport"), {"type": "stdio"}),
    }
    report = [
        f"{path}: server.json {key} is {found!r}, not {wanted!r}"
        for key, (found, wanted) in expected.items()
        if found != wanted
    ]
    if not package:
        report.append(f"{path}: server.json needs exactly one package with registryType pypi")
    description = entry.get("description")
    if not isinstance(description, str) or not 0 < len(description) <= DESCRIPTION_LIMIT:
        report.append(
            f"{path}: server.json description must be 1 to {DESCRIPTION_LIMIT} characters"
        )
    readme = where / "README.md"
    token = re.compile(rf"mcp-name: {re.escape(name(path))}(?=\s|<|-->|$)", re.MULTILINE)
    if not readme.is_file() or not token.search(readme.read_text(encoding="utf-8")):
        report.append(f"{path}: README.md does not say `mcp-name: {name(path)}`")
    if distribution not in project.get("scripts", {}):
        report.append(f"{path}: no console script named {distribution}, which `uvx` runs")
    return report


def arguments(where: Path) -> list[str]:
    """The arguments a client passes after `stdio` when it starts the server in `where` with no
    choice of its own: the defaults of the PyPI package's other positional arguments."""
    entry = load(where) or {}
    return [
        str(argument.get("default", argument.get("value", "")))
        for argument in _pypi_package(entry).get("packageArguments", [])
        if argument.get("type") == "positional" and argument.get("value") != "stdio"
    ]


def release_entry(where: Path, image_ref: str | None = None) -> dict[str, Any]:
    """The `server.json` to publish for the server in `where`: the committed one, with an OCI
    package for `image_ref` beside the PyPI one when there is an image."""
    entry = load(where)
    if entry is None:
        raise FileNotFoundError(where / "server.json")
    if image_ref is not None:
        package = _pypi_package(entry)
        oci = {
            "registryType": "oci",
            "identifier": image_ref,
            "transport": {"type": "stdio"},
        }
        # The image's entrypoint is the server's command with `stdio`, so it takes the package's
        # other positional arguments; `--local` would check folders inside the container.
        arguments = [
            a
            for a in package.get("packageArguments", [])
            if a.get("type") == "positional" and a.get("value") != "stdio"
        ]
        if arguments:
            oci["packageArguments"] = arguments
        if package.get("environmentVariables"):
            oci["environmentVariables"] = package["environmentVariables"]
        entry["packages"] = [*entry.get("packages", []), oci]
    return entry
