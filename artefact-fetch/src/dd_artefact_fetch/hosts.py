"""What each host says an artefact's files are, and where to download them from.

- Zenodo: `GET https://zenodo.org/api/records/{id}` lists each file's name, size, MD5 checksum and
  download link (https://developers.zenodo.org/).
- figshare: `GET https://api.figshare.com/v2/articles/{id}[/versions/{v}]/files` lists each file's
  name, size, MD5 checksum and download URL, a page at a time (https://docs.figshare.com/). An
  institution's figshare portal is read through the same API.
- GitHub: the repository's tarball for a ref, from codeload; with no ref, the default branch the
  REST API names (https://docs.github.com/en/rest/repos/repos). Its size is known only once
  downloaded, and it has no checksum.

Every request names this library and where its source is, and never anything about who asked.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import quote

import httpx

from dd_artefact_fetch.sources import Source

ZENODO_API = "https://zenodo.org/api/records"
FIGSHARE_API = "https://api.figshare.com/v2/articles"
# figshare lists 10 files a page unless asked for more, and refuses to list more than 1,000.
FIGSHARE_PAGE = 1000
FIGSHARE_MAX_PAGES = 100
GITHUB_API = "https://api.github.com/repos"
CODELOAD = "https://codeload.github.com"
SOURCE_URL = "https://github.com/data-director-agent/data-director"
# Busy or failing services are asked again after each of these waits, in seconds.
WAITS = (1.0, 4.0)
BUSY = frozenset({429, 500, 502, 503, 504})
_HEX32 = re.compile(r"[0-9a-f]{32}")


class NotFoundError(Exception):
    """The host holds no such record."""


class HostError(Exception):
    """The host could not be asked, or its answer cannot be read. The message names the host."""


@dataclass(frozen=True)
class RemoteFile:
    name: str
    url: str
    size: int | None = None
    md5: str | None = None


@dataclass(frozen=True)
class Listing:
    files: tuple[RemoteFile, ...]
    whole_archive: bool = False
    """The one file is the artefact itself as an archive (a GitHub tarball): it is unpacked into
    the folder's root, without its single top directory."""
    version: str | None = None
    """The version read, where the host chose it (a GitHub repository's default branch)."""


def _agent(contact: str | None) -> str:
    try:
        ours = version("data-director-artefact-fetch")
    except PackageNotFoundError:  # pragma: no cover - a source tree run without installing
        ours = "0"
    mailto = f"; mailto:{contact}" if contact else ""
    return f"data-director-artefact-fetch/{ours} (+{SOURCE_URL}{mailto})"


@dataclass
class Client:
    """One `httpx` client for every host. `transport` replaces the network in tests."""

    contact: str | None = None
    transport: httpx.BaseTransport | None = None
    waits: tuple[float, ...] = WAITS
    sleep: Callable[[float], None] = time.sleep
    timeout: float = 60.0
    _http: httpx.Client | None = field(default=None, init=False, repr=False)

    def http(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(
                timeout=self.timeout,
                headers={"User-Agent": _agent(self.contact)},
                transport=self.transport,
                follow_redirects=True,
            )
        return self._http

    @contextmanager
    def stream(self, url: str, host: str) -> Iterator[httpx.Response]:
        """The answer to `GET url`, open for reading, once the host is not busy. Raises
        `NotFoundError` on 404 or 410 and `HostError` on any other failure. An error while the
        caller reads the body is the caller's to handle (an `httpx.HTTPError`)."""
        for wait in (*self.waits, None):
            try:
                resp = self.http().send(self.http().build_request("GET", url), stream=True)
            except httpx.HTTPError as exc:
                if wait is None:
                    raise HostError(f"{host}: {type(exc).__name__}") from None
                self.sleep(wait)
                continue
            if resp.status_code in BUSY and wait is not None:
                resp.close()
                self.sleep(wait)
                continue
            if resp.status_code != 200:
                resp.close()
                if resp.status_code in (404, 410):
                    raise NotFoundError(url)
                raise HostError(f"{host}: HTTP {resp.status_code}")
            try:
                yield resp
            finally:
                resp.close()
            return
        raise AssertionError("unreachable")  # pragma: no cover

    def json(self, url: str, host: str) -> Any:
        with self.stream(url, host) as resp:
            resp.read()
            try:
                return resp.json()
            except ValueError:
                raise HostError(f"{host}: an answer that is not JSON") from None

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None


def _md5(value: Any) -> str | None:
    """An MD5 checksum, bare or as Zenodo writes it (`md5:…`); None for any other algorithm."""
    text = str(value or "").lower().removeprefix("md5:")
    return text if _HEX32.fullmatch(text) else None


def _size(value: Any) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def _zenodo(client: Client, source: Source) -> Listing:
    record = client.json(f"{ZENODO_API}/{source.record}", "Zenodo")
    entries = record.get("files") or []
    if isinstance(entries, dict):  # the newer API nests them: {"entries": {name: {...}}}
        entries = list((entries.get("entries") or {}).values())
    files = []
    for entry in entries:
        name = entry.get("key") or entry.get("filename")
        links = entry.get("links") or {}
        url = links.get("content") or links.get("self") or links.get("download")
        if isinstance(name, str) and isinstance(url, str):
            files.append(
                RemoteFile(name, url, _size(entry.get("size")), _md5(entry.get("checksum")))
            )
    return Listing(tuple(files))


def _figshare_entries(client: Client, source: Source) -> list[Any]:
    """Every page of the record's file list: a page that is not full is the last."""
    at = f"/versions/{source.version}" if source.version else ""
    url = f"{FIGSHARE_API}/{source.record}{at}/files"
    entries: list[Any] = []
    for page in range(1, FIGSHARE_MAX_PAGES + 1):
        found = client.json(f"{url}?page={page}&page_size={FIGSHARE_PAGE}", "figshare")
        entries.extend(found)
        if len(found) < FIGSHARE_PAGE:
            return entries
    raise HostError(f"figshare: more than {FIGSHARE_MAX_PAGES} pages of files")


def _figshare(client: Client, source: Source) -> Listing:
    files = [
        RemoteFile(e["name"], e["download_url"], _size(e.get("size")), _md5(e.get("computed_md5")))
        for e in _figshare_entries(client, source)
        if isinstance(e, dict) and isinstance(e.get("name"), str) and e.get("download_url")
    ]
    return Listing(tuple(files))


def _github(client: Client, source: Source) -> Listing:
    ref = source.version
    if ref is None:
        ref = client.json(f"{GITHUB_API}/{source.record}", "GitHub").get("default_branch")
        if not isinstance(ref, str) or not ref:
            raise HostError("GitHub: no default branch")
    name = f"{source.record.split('/')[1]}-{ref.replace('/', '-')}.tar.gz"
    url = f"{CODELOAD}/{source.record}/tar.gz/{quote(ref, safe='')}"
    return Listing((RemoteFile(name, url),), whole_archive=True, version=ref)


LISTERS: dict[str, Callable[[Client, Source], Listing]] = {
    "zenodo": _zenodo,
    "figshare": _figshare,
    "github": _github,
}


def listing(client: Client, source: Source) -> Listing:
    """The files `source` holds, as its host lists them. Raises `NotFoundError` or `HostError`."""
    try:
        return LISTERS[source.host](client, source)
    except (KeyError, TypeError, AttributeError) as exc:
        raise HostError(f"{source.host}: a listing that cannot be read ({exc})") from None
