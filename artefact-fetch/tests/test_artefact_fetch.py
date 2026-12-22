"""Fetching from each host through a mocked network, and archives that must not be unpacked."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from dd_artefact_fetch import Client, fetch, resolve
from dd_artefact_fetch.cli import main
from dd_artefact_fetch.unpack import UnsafeArchiveError, unpack

type Routes = dict[str, bytes | int | Callable[[], bytes | int]]


def client(routes: Routes) -> Client:
    """A client whose network answers each URL in `routes` with its bytes, or its status."""

    def handler(request: httpx.Request) -> httpx.Response:
        answer = routes.get(str(request.url), 404)
        if callable(answer):
            answer = answer()
        if isinstance(answer, int):
            return httpx.Response(answer)
        return httpx.Response(200, content=answer)

    return Client(transport=httpx.MockTransport(handler), waits=(0.0,), sleep=lambda _: None)


def as_json(value: object) -> bytes:
    return json.dumps(value).encode()


def md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def a_zip(members: dict[str, bytes], links: tuple[str, ...] = ()) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
        for name in links:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return buffer.getvalue()


def a_tarball(members: dict[str, bytes], link: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(link)
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
    return buffer.getvalue()


ZENODO = "https://zenodo.org/api/records/123"
README = b"# Data\n"
TABLE = b"a,b\n1,2\n"


def zenodo_record(files: dict[str, bytes], checksum: Callable[[bytes], str] = md5) -> Routes:
    entries = [
        {
            "key": name,
            "size": len(data),
            "checksum": f"md5:{checksum(data)}",
            "links": {"self": f"{ZENODO}/files/{name}/content"},
        }
        for name, data in files.items()
    ]
    routes: Routes = {ZENODO: as_json({"files": entries})}
    routes.update({f"{ZENODO}/files/{name}/content": data for name, data in files.items()})
    return routes


@pytest.mark.parametrize(
    ("identifier", "described"),
    [
        ("10.5281/zenodo.123", "zenodo:123"),
        ("https://doi.org/10.5281/ZENODO.123", "zenodo:123"),
        ("https://zenodo.org/records/123?preview=1", "zenodo:123"),
        ("10.6084/m9.figshare.456.v2", "figshare:456@2"),
        ("https://figshare.com/articles/dataset/Some_title/456", "figshare:456"),
        ("10.15131/shef.data.456", "figshare:456"),
        ("https://doi.org/10.15131/SHEF.DATA.456.v2", "figshare:456@2"),
        ("https://orda.shef.ac.uk/articles/dataset/Some_title/456", "figshare:456"),
        ("https://orda.shef.ac.uk/articles/dataset/Some_title/456/2", "figshare:456@2"),
        ("https://github.com/owner/repo", "github:owner/repo"),
        ("https://github.com/owner/repo.git", "github:owner/repo"),
        ("https://github.com/owner/repo/tree/v1.0", "github:owner/repo@v1.0"),
        ("https://github.com/owner/repo/releases/tag/v2", "github:owner/repo@v2"),
    ],
)
def test_identifiers_are_read_by_rule(identifier: str, described: str) -> None:
    source = resolve(identifier)
    assert source is not None and source.describe() == described


@pytest.mark.parametrize(
    "identifier",
    [
        "10.1000/xyz",
        "https://example.org/data",
        "",
        "10.15131/other.456",
        "https://orda.shef.ac.uk.example.org/articles/dataset/Some_title/456",
    ],
)
def test_an_identifier_no_rule_reads_is_unsupported(identifier: str, tmp_path: Path) -> None:
    assert resolve(identifier) is None
    result = fetch(identifier, tmp_path / "out", client=client({}))
    assert result.outcome == "unsupported" and not (tmp_path / "out").exists()


def test_a_zenodo_record_is_downloaded_checked_and_its_archive_unpacked(tmp_path: Path) -> None:
    code = a_zip({"code-v1/run.py": b"print(1)\n", "code-v1/README.md": README})
    routes = zenodo_record({"README.md": README, "table.csv": TABLE, "code.zip": code})
    result = fetch("10.5281/zenodo.123", tmp_path / "out", client=client(routes))
    assert result.outcome == "fetched", result.detail
    assert result.files == ["README.md", "code/README.md", "code/run.py", "table.csv"]
    assert result.unpacked == ["code.zip"]
    assert result.downloaded_bytes == len(README) + len(TABLE) + len(code)
    assert not any(p.name.endswith(".zip") for p in tmp_path.rglob("*"))


def test_a_github_repository_is_its_default_branch_unpacked_at_the_root(tmp_path: Path) -> None:
    tarball = a_tarball({"repo-main/README.md": README, "repo-main/src/a.py": b"x = 1\n"})
    routes: Routes = {
        "https://api.github.com/repos/owner/repo": as_json({"default_branch": "main"}),
        "https://codeload.github.com/owner/repo/tar.gz/main": tarball,
    }
    result = fetch("https://github.com/owner/repo", tmp_path / "out", client=client(routes))
    assert result.outcome == "fetched", result.detail
    assert result.files == ["README.md", "src/a.py"]
    assert result.source == "github:owner/repo@main"


def figshare_client(names: list[str], path: str = "456/versions/2") -> Client:
    """A figshare that lists `names` as its API does: 10 a page unless `page_size` asks for more,
    and an error above 1,000."""
    entries = [
        {
            "name": name,
            "size": len(TABLE),
            "computed_md5": md5(TABLE),
            "download_url": f"https://ndownloader.figshare.com/files/{number}",
        }
        for number, name in enumerate(names)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ndownloader.figshare.com":
            return httpx.Response(200, content=TABLE)
        if request.url.path != f"/v2/articles/{path}/files":
            return httpx.Response(404)
        size = int(request.url.params.get("page_size", 10))
        if size > 1000:
            return httpx.Response(400)
        start = (int(request.url.params.get("page", 1)) - 1) * size
        return httpx.Response(200, json=entries[start : start + size])

    return Client(transport=httpx.MockTransport(handler), waits=(0.0,), sleep=lambda _: None)


@pytest.mark.parametrize("doi", ["10.6084/m9.figshare.456.v2", "10.15131/shef.data.456.v2"])
def test_a_figshare_version_lists_that_versions_files(doi: str, tmp_path: Path) -> None:
    result = fetch(doi, tmp_path / "out", client=figshare_client(["table.csv"]))
    assert result.outcome == "fetched" and result.files == ["table.csv"]


@pytest.mark.parametrize("page_size", [4, 5, 1000])
def test_every_page_of_a_figshare_listing_is_read(
    page_size: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whether the files end within a page, at the end of one, or in the first."""
    monkeypatch.setattr("dd_artefact_fetch.hosts.FIGSHARE_PAGE", page_size)
    names = [f"table-{number:02}.csv" for number in range(15)]
    result = fetch("10.6084/m9.figshare.456.v2", tmp_path / "out", client=figshare_client(names))
    assert result.outcome == "fetched" and result.files == names


def test_a_figshare_listing_that_never_ends_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More pages than are read is a failure, never a part of the files reported as all."""
    monkeypatch.setattr("dd_artefact_fetch.hosts.FIGSHARE_PAGE", 1)
    monkeypatch.setattr("dd_artefact_fetch.hosts.FIGSHARE_MAX_PAGES", 2)
    names = ["a.csv", "b.csv", "c.csv"]
    result = fetch("10.6084/m9.figshare.456.v2", tmp_path / "out", client=figshare_client(names))
    assert result.outcome == "unavailable" and not (tmp_path / "out").exists()


def test_a_record_over_the_limit_is_refused_before_download(tmp_path: Path) -> None:
    asked: list[str] = []
    routes = zenodo_record({"table.csv": TABLE})
    content = f"{ZENODO}/files/table.csv/content"

    def counted() -> bytes:
        asked.append(content)
        return TABLE

    routes[content] = counted
    result = fetch("10.5281/zenodo.123", tmp_path / "out", max_bytes=3, client=client(routes))
    assert result.outcome == "too_large" and not asked
    assert not (tmp_path / "out").exists()


def test_a_download_larger_than_allowed_is_cut_off(tmp_path: Path) -> None:
    routes: Routes = {
        "https://api.github.com/repos/owner/repo": as_json({"default_branch": "main"}),
        "https://codeload.github.com/owner/repo/tar.gz/main": b"x" * 100,
    }
    result = fetch(
        "https://github.com/owner/repo", tmp_path / "out", max_bytes=10, client=client(routes)
    )
    assert result.outcome == "too_large" and not (tmp_path / "out").exists()


def test_a_checksum_that_differs_is_refused(tmp_path: Path) -> None:
    routes = zenodo_record({"table.csv": TABLE}, checksum=lambda _: "0" * 32)
    result = fetch("10.5281/zenodo.123", tmp_path / "out", client=client(routes))
    assert result.outcome == "checksum_mismatch" and not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "archive",
    [
        a_zip({"../escape.txt": b"x"}),
        a_zip({"/etc/cron.d/x": b"x"}),
        a_zip({"ok.txt": b"x"}, links=("link",)),
        a_tarball({"repo/ok.txt": b"x"}, link="repo/link"),
    ],
    ids=["dot-dot", "absolute", "zip-symlink", "tar-symlink"],
)
def test_an_unsafe_archive_is_refused_and_leaves_nothing(archive: bytes, tmp_path: Path) -> None:
    routes = zenodo_record({"bad.zip" if archive[:2] == b"PK" else "bad.tar.gz": archive})
    result = fetch("10.5281/zenodo.123", tmp_path / "out", client=client(routes))
    assert result.outcome == "unsafe_archive", result.detail
    assert list(tmp_path.iterdir()) == []


def test_an_archive_with_too_many_members_is_refused(tmp_path: Path) -> None:
    import dd_artefact_fetch.unpack as module

    archive = tmp_path / "many.zip"
    archive.write_bytes(a_zip({f"f{n}.txt": b"" for n in range(5)}))
    limit = module.MAX_MEMBERS
    module.MAX_MEMBERS = 3
    try:
        with pytest.raises(UnsafeArchiveError):
            unpack(archive, tmp_path / "out", 1000)
    finally:
        module.MAX_MEMBERS = limit
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    ("status", "outcome"), [(404, "not_found"), (410, "not_found"), (503, "unavailable")]
)
def test_a_host_that_fails_is_an_outcome(status: int, outcome: str, tmp_path: Path) -> None:
    result = fetch("10.5281/zenodo.123", tmp_path / "out", client=client({ZENODO: status}))
    assert result.outcome == outcome and result.detail


def test_a_record_with_no_files_is_empty(tmp_path: Path) -> None:
    result = fetch("10.5281/zenodo.123", tmp_path / "o", client=client({ZENODO: as_json({})}))
    assert result.outcome == "empty"


def test_a_busy_host_is_asked_again(tmp_path: Path) -> None:
    answers: list[bytes | int] = [503, as_json({"files": []})]
    routes: Routes = {ZENODO: lambda: answers.pop(0)}
    result = fetch("10.5281/zenodo.123", tmp_path / "o", client=client(routes))
    assert result.outcome == "empty"


def test_a_folder_that_exists_is_a_callers_mistake(tmp_path: Path) -> None:
    with pytest.raises(FileExistsError):
        fetch("10.5281/zenodo.123", tmp_path, client=client({}))


def test_the_command_refuses_a_folder_that_exists(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["10.5281/zenodo.123", str(tmp_path)])
