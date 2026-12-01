"""A paper's open-access full text, as JATS, from Europe PMC (https://europepmc.org/RestfulWebService).

A DOI is first looked up with `search?query=DOI:"…"` to find the paper's PMCID; the full text is
then `GET /{PMCID}/fullTextXML`. Europe PMC serves full text only for papers in its open-access
subset (and author manuscripts it may share), so most papers behind a paywall have none:
`no_full_text`, never a guess from the abstract.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Literal

import httpx

from dd_availability_statements.identifiers import bare_doi

REST = "https://www.ebi.ac.uk/europepmc/webservices/rest"
SOURCE_URL = "https://github.com/data-director-agent/data-director"
PMCID = re.compile(r"^PMC\d+$", re.IGNORECASE)

type Outcome = Literal["found", "not_found", "no_full_text", "unavailable"]


@dataclass(frozen=True)
class FullText:
    outcome: Outcome
    pmcid: str | None = None
    jats: bytes | None = None
    detail: str | None = None


def _agent(contact: str | None) -> str:
    try:
        ours = version("data-director-availability-statements")
    except PackageNotFoundError:  # pragma: no cover - a source tree run without installing
        ours = "0"
    mailto = f"; mailto:{contact}" if contact else ""
    return f"data-director-availability-statements/{ours} (+{SOURCE_URL}{mailto})"


class _Unavailable(Exception):  # noqa: N818 - internal signal, turned into an outcome
    pass


@dataclass
class EuropePmc:
    """Europe PMC's REST API. `transport` replaces the network in tests."""

    contact: str | None = None
    transport: httpx.BaseTransport | None = None
    retry_after: tuple[float, ...] = (2.0,)
    sleep: Callable[[float], None] = time.sleep
    _http: httpx.Client | None = field(default=None, init=False, repr=False)

    def _get(self, url: str, params: dict[str, str] | None = None) -> httpx.Response:
        if self._http is None:
            self._http = httpx.Client(
                timeout=60.0,
                headers={"User-Agent": _agent(self.contact)},
                transport=self.transport,
                follow_redirects=True,
            )
        for pause in (*self.retry_after, None):
            try:
                resp = self._http.get(url, params=params)
            except httpx.HTTPError as exc:
                if pause is None:
                    raise _Unavailable(type(exc).__name__) from None
            else:
                if resp.status_code not in (429, 500, 502, 503, 504) or pause is None:
                    return resp
            self.sleep(pause)
        raise AssertionError("unreachable")  # pragma: no cover

    def pmcid_for(self, doi: str) -> str | None:
        """The PMCID of the paper with `doi`, or None when Europe PMC gives it none."""
        resp = self._get(
            f"{REST}/search",
            {"query": f'DOI:"{doi}"', "format": "json", "resultType": "lite", "pageSize": "1"},
        )
        if resp.status_code != 200:
            raise _Unavailable(f"HTTP {resp.status_code}")
        try:
            results = resp.json()["resultList"]["result"]
        except ValueError, KeyError, TypeError:
            raise _Unavailable("a search answer that cannot be read") from None
        for result in results:
            if (bare_doi(str(result.get("doi") or "")) == doi) and result.get("pmcid"):
                return str(result["pmcid"]).upper()
        return None

    def full_text(self, paper: str) -> FullText:
        """The JATS full text of `paper`, a DOI (in any form) or a PMCID."""
        try:
            if PMCID.match(paper.strip()):
                pmcid = paper.strip().upper()
            elif doi := bare_doi(paper):
                found = self.pmcid_for(doi)
                if found is None:
                    return FullText("not_found", detail="Europe PMC holds no PMCID for this DOI")
                pmcid = found
            else:
                return FullText("not_found", detail="neither a DOI nor a PMCID")
            resp = self._get(f"{REST}/{pmcid}/fullTextXML")
        except _Unavailable as exc:
            return FullText("unavailable", detail=f"Europe PMC: {exc}")
        if resp.status_code == 404:
            return FullText("no_full_text", pmcid, detail="no open-access full text")
        if resp.status_code != 200:
            return FullText("unavailable", pmcid, detail=f"Europe PMC: HTTP {resp.status_code}")
        return FullText("found", pmcid, resp.content)

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None
