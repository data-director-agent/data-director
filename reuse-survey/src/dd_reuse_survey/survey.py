"""One paper surveyed: its record, its availability statements, and each artefact they cite.

Every step that can fail records an outcome and the survey goes on, so one paper's missing full
text or one artefact's unreachable host never stops a run, and a reader can see exactly which
step each `unknown` in the criteria comes from.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from dd_artefact_checks import check_folder
from dd_artefact_fetch import fetch
from dd_availability_statements import Identifier, statements
from dd_availability_statements.identifiers import bare_doi
from dd_availability_statements.jats import NotJatsError, article_type, parse
from dd_mcp_pid.dois import DoiRecord
from dd_reuse_survey.services import Services

PACKAGES = (
    "data-director-reuse-survey",
    "data-director-availability-statements",
    "data-director-artefact-fetch",
    "data-director-artefact-checks",
    "data-director-mcp-pid",
)
# Relations, as DataCite and Crossref name them, that tie a record to another version of itself.
VERSION_RELATIONS = frozenset(
    {"isversionof", "hasversion", "isnewversionof", "ispreviousversionof"}
)


@dataclass(frozen=True)
class Options:
    work: Path
    """Where artefacts are downloaded while they are checked."""
    max_artefacts: int = 5
    max_bytes: int = 100 * 1024 * 1024
    keep: bool = False


def tool_versions() -> dict[str, str]:
    found = {}
    for package in PACKAGES:
        try:
            found[package] = version(package)
        except PackageNotFoundError:  # pragma: no cover - a source tree run without installing
            found[package] = "unknown"
    return found


def _relation(name: str) -> str:
    return name.replace("-", "").replace("_", "").lower()


def links_back(record: DoiRecord | None, paper_doi: str | None) -> bool | None:
    """Whether the artefact's record names the paper among its related works; None when there
    is no record or no paper DOI to look for."""
    if record is None or paper_doi is None:
        return None
    return any(bare_doi(r.identifier) == paper_doi for r in record.related)


def versioned(record: DoiRecord | None) -> bool | None:
    """Whether the record declares a version or a relation to another version of itself."""
    if record is None:
        return None
    return bool(record.version) or any(
        _relation(r.relation) in VERSION_RELATIONS for r in record.related
    )


def _jats_doi(jats: bytes) -> str | None:
    for node in parse(jats).iter("{*}article-id", "article-id"):
        if (node.get("pub-id-type") or "").lower() == "doi" and node.text:
            return bare_doi(node.text)
    return None


def _cited(found: list[dict[str, Any]], paper_doi: str | None) -> list[tuple[Identifier, str]]:
    """Each identifier the statements cite, once, with the access of the first statement that
    cites it; never the paper's own DOI."""
    seen: set[tuple[str, str]] = set()
    cited = []
    for statement in found:
        for ident in statement["identifiers"]:
            key = (ident["kind"], ident["value"].lower())
            if key in seen or (ident["kind"] == "doi" and ident["value"] == paper_doi):
                continue
            seen.add(key)
            cited.append(
                (Identifier(ident["kind"], ident["value"], ident["scheme"]), statement["access"])
            )
    return cited


def _artefact(
    ident: Identifier, access: str, paper_doi: str | None, services: Services, options: Options
) -> dict[str, Any]:
    entry: dict[str, Any] = {"identifier": ident.document(), "statement_access": access}
    record, outcome = (None, None)
    if ident.kind == "doi":
        record, outcome = services.doi_record(ident.value)
    entry.update(
        record=record.document() if record else None,
        record_outcome=outcome,
        links_back=links_back(record, paper_doi),
        versioned=versioned(record),
        fetch=None,
        checks=None,
    )
    if ident.kind == "accession":
        return entry  # held by a database, which no fetcher reads
    options.work.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="artefact-", dir=options.work))
    try:
        result = fetch(
            ident.value,
            scratch / "files",
            max_bytes=options.max_bytes,
            client=services.fetcher,
        )
        entry["fetch"] = result.document()
        if result.outcome == "fetched":
            entry["checks"] = check_folder(scratch / "files")
            if options.keep:
                entry["kept_at"] = str(scratch / "files")
    finally:
        if not options.keep:
            shutil.rmtree(scratch, ignore_errors=True)
    return entry


def survey_paper(paper: str, services: Services, options: Options) -> dict[str, Any]:
    """The survey record for `paper`, a DOI or a PMCID."""
    paper_doi = bare_doi(paper)
    result: dict[str, Any] = {"paper": paper, "tools": tool_versions()}
    text = services.europe_pmc.full_text(paper)
    result["full_text"] = {"outcome": text.outcome, "pmcid": text.pmcid, "detail": text.detail}
    found: list[dict[str, Any]] = []
    kind = None
    if text.jats is not None:
        try:
            found = [s.document() for s in statements(text.jats)]
            kind = article_type(text.jats)
            paper_doi = paper_doi or _jats_doi(text.jats)
        except NotJatsError as exc:
            result["full_text"].update(outcome="not_jats", detail=str(exc))
    read = result["full_text"]["outcome"] == "found"
    record, outcome = services.doi_record(paper_doi) if paper_doi else (None, None)
    result.update(
        paper_doi=paper_doi,
        paper_record=record.document() if record else None,
        paper_record_outcome=outcome,
        article_type=kind,
        statement_present=bool(found) if read else None,
        statements=found,
    )
    cited = _cited(found, paper_doi)
    result["artefacts_cited"] = len(cited)
    result["artefacts"] = [
        _artefact(ident, access, paper_doi, services, options)
        for ident, access in cited[: options.max_artefacts]
    ]
    return result
