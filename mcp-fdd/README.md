# mcp-fdd: an MCP server for the Library of Congress's format descriptions

A read-only [MCP](https://modelcontextprotocol.io) server for the Library of Congress's
[Sustainability of Digital Formats](https://www.loc.gov/preservation/digital/formats/)
format descriptions, so any agent framework can read what LoC says about a file format's
sustainability (disclosure, documentation, adoption, licensing and patents, transparency,
self-documentation, external dependencies and technical protection) without carrying its own copy.
It serves the build that [`dd-format-sustainability`](../format-sustainability/README.md) makes
where it is installed.

| Tool | Answers |
|---|---|
| `get_format_description` | the description with an identifier such as `fdd000323` |
| `find_format_descriptions` | every description that lists a PRONOM identifier (`puid`), `media_type` or `extension`: exactly one of the three |

It is framework-neutral ([System](../docs/specs/system.md)): the only part of the Data Director it
imports is the library it serves, so the two can be published on their own.

## Answers

Both tools answer `structuredContent` `{"records": [...]}`, valid against their `outputSchema`:

- **Found:** the records, each with `fdd_id` (what a client identifies the record by), `name`,
  `short_name`, `short_description`, `status` (LoC's, such as Full or Preliminary), `updated`,
  `url` (the description's page), `puids`, `media_types`, `extensions` and `factors`, the text of
  each of the eight factors under LoC's own element name, or null where the description gives none.
  `get_format_description` gives at most one.
- **Not found:** no records.
- **Error** (`isError`): the input is not an identifier, or `find_format_descriptions` was not
  given exactly one of its three keys.

The factors are LoC's prose, not a verdict on whether a format is open. A record holds no integers,
so the registered `dd-json-document-v1` canonicalisation (`dd_sdk.evidence`) hashes it whole.

## What is sent, and to whom

Nothing. The descriptions are read from the local build, in memory; no lookup leaves the machine.

## Installing it

<!-- mcp-name: io.github.data-director-agent/mcp-fdd -->

The server is published to [PyPI](https://pypi.org/project/data-director-mcp-fdd/) as
`data-director-mcp-fdd`, to GHCR as `ghcr.io/data-director-agent/mcp-fdd`, and in the
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.data-director-agent/mcp-fdd`
([`server.json`](server.json)). An MCP client that starts the server itself runs it over stdio:

```sh
uvx data-director-mcp-fdd stdio
docker run -i --rm ghcr.io/data-director-agent/mcp-fdd
```

```json
{
  "mcpServers": {
    "fdd": {
      "command": "uvx",
      "args": [
        "data-director-mcp-fdd",
        "stdio"
      ]
    }
  }
}
```

The descriptions are built on each computer, never shipped: run `uvx --from data-director-mcp-fdd dd-format-sustainability fetch` once first. Until then the server starts and each call says how to build them. The image holds no build either; mount one and set `DD_FORMAT_SUSTAINABILITY_DATA`. Each upload carries a build provenance attestation
(`gh attestation verify … --repo data-director-agent/data-director`).

## Running it

The descriptions must be built first; the server refuses to start without them.

```bash
uv run dd-format-sustainability fetch
```
```bash
uv run dd-mcp-fdd serve --port 8315
```

MCP is then at `http://127.0.0.1:8315/fdd/mcp`.

| Setting | Meaning |
|---|---|
| `DD_FDD_HOSTS` | Comma-separated host names clients reach the server by, beyond loopback. Any other `Host` header is refused (DNS-rebinding protection). |

`GET /healthz` answers when the server is up, and names the build it serves as `snapshot_ref`
(`loc-fdd:2026-12`, the month the descriptions were retrieved).

A deployment lists it in its tool configuration (`DD_TOOLS_CONFIG`,
[Configuration](../docs/guide/operations/configuration.md)) as:

```yaml
servers:
  - name: fdd
    url: http://127.0.0.1:8315/fdd/mcp
    id_field: fdd_id
    canonicalisation: dd-json-document-v1
    snapshot_ref: loc-fdd:2026-12
    tools_sha256: "<from `dd-harness tools pins`>"
```

## Sources and licences

The code is under the MIT licence (`LICENSE`). The descriptions are the Library of Congress's, as
built and credited by `dd-format-sustainability`, whose README says how their rights stand: no copy
is committed or packaged. The tools' schemas do not change with a build, so a deployment's
`tools_sha256` pin stays the same; its `snapshot_ref` changes with the month of the build.

## Not yet

- No deployment lists the server; the File Archivist reads the library directly. Running it under
  Docker Compose is TODO(#1656).
- Search by name or text: the tools need an identifier, PUID, media type or extension.

## Dependencies

[`dd-format-sustainability`](../format-sustainability/README.md); the MCP Python SDK, Starlette and
Uvicorn to serve it.
