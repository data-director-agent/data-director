"""scripts/publishing.py: which members are published, the bar they meet, and the caps it moves."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import publishing  # noqa: E402


def _member(
    root: Path,
    path: str,
    version: str,
    *,
    dependencies: tuple[str, ...] = (),
    publish: tuple[str, ...] = (),
    script: str = "",
) -> None:
    directory = root / path
    package = "dd_" + path.replace("-", "_")
    (directory / "src" / package).mkdir(parents=True)
    (directory / "README.md").write_text("# A member\n", encoding="utf-8")
    (directory / "LICENSE").write_text("MIT\n", encoding="utf-8")
    lines = [
        "[project]",
        f'name = "data-director-{path}"',
        f'version = "{version}"',
        'readme = "README.md"',
        'license = "MIT"',
        'license-files = ["LICENSE"]',
        f"dependencies = {json.dumps(list(dependencies))}",
    ]
    if script:
        lines += ["", "[project.scripts]", f'{script} = "{package}:main"']
    lines += ["", "[tool.hatch.build.targets.wheel]", f'packages = ["src/{package}"]']
    if publish:
        lines += ["", "[tool.data-director]", f"publish = {json.dumps(list(publish))}"]
    (directory / "pyproject.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A library on both indexes, a server that requires it, and a member published nowhere."""
    _member(tmp_path, "lib", "0.1.0-alpha.3", publish=("testpypi", "pypi"))
    _member(
        tmp_path,
        "server",
        "0.2.0-alpha.1",
        dependencies=("data-director-lib>=0.1.0a0,<0.2", "httpx>=0.28"),
        publish=("testpypi", "pypi"),
        script="dd-server",
    )
    _member(tmp_path, "app", "0.3.0-alpha.0", dependencies=("data-director-server",))
    paths = ["lib", "server", "app"]
    (tmp_path / "pyproject.toml").write_text(
        f"[tool.uv.workspace]\nmembers = {json.dumps(paths)}\n", encoding="utf-8"
    )
    config = {"packages": {path: {"component": path} for path in paths}}
    (tmp_path / "release-please-config.json").write_text(json.dumps(config), encoding="utf-8")
    manifest = {"lib": "0.1.0-alpha.3", "server": "0.2.0-alpha.1", "app": "0.3.0-alpha.0"}
    (tmp_path / ".release-please-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_the_repository_passes() -> None:
    assert publishing.problems() == []


def test_a_well_formed_workspace_passes(workspace: Path) -> None:
    assert publishing.problems(workspace) == []


@pytest.mark.parametrize(
    ("version", "cap"),
    [("0.1.0-alpha.3", "0.2"), ("0.2.0a0", "0.3"), ("1.4.2", "2"), ("v0.9.1", "0.10")],
)
def test_the_cap_is_the_next_breaking_version(version: str, cap: str) -> None:
    assert publishing.cap_for(version) == cap


@pytest.mark.parametrize(
    "requirement",
    ["data-director-lib", "data-director-lib>=0.1.0a0", "data-director-lib>=0.1.0a0,<0.3"],
)
def test_an_unbounded_or_wrongly_capped_requirement_fails(
    workspace: Path, requirement: str
) -> None:
    _edit(workspace / "server" / "pyproject.toml", "data-director-lib>=0.1.0a0,<0.2", requirement)
    found = publishing.problems(workspace)
    assert found
    assert all(line.startswith("server:") for line in found)


def test_a_requirement_not_on_the_same_index_fails(workspace: Path) -> None:
    _edit(workspace / "lib" / "pyproject.toml", '["testpypi", "pypi"]', '["testpypi"]')
    found = publishing.problems(workspace)
    assert found
    assert all(line.startswith("server:") for line in found)


def test_a_member_without_a_component_or_readme_fails(workspace: Path) -> None:
    (workspace / "lib" / "README.md").unlink()
    _edit(workspace / ".release-please-manifest.json", '"lib": "0.1.0-alpha.3", ', "")
    found = publishing.problems(workspace)
    assert found
    assert all(line.startswith("lib:") for line in found)


def test_a_member_published_nowhere_is_not_held_to_the_bar(workspace: Path) -> None:
    (workspace / "app" / "README.md").unlink()
    assert publishing.problems(workspace) == []


def test_targets_lists_each_released_member_under_each_of_its_indexes(workspace: Path) -> None:
    chosen = publishing.targets(["server", "app"], workspace)
    assert [entry["path"] for entry in chosen["testpypi"]] == ["server"]
    assert [entry["path"] for entry in chosen["pypi"]] == ["server"]
    assert [entry["index"] for entry in chosen["all"]] == ["testpypi", "pypi"]
    entry = chosen["pypi"][0]
    assert entry["name"] == "data-director-server"
    assert entry["version"] == "0.2.0-alpha.1"
    assert entry["package"] == "dd_server"
    assert entry["script"] == "dd-server"


def test_targets_is_empty_when_nothing_published_was_released(workspace: Path) -> None:
    assert publishing.targets(["app"], workspace) == {"testpypi": [], "pypi": [], "all": []}


def test_bound_moves_a_cap_a_release_has_reached(workspace: Path) -> None:
    _edit(workspace / "lib" / "pyproject.toml", "0.1.0-alpha.3", "0.2.0-alpha.0")
    changed = publishing.bound(workspace)
    assert changed == [workspace / "server" / "pyproject.toml"]
    server = publishing.members(workspace)["data-director-server"]
    (requirement,) = server.first_party()
    assert (requirement.lower, requirement.cap) == ("0.1.0a0", "0.3")
    assert publishing.problems(workspace) == []


def test_bound_leaves_a_cap_that_has_not_been_reached(workspace: Path) -> None:
    _edit(workspace / "lib" / "pyproject.toml", "0.1.0-alpha.3", "0.1.0-alpha.4")
    assert publishing.bound(workspace) == []
