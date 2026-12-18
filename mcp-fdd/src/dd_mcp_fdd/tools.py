"""The tools the format descriptions server offers, and how a call is answered.

Both tools are read-only and answer `structuredContent` `{"records": [...]}` valid against their
`outputSchema`, with a one-line summary as text: `get_format_description` gives at most one record
(none when the build has no such description: an MCP client refuses a tool with an
output schema that answers without structured content), and `find_format_descriptions` every
description that lists the PRONOM identifier, media type or extension asked for. Input that is not
one of those is `isError`.

The schemas are written out, not generated, because a client pins each tool's name, description
and schemas (the Data Director's gateway hashes them). Each record is identified at its top level
by `fdd_id` and holds no integers.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp_types import CallToolResult, TextContent, Tool

import dd_format_sustainability as fdd

_TEXT = {"type": "string"}
_TEXT_OR_NULL = {"type": ["string", "null"]}
_TEXTS = {"type": "array", "items": _TEXT}

RECORD = {
    "type": "object",
    "properties": {
        "fdd_id": _TEXT,
        "name": _TEXT,
        "short_name": _TEXT_OR_NULL,
        "short_description": _TEXT_OR_NULL,
        "status": _TEXT_OR_NULL,
        "updated": _TEXT_OR_NULL,
        "url": _TEXT,
        "puids": _TEXTS,
        "media_types": _TEXTS,
        "extensions": _TEXTS,
        "factors": {
            "type": "object",
            "properties": dict.fromkeys(fdd.FACTORS, _TEXT_OR_NULL),
            "required": list(fdd.FACTORS),
            "additionalProperties": False,
        },
    },
    "required": [
        "fdd_id",
        "name",
        "short_name",
        "short_description",
        "status",
        "updated",
        "url",
        "puids",
        "media_types",
        "extensions",
        "factors",
    ],
    "additionalProperties": False,
}


def _records(most: int | None = None) -> dict[str, Any]:
    items: dict[str, Any] = {"type": "array", "items": RECORD}
    if most is not None:
        items["maxItems"] = most
    return {
        "type": "object",
        "properties": {"records": items},
        "required": ["records"],
        "additionalProperties": False,
    }


_FACTOR_NAMES = (
    "disclosure, documentation, adoption, licensing and patents, transparency, self-documentation, "
    "external dependencies and technical protection"
)

GET = Tool(
    name="get_format_description",
    description=(
        "The Library of Congress's description of a file format by its identifier, such as "
        "fdd000323 for CSV: its name, status, PRONOM identifiers, media types, extensions and "
        f"LoC's text for each sustainability factor ({_FACTOR_NAMES}). No records if LoC has "
        "no such description. The factors are LoC's prose, not a verdict on "
        "whether the format is open."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "An FDD identifier, such as fdd000323."}
        },
        "required": ["id"],
        "additionalProperties": False,
    },
    output_schema=_records(most=1),
)

FIND = Tool(
    name="find_format_descriptions",
    description=(
        "The Library of Congress's descriptions of file formats that list a PRONOM identifier "
        "(such as x-fmt/18), a media type (such as text/csv) or a file extension (such as csv): "
        "give exactly one. Each record is as get_format_description gives it. Many descriptions "
        "list no PRONOM identifier, so a format may be found by its media type or extension "
        "and not by its identifier."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "puid": {"type": "string", "description": "A PRONOM identifier, such as fmt/353."},
            "media_type": {"type": "string", "description": "A media type, such as image/tiff."},
            "extension": {"type": "string", "description": "A file extension, such as tif."},
        },
        "minProperties": 1,
        "maxProperties": 1,
        "additionalProperties": False,
    },
    output_schema=_records(),
)

FINDERS: dict[str, Callable[[fdd.Snapshot, str], tuple[fdd.FormatDescription, ...]]] = {
    "puid": fdd.Snapshot.by_puid,
    "media_type": fdd.Snapshot.by_media_type,
    "extension": fdd.Snapshot.by_extension,
}


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)


def _found(message: str, found: tuple[fdd.FormatDescription, ...]) -> CallToolResult:
    """`message`, with `found` (none for a miss) as the structured content."""
    text = TextContent(type="text", text=message)
    records = [d.as_dict() for d in found]
    return CallToolResult(content=[text], structured_content={"records": records})


class Tools:
    """The format descriptions server's tools over one build, and how each call is answered. With
    no build given, the one in the data directory, which raises NotBuiltError if there is none."""

    name = "fdd"

    def __init__(self, snapshot: fdd.Snapshot | None = None) -> None:
        self.snapshot = snapshot or fdd.snapshot()
        self.release = self.snapshot.release
        self.listed = (GET, FIND)

    def call(self, tool: str, arguments: dict[str, Any]) -> CallToolResult:
        if tool == GET.name:
            return self._get(arguments)
        if tool == FIND.name:
            return self._find(arguments)
        return _error(f"fdd has no tool {tool!r}")

    def _get(self, arguments: dict[str, Any]) -> CallToolResult:
        given = arguments.get("id")
        if not isinstance(given, str) or not given.strip():
            return _error("Give a format description identifier, such as fdd000323.")
        found = self.snapshot.lookup(given)
        where = f"The Library of Congress descriptions retrieved {self.release.retrieved}"
        if found is None:
            return _found(f"{where} has no format description {given.strip()!r}.", ())
        return _found(f"{where}: {found.fdd_id}, {found.name}.", (found,))

    def _find(self, arguments: dict[str, Any]) -> CallToolResult:
        given = {k: v for k, v in arguments.items() if k in FINDERS}
        if len(given) != 1 or len(arguments) != 1:
            return _error("Give exactly one of puid, media_type or extension.")
        [(key, value)] = given.items()
        if not isinstance(value, str) or not value.strip():
            return _error(f"Give {key} as a non-empty string.")
        found = FINDERS[key](self.snapshot, value)
        names = ", ".join(d.fdd_id for d in found) or "none"
        return _found(f"Format descriptions listing {key} {value.strip()!r}: {names}.", found)


class Unbuilt:
    """The same tools with no build to read: each call is an error that says how to make one. A
    client that starts the server itself (stdio) can then list the tools before the descriptions
    are built, as it can for a server that has no key yet."""

    name = Tools.name

    def __init__(self, reason: str) -> None:
        self.reason = reason
        self.listed = (GET, FIND)

    def call(self, tool: str, arguments: dict[str, Any]) -> CallToolResult:
        del tool, arguments
        return _error(self.reason)
