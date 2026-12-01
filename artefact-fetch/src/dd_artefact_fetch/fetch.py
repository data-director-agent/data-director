"""An artefact's files, downloaded into a new folder: the outcome says what happened.

The folder must not exist yet, so nothing already there is overwritten or mixed in. When the host
declares sizes, a record larger than `max_bytes` is refused before anything is downloaded; each
download is also counted as it arrives, since a declared size may be wrong or missing. A file with
a published MD5 checksum is checked against it. Archives (`.zip`, `.tar.gz`, `.tgz`, `.tar`) are
unpacked in place of the file (unpack.py), so that a checker reads what they hold: a GitHub
tarball into the folder's root, any other archive into a folder named after it. Either way, a
single top directory that holds everything (as GitHub's archives have) is left out.

On any outcome but `fetched`, the folder is removed, so a failed fetch leaves nothing behind.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import httpx

from dd_artefact_fetch import unpack
from dd_artefact_fetch.hosts import Client, HostError, Listing, NotFoundError, RemoteFile, listing
from dd_artefact_fetch.sources import Source, resolve

type Outcome = Literal[
    "fetched",
    "unsupported",
    "not_found",
    "too_large",
    "checksum_mismatch",
    "unsafe_archive",
    "unavailable",
    "empty",
]

DEFAULT_MAX_BYTES = 200 * 1024 * 1024
CHUNK = 1 << 20


@dataclass
class FetchResult:
    outcome: Outcome
    identifier: str
    source: str | None = None
    """The host and record, such as `zenodo:123` or `github:owner/repo@main`."""
    files: list[str] = field(default_factory=list)
    """The files in the folder, relative to it, sorted."""
    downloaded_bytes: int = 0
    unpacked: list[str] = field(default_factory=list)
    """The archives that were unpacked, by their names on the host."""
    detail: str | None = None
    """Why, for any outcome but `fetched`: which file, or which host and status."""

    def document(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "identifier": self.identifier,
            "source": self.source,
            "files": self.files,
            "downloaded_bytes": self.downloaded_bytes,
            "unpacked": self.unpacked,
            "detail": self.detail,
        }


class _RefusedError(Exception):
    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail = detail


def fetch(
    identifier: str,
    into: Path,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    client: Client | None = None,
) -> FetchResult:
    """Download the artefact `identifier` names into the new folder `into`."""
    if into.exists():
        raise FileExistsError(into)  # a caller's mistake, not the artefact's
    source = resolve(identifier)
    if source is None:
        return FetchResult("unsupported", identifier, detail="no host here reads this identifier")
    result = FetchResult("fetched", identifier, source.describe())
    own_client = client is None
    client = client or Client()
    into.mkdir(parents=True)
    try:
        _fetch_into(client, source, into, max_bytes, result)
    except _RefusedError as refused:
        result.outcome, result.detail = refused.outcome, refused.detail
    except NotFoundError:
        result.outcome, result.detail = "not_found", f"{source.host} holds no such record"
    except HostError as exc:
        result.outcome, result.detail = "unavailable", str(exc)
    except httpx.HTTPError as exc:
        result.outcome, result.detail = "unavailable", f"{source.host}: {type(exc).__name__}"
    finally:
        if own_client:
            client.close()
    if result.outcome != "fetched":
        unpack.remove(into)
        result.files = []
        return result
    result.files = sorted(p.relative_to(into).as_posix() for p in into.rglob("*") if p.is_file())
    return result


def _fetch_into(
    client: Client, source: Source, into: Path, max_bytes: int, result: FetchResult
) -> None:
    found = listing(client, source)
    if found.version and not source.version:
        result.source = replace(source, version=found.version).describe()
    if not found.files:
        raise _RefusedError("empty", f"{source.describe()} lists no files")
    declared = sum(f.size or 0 for f in found.files)
    if declared > max_bytes:
        raise _RefusedError("too_large", f"{declared} bytes declared, over the {max_bytes} allowed")
    for remote in found.files:
        _one(client, source, found, remote, into, max_bytes, result)


def _one(
    client: Client,
    source: Source,
    found: Listing,
    remote: RemoteFile,
    into: Path,
    max_bytes: int,
    result: FetchResult,
) -> None:
    name = PurePosixPath(remote.name.replace("\\", "/")).name
    if not name or name in (".", ".."):
        raise _RefusedError("unsafe_archive", f"a file name that cannot be used: {remote.name!r}")
    # An archive is downloaded beside the folder, so that what it holds is all the folder holds.
    archive = unpack.is_archive(name)
    target = into.parent / f".{into.name}.{name}" if archive else into / name
    try:
        result.downloaded_bytes += _download(
            client, source.host, remote, target, max_bytes - result.downloaded_bytes
        )
        if archive:
            place = into if found.whole_archive else into / _stem(name)
            remaining = max_bytes - _size_of(into)
            unpack.unpack(target, place, remaining, strip_top=True)
            result.unpacked.append(remote.name)
    except unpack.TooLargeError as exc:
        raise _RefusedError("too_large", f"{remote.name}: {exc}") from None
    except unpack.UnsafeArchiveError as exc:
        raise _RefusedError("unsafe_archive", f"{remote.name}: {exc}") from None
    finally:
        if archive:
            target.unlink(missing_ok=True)


def _stem(name: str) -> str:
    lower = name.lower()
    for suffix in unpack.ARCHIVE_SUFFIXES:
        if lower.endswith(suffix):
            return name[: -len(suffix)] or "archive"
    return name  # pragma: no cover - only archives reach here


def _size_of(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def _download(client: Client, host: str, remote: RemoteFile, target: Path, budget: int) -> int:
    digest = hashlib.md5(usedforsecurity=False)
    written = 0
    with client.stream(remote.url, host) as resp, target.open("xb") as out:
        for chunk in resp.iter_bytes(CHUNK):
            written += len(chunk)
            if written > budget:
                raise _RefusedError("too_large", f"{remote.name}: over the bytes allowed")
            digest.update(chunk)
            out.write(chunk)
    if remote.md5 and digest.hexdigest() != remote.md5:
        target.unlink()
        raise _RefusedError("checksum_mismatch", f"{remote.name}: MD5 differs from the host's")
    return written
