"""The publishing configuration in scripts/publishing.py and scripts/mcp_registry.py, and
check_wheels.py's published form."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import check_wheels as cw  # noqa: E402
import mcp_registry as mcp  # noqa: E402
import publishing as pub  # noqa: E402

LIBRARY = "units"


def test_the_repository_passes() -> None:
    assert pub.problems() == []


def test_every_index_bound_for_pypi_is_rehearsed_on_testpypi() -> None:
    for item in pub.publications():
        if "pypi" in item.channels:
            assert "testpypi" in item.channels, item.path


def test_targets_keeps_only_released_paths_that_declare_the_channel() -> None:
    declared = {item.path for item in pub.publications() if "pypi" in item.channels}
    undeclared = next(item.path for item in pub.publications() if not item.channels)
    released = [*sorted(declared)[:2], undeclared]
    assert pub.targets("pypi", released) == sorted(declared)[:2]
    assert pub.targets("pypi", []) == []


def test_the_cli_prints_targets_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert pub.main(["targets", "--channel", "testpypi", "--released", f'["{LIBRARY}"]']) == 0
    assert json.loads(capsys.readouterr().out) == [LIBRARY]


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A copy of the files the check reads: root configuration and every member's pyproject."""
    for name in ("pyproject.toml", "release-please-config.json", ".release-please-manifest.json"):
        shutil.copy(ROOT / name, tmp_path / name)
    for item in pub.publications():
        source = ROOT / item.path
        target = tmp_path / item.path
        target.mkdir(parents=True)
        for name in ("pyproject.toml", "README.md", "LICENSE", "server.json"):
            if (source / name).is_file():
                shutil.copy(source / name, target / name)
        package = next(source.glob("src/*/__init__.py")).parent.name
        (target / "src" / package).mkdir(parents=True)
        (target / "src" / package / "__init__.py").touch()
    return tmp_path


def _set_channels(workspace: Path, path: str, channels: list[str]) -> None:
    project = workspace / path / "pyproject.toml"
    text = project.read_text(encoding="utf-8")
    head = text.split("[tool.data-director.publish]", 1)[0]
    project.write_text(
        head + f"[tool.data-director.publish]\nchannels = {json.dumps(channels)}\n",
        encoding="utf-8",
    )


def test_the_copied_workspace_passes(workspace: Path) -> None:
    assert pub.problems(workspace) == []


def test_pypi_without_testpypi_is_reported(workspace: Path) -> None:
    _set_channels(workspace, LIBRARY, ["pypi"])
    assert any(line.startswith(f"{LIBRARY}:") for line in pub.problems(workspace))


def test_an_unknown_channel_is_reported(workspace: Path) -> None:
    _set_channels(workspace, LIBRARY, ["testpypi", "conda"])
    assert any(line.startswith(f"{LIBRARY}:") for line in pub.problems(workspace))


def test_a_member_without_a_release_component_is_reported(workspace: Path) -> None:
    config = workspace / "release-please-config.json"
    data = json.loads(config.read_text(encoding="utf-8"))
    del data["packages"][LIBRARY]
    config.write_text(json.dumps(data), encoding="utf-8")
    assert any(line.startswith(f"{LIBRARY}:") for line in pub.problems(workspace))


def test_a_member_without_a_readme_is_reported(workspace: Path) -> None:
    (workspace / LIBRARY / "README.md").unlink()
    assert any(line.startswith(f"{LIBRARY}:") for line in pub.problems(workspace))


def test_a_requirement_not_published_to_the_same_index_is_reported(workspace: Path) -> None:
    item = next(item for item in pub.publications(workspace) if item.requires)
    _set_channels(workspace, item.path, ["testpypi", "pypi"])
    for other in pub.publications(workspace):
        if other.distribution in item.requires:
            _set_channels(workspace, other.path, [])
    assert any(line.startswith(f"{item.path}:") for line in pub.problems(workspace))


def test_built_files_are_those_of_publishing_members(tmp_path: Path) -> None:
    published = next(item for item in pub.publications() if item.channels)
    unpublished = next(item for item in pub.publications() if not item.channels)
    names = []
    for item in (published, unpublished):
        stem = item.distribution.replace("-", "_")
        names += [f"{stem}-0.1.0a0-py3-none-any.whl", f"{stem}-0.1.0a0.tar.gz"]
    for name in names:
        (tmp_path / name).touch()
    stem = published.distribution.replace("-", "_")
    assert {path.name for path in pub.built_files(tmp_path)} == {
        f"{stem}-0.1.0a0-py3-none-any.whl",
        f"{stem}-0.1.0a0.tar.gz",
    }


def test_a_published_wheel_is_installed_by_name_and_version_from_the_index() -> None:
    wheel = Path("dist/data_director_units-0.1.0a0-py3-none-any.whl")
    source = cw.install_source(wheel, Path("dist"), "https://test.pypi.org/simple/", None)
    assert source[-1] == "data_director_units==0.1.0a0"
    assert "--find-links" not in source
    assert source[source.index("--index-url") + 1] == "https://test.pypi.org/simple/"


def test_a_local_wheel_is_installed_from_the_dist_directory() -> None:
    wheel = Path("dist/data_director_units-0.1.0a0-py3-none-any.whl")
    assert cw.install_source(wheel, Path("dist"), None, None) == [
        "--find-links",
        "dist",
        str(wheel),
    ]


def test_an_extra_index_without_an_index_is_refused() -> None:
    with pytest.raises(SystemExit):
        cw.main(["dist", "--extra-index-url", "https://pypi.org/simple/"])


# --- MCP Registry entries (scripts/mcp_registry.py) -------------------------------------------

SERVER = "mcp-spdx"


@pytest.fixture
def mcp_workspace(workspace: Path) -> Path:
    """The copied workspace, which holds every MCP server's server.json."""
    return workspace


def _edit_entry(workspace: Path, change: dict[str, object]) -> None:
    file = workspace / SERVER / "server.json"
    entry = json.loads(file.read_text(encoding="utf-8"))
    entry.update(change)
    file.write_text(json.dumps(entry), encoding="utf-8")


def test_every_server_with_an_image_is_listed() -> None:
    for item in pub.publications():
        if "ghcr" in item.channels:
            assert "mcp-registry" in item.channels, item.path


def test_the_copied_servers_pass(mcp_workspace: Path) -> None:
    assert pub.problems(mcp_workspace) == []


def test_a_server_without_an_entry_is_reported(mcp_workspace: Path) -> None:
    (mcp_workspace / SERVER / "server.json").unlink()
    assert any(line.startswith(f"{SERVER}:") for line in pub.problems(mcp_workspace))


@pytest.mark.parametrize(
    "change",
    [
        {"version": "9.9.9"},
        {"name": "io.github.someone-else/mcp-spdx"},
        {"description": "x" * (mcp.DESCRIPTION_LIMIT + 1)},
        {"packages": []},
    ],
)
def test_a_wrong_entry_is_reported(mcp_workspace: Path, change: dict[str, object]) -> None:
    _edit_entry(mcp_workspace, change)
    assert any(line.startswith(f"{SERVER}:") for line in pub.problems(mcp_workspace))


def test_a_readme_without_the_ownership_line_is_reported(mcp_workspace: Path) -> None:
    readme = mcp_workspace / SERVER / "README.md"
    text = readme.read_text(encoding="utf-8").replace("mcp-name:", "name:")
    readme.write_text(text, encoding="utf-8")
    assert any(line.startswith(f"{SERVER}:") for line in pub.problems(mcp_workspace))


def test_the_released_entry_lists_the_image_beside_the_package() -> None:
    reference = mcp.image("mcp-pid", "1.2.3")
    entry = mcp.release_entry(ROOT / "mcp-pid", reference)
    kinds = {package["registryType"]: package for package in entry["packages"]}
    assert set(kinds) == {"pypi", "oci"}
    assert kinds["oci"]["identifier"] == reference
    assert "version" not in kinds["oci"]
    arguments = kinds["oci"].get("packageArguments", [])
    assert all(argument.get("value") != "stdio" for argument in arguments)
    assert all(argument["type"] == "positional" for argument in arguments)


def test_the_released_entry_without_an_image_is_the_committed_one() -> None:
    committed = json.loads((ROOT / SERVER / "server.json").read_text(encoding="utf-8"))
    assert mcp.release_entry(ROOT / SERVER) == committed


def test_all_lists_every_member_that_declares_the_channel(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert pub.main(["targets", "--channel", "ghcr", "--all"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert set(listed) == {item.path for item in pub.publications() if "ghcr" in item.channels}
