"""The tools the artefact checks server offers, and how a call is answered.

- `check_published_artefact` downloads a published artefact (a Zenodo or figshare record, or a
  GitHub repository) into a scratch folder, checks it and deletes it. It answers one record, or
  none when no rule reads the identifier. The host failing is `isError`, so a client can tell
  "could not ask" from "nothing there".
- `check_folder` checks a folder on the machine the server runs on. It is offered only to a local
  client over stdio (`local`), never over HTTP: research data are not sent to a server.

Each answers `structuredContent` of the form `{"records": [...]}`, valid against the tool's
`outputSchema`, with a one-line summary as text. The schemas are written out, not generated,
because a client pins each tool's name, description and schemas (the Data Director's gateway
hashes them). A record holds no integers: counts and line numbers are text.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp_types import CallToolResult, TextContent, Tool

from dd_artefact_checks import check_folder
from dd_artefact_fetch import Client, fetch

DEFAULT_MAX_BYTES = 50 * 1024 * 1024

_TEXT = {"type": "string"}
_OPTIONAL_TEXT = {"type": ["string", "null"]}


def _object(properties: dict[str, Any], *required: str) -> dict[str, Any]:
    """A closed JSON Schema object: these properties, of which `required` (all, if none named)."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(required or properties),
        "additionalProperties": False,
    }


def _list(items: dict[str, Any], most: int | None = None) -> dict[str, Any]:
    found: dict[str, Any] = {"type": "array", "items": items}
    if most is not None:
        found["maxItems"] = most
    return found


_OPTIONAL_FLAG = {"type": ["boolean", "null"]}
_EVIDENCE = _object(
    {
        "path": _TEXT,
        "line": _TEXT,
        "reason": _TEXT,
        "spdx_id": _TEXT,
        "table": _TEXT,
        "column": _TEXT,
        "row": _TEXT,
        "error": _TEXT,
        "unit_code": _TEXT,
        "puid": _OPTIONAL_TEXT,
    },
    "path",
)
# Each data file's format as identified from its content; `open` and `structured` are null for a
# format the checks' openness table does not judge.
_FORMAT = _object(
    {
        "path": _TEXT,
        "puid": _OPTIONAL_TEXT,
        "format_name": _OPTIONAL_TEXT,
        "method": _TEXT,
        "media_type": _OPTIONAL_TEXT,
        "open": _OPTIONAL_FLAG,
        "structured": _OPTIONAL_FLAG,
    }
)
_STATUS = {"type": "string", "enum": ["met", "not_met", "not_applicable"]}
_CHECK = _object({"check": _TEXT, "status": _STATUS, "evidence": _list(_EVIDENCE)})
REPORT_FIELDS = {
    "tool": _TEXT,
    "files": _object({"total": _TEXT, "code": _TEXT, "notebooks": _TEXT, "tables": _TEXT}),
    "checks": _list(_CHECK),
    "formats": _list(_FORMAT),
    "limitations": _list(_TEXT),
}
PUBLISHED = _object(
    {
        "identifier": _TEXT,
        "source": _OPTIONAL_TEXT,
        "fetch_outcome": _TEXT,
        "fetch_detail": _OPTIONAL_TEXT,
        **REPORT_FIELDS,
    }
)
LOCAL = _object({"folder": _TEXT, **REPORT_FIELDS})


def _one_text(name: str, description: str) -> dict[str, Any]:
    return _object({name: {**_TEXT, "description": description}})


def _records(record: dict[str, Any]) -> dict[str, Any]:
    return _object({"records": _list(record, most=1)})


CHECK_PUBLISHED = Tool(
    name="check_published_artefact",
    description=(
        "Download a published artefact (a Zenodo or figshare DOI or URL, or a GitHub repository "
        "URL) and check its files for the basics of reuse: a README, a licence, citation "
        "metadata, a dependency file, a described environment, relative file paths, files "
        "readable as text, a data dictionary, well-formed tables, units for numeric columns, and "
        "open formats identified from each file's content. Each check is met, not met or not "
        "applicable, with the files it rests on. No records if no rule reads the identifier. "
        "The files are deleted afterwards."
    ),
    input_schema=_one_text("identifier", "A Zenodo or figshare DOI or URL, or a GitHub URL."),
    output_schema=_records(PUBLISHED),
)
CHECK_FOLDER = Tool(
    name="check_folder",
    description=(
        "Check a folder on this computer for the basics of reuse: a README, a licence, citation "
        "metadata, a dependency file, a described environment, relative file paths, files "
        "readable as text, a data dictionary, well-formed tables, units for numeric columns, and "
        "open formats identified from each file's content. Each check is met, not met or not "
        "applicable, with the files it rests on. The report names files, never their content."
    ),
    input_schema=_one_text("path", "The folder's absolute path."),
    output_schema=_records(LOCAL),
)


def _as_text(value: Any) -> Any:
    """`value` with every integer as text, in nested dicts and lists (records hold no integers)."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dict):
        return {k: _as_text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_as_text(v) for v in value]
    return value


def _report(report: dict[str, Any]) -> dict[str, Any]:
    """The fields of a `check_folder` report a record carries, integers as text."""
    found: dict[str, Any] = _as_text({k: report[k] for k in REPORT_FIELDS})
    return found


def _empty_report() -> dict[str, Any]:
    return {
        "tool": "",
        "files": {"total": "0", "code": "0", "notebooks": "0", "tables": "0"},
        "checks": [],
        "formats": [],
        "limitations": [],
    }


def _answer(text: str, records: list[dict[str, Any]], *, error: bool = False) -> CallToolResult:
    content = [TextContent(type="text", text=text)]
    if error:
        return CallToolResult(content=content, is_error=True)
    return CallToolResult(content=content, structured_content={"records": records})


def _summary(report: dict[str, Any]) -> str:
    unmet = [c["check"] for c in report["checks"] if c["status"] == "not_met"]
    if not unmet:
        return "every check that applies is met"
    return "not met: " + ", ".join(unmet)


@dataclass
class Tools:
    """The server's tools. `local` also offers `check_folder`; `client` replaces the network."""

    local: bool = False
    client: Client | None = None
    max_bytes: int = DEFAULT_MAX_BYTES
    name: str = "artefact-checks"
    listed: tuple[Tool, ...] = field(init=False)
    fetcher: Client = field(init=False, repr=False)
    _handlers: dict[str, Callable[[str], CallToolResult]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.fetcher = self.client or Client()
        self.listed = (CHECK_PUBLISHED, CHECK_FOLDER) if self.local else (CHECK_PUBLISHED,)
        self._handlers = {CHECK_PUBLISHED.name: self._published}
        if self.local:
            self._handlers[CHECK_FOLDER.name] = self._folder

    def call(self, tool: str, arguments: dict[str, Any]) -> CallToolResult:
        handler = self._handlers.get(tool)
        if handler is None:
            offered = ", ".join(t.name for t in self.listed)
            return _answer(
                f"This server offers no tool {tool!r}; it offers {offered}.", [], error=True
            )
        [name] = next(t for t in self.listed if t.name == tool).input_schema["required"]
        given = arguments.get(name)
        if not isinstance(given, str) or not given.strip():
            return _answer(f"Give {name!r} as text.", [], error=True)
        return handler(given.strip())

    def close(self) -> None:
        self.fetcher.close()

    def _published(self, identifier: str) -> CallToolResult:
        scratch = Path(tempfile.mkdtemp(prefix="artefact-checks-"))
        try:
            result = fetch(
                identifier,
                scratch / "files",
                max_bytes=self.max_bytes,
                client=self.fetcher,
            )
            if result.outcome == "unsupported":
                return _answer(
                    f"No rule here reads {identifier!r}: give a Zenodo or figshare DOI or URL, "
                    "or a GitHub URL.",
                    [],
                )
            if result.outcome == "unavailable":
                return _answer(f"The host could not be asked: {result.detail}", [], error=True)
            fetched = result.outcome == "fetched"
            report = _report(check_folder(scratch / "files")) if fetched else _empty_report()
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        record = {
            "identifier": identifier,
            "source": result.source,
            "fetch_outcome": result.outcome,
            "fetch_detail": result.detail,
            **report,
        }
        text = (
            f"{result.source}: {_summary(report)}."
            if fetched
            else f"{identifier}: not checked, {result.outcome} ({result.detail})."
        )
        return _answer(text, [record])

    def _folder(self, given: str) -> CallToolResult:
        path = Path(given).expanduser()
        if not path.is_absolute() or not path.is_dir():
            return _answer(f"Not an existing folder's absolute path: {given!r}.", [], error=True)
        report = check_folder(path)
        record = {"folder": report["folder"], **_report(report)}
        return _answer(f"{report['folder']}: {_summary(report)}.", [record])
