"""The services a survey asks: Europe PMC for full text, DataCite and Crossref for DOI records
(behind a cache, so a rerun asks no registry twice), and the hosts artefacts are fetched from.

Each client names this tool in its User-Agent and, where given, the operators' contact address,
and nothing about the papers being surveyed beyond the identifiers themselves.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from dd_artefact_fetch import Client
from dd_availability_statements import EuropePmc
from dd_mcp_pid.caching import Lookups, lookups
from dd_mcp_pid.dois import Crossref, DataCite, DoiRecord
from dd_mcp_pid.http import UnavailableError

type RecordOutcome = Literal["found", "not_found", "unavailable"]


@dataclass
class Services:
    europe_pmc: EuropePmc
    datacite: DataCite
    crossref: Crossref
    fetcher: Client
    cache: Lookups

    @classmethod
    def build(cls, cache_dir: Path | None, contact: str | None = None) -> Services:
        """The real services, with DOI records cached in `cache_dir` (in memory when None)."""
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
        return cls(
            europe_pmc=EuropePmc(contact=contact),
            datacite=DataCite(contact=contact),
            crossref=Crossref(contact=contact),
            fetcher=Client(contact=contact),
            cache=lookups(cache_dir),
        )

    def doi_record(self, doi: str) -> tuple[DoiRecord | None, RecordOutcome]:
        """The DOI's record from DataCite, else Crossref, and whether either agency had it."""
        agencies: tuple[tuple[str, DataCite | Crossref], ...] = (
            ("DataCite", self.datacite),
            ("Crossref", self.crossref),
        )
        try:
            for agency, client in agencies:
                record, _ = self.cache.get(agency, doi, DoiRecord, partial(client.get, doi))
                if record is not None:
                    return record, "found"
        except UnavailableError:
            return None, "unavailable"
        return None, "not_found"

    def close(self) -> None:
        self.europe_pmc.close()
        self.fetcher.close()
        self.datacite.http.close()
        self.crossref.http.close()
