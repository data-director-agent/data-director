"""Archives unpacked without trusting them.

An archive from a repository is someone else's file. Before anything is written, every member is
checked: a regular file or directory only (no links, devices or FIFOs); a relative path that stays
inside the folder (no absolute path, drive letter or `..`); and, over the whole archive, at most
`MAX_MEMBERS` members and `max_bytes` bytes unpacked, as each member declares them. Each file is
then written with its bytes counted, so a member larger than it declared is cut off and refused.
"""

from __future__ import annotations

import shutil
import stat
import tarfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO

MAX_MEMBERS = 20_000
CHUNK = 1 << 20
ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz", ".tar")


class UnsafeArchiveError(Exception):
    """The archive holds a member that may not be unpacked; the message says which and why."""


class TooLargeError(UnsafeArchiveError):
    """The archive would unpack to more bytes than allowed."""


@dataclass(frozen=True)
class Member:
    path: PurePosixPath
    is_dir: bool
    size: int


def is_archive(name: str) -> bool:
    return name.lower().endswith(ARCHIVE_SUFFIXES)


def _safe_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or (path.parts and ":" in path.parts[0]):
        raise UnsafeArchiveError(f"a member outside the folder: {name!r}")
    return PurePosixPath(*[p for p in path.parts if p not in ("", ".")])


def _zip_members(archive: zipfile.ZipFile) -> Iterator[tuple[Member, zipfile.ZipInfo]]:
    for info in archive.infolist():
        # Unix file-type bits, where the archiver wrote them; many write permissions only.
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
            raise UnsafeArchiveError(f"a link or special file: {info.filename!r}")
        yield Member(_safe_path(info.filename), info.is_dir(), info.file_size), info


def _tar_members(archive: tarfile.TarFile) -> Iterator[tuple[Member, tarfile.TarInfo]]:
    for info in archive.getmembers():
        if info.type in (tarfile.XHDTYPE, tarfile.XGLTYPE):  # pax headers: metadata, not files
            continue
        if not (info.isfile() or info.isdir()):
            raise UnsafeArchiveError(f"a link or special file: {info.name!r}")
        yield Member(_safe_path(info.name), info.isdir(), info.size), info


def _checked[T](members: Iterator[tuple[Member, T]], max_bytes: int) -> list[tuple[Member, T]]:
    found = []
    total = 0
    for member, info in members:
        found.append((member, info))
        total += member.size
        if len(found) > MAX_MEMBERS:
            raise UnsafeArchiveError(f"more than {MAX_MEMBERS} members")
        if total > max_bytes:
            raise TooLargeError(f"more than {max_bytes} bytes unpacked")
    return found


def _strip_top(members: list[Member]) -> int:
    """1 when every member is under one top directory (as in a GitHub tarball), else 0."""
    tops = {m.path.parts[0] for m in members if m.path.parts}
    nested = all(len(m.path.parts) > 1 or m.is_dir for m in members if m.path.parts)
    return 1 if len(tops) == 1 and nested else 0


def _write(stream: IO[bytes], target: Path, declared: int) -> int:
    written = 0
    with target.open("xb") as out:
        while chunk := stream.read(CHUNK):
            written += len(chunk)
            if written > declared:
                raise UnsafeArchiveError(f"a member larger than it declares: {target.name!r}")
            out.write(chunk)
    return written


@contextmanager
def _opened(archive: Path) -> Iterator[tuple[list[tuple[Member, object]], object]]:
    pairs: list[tuple[Member, object]]
    if archive.name.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            pairs = [(member, info) for member, info in _zip_members(zf)]
            yield pairs, zf
    else:
        with tarfile.open(archive, "r:*") as tf:
            pairs = [(member, info) for member, info in _tar_members(tf)]
            yield pairs, tf


def unpack(archive: Path, into: Path, max_bytes: int, *, strip_top: bool = False) -> list[str]:
    """Unpack `archive` into the folder `into` (made if missing); the paths written, relative to
    `into`. With `strip_top`, a single top directory is left out. Raises `UnsafeArchiveError`,
    having written nothing, when a member may not be unpacked; and also, part-way, when a member
    is larger than it declares (the caller then removes `into`)."""
    try:
        with _opened(archive) as (pairs, handle):
            checked = _checked(iter(pairs), max_bytes)
            cut = _strip_top([m for m, _ in checked]) if strip_top else 0
            written: list[str] = []
            for member, info in checked:
                parts = member.path.parts[cut:]
                if not parts:
                    continue
                target = into.joinpath(*parts)
                if member.is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with _member_stream(handle, info) as stream:
                    _write(stream, target, member.size)
                written.append(PurePosixPath(*parts).as_posix())
            return sorted(written)
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError) as exc:
        if isinstance(exc, FileExistsError):
            raise UnsafeArchiveError(f"a member written twice: {exc.filename!r}") from None
        raise UnsafeArchiveError(f"an archive that cannot be read ({type(exc).__name__})") from None


@contextmanager
def _member_stream(handle: object, info: object) -> Iterator[IO[bytes]]:
    if isinstance(handle, zipfile.ZipFile) and isinstance(info, zipfile.ZipInfo):
        with handle.open(info) as stream:
            yield stream
    elif isinstance(handle, tarfile.TarFile) and isinstance(info, tarfile.TarInfo):
        content = handle.extractfile(info)
        if content is None:  # pragma: no cover - only regular files reach here
            raise UnsafeArchiveError(f"no content for {info.name!r}")
        with content:
            yield content
    else:  # pragma: no cover - _opened pairs them
        raise TypeError("an archive handle and member of different kinds")


def remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)
