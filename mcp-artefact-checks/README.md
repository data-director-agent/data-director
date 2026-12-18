# mcp-artefact-checks: the artefact checks server

A read-only [MCP](https://modelcontextprotocol.io) server that checks research artefacts for the
basics of reuse. It offers [`dd-artefact-checks`](../artefact-checks/README.md), with
[`dd-artefact-fetch`](../artefact-fetch/README.md), to any agent or MCP client.

| Tool | Checks | Offered |
|---|---|---|
| `check_published_artefact` | A published artefact, given as a Zenodo or figshare DOI or URL, or a GitHub repository URL. It is downloaded into a scratch folder, checked, then deleted. | Always |
| `check_folder` | A folder on the computer the server runs on, given as an absolute path. | Over stdio with `--local` only |

The checks are:

- a README;
- a licence (a licence file or an SPDX line);
- citation metadata;
- a dependency file;
- a described environment;
- relative file paths in code;
- files readable as text;
- a data dictionary for each table;
- well-formed tables (Frictionless validation, one missing-value marker per column);
- units, as UCUM codes, for numeric columns;
- open formats, identified from each file's content against PRONOM.

The last four are the data checks of `dd-artefact-checks`, which this server installs with its
`data` extra.

Each check is `met`, `not_met` or `not_applicable`, with the files (and, for code, line numbers) it
rests on. A report never quotes a file's content.

It is framework-neutral ([System](../docs/specs/system.md)): it imports nothing of the Data
Director but those two contract-free libraries (and, through the extra, the contract-free
libraries the data checks use), so it can be published on its own.

## Installing it

<!-- mcp-name: io.github.data-director-agent/mcp-artefact-checks -->

The server is published to [PyPI](https://pypi.org/project/data-director-mcp-artefact-checks/) as
`data-director-mcp-artefact-checks`, to GHCR as `ghcr.io/data-director-agent/mcp-artefact-checks`, and in the
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.data-director-agent/mcp-artefact-checks`
([`server.json`](server.json)). An MCP client that starts the server itself runs it over stdio:

```sh
uvx data-director-mcp-artefact-checks stdio
docker run -i --rm ghcr.io/data-director-agent/mcp-artefact-checks
```

```json
{
  "mcpServers": {
    "artefact-checks": {
      "command": "uvx",
      "args": [
        "data-director-mcp-artefact-checks",
        "stdio"
      ]
    }
  }
}
```

Add `--local` after `stdio` to offer `check_folder` as well, for folders on the same computer (not in the image, whose folders are its own). Each upload carries a build provenance attestation
(`gh attestation verify … --repo data-director-agent/data-director`).

## Running it

Over HTTP, for a deployment's tool gateway, it offers `check_published_artefact` only:

```console
$ uv run dd-mcp-artefact-checks serve --port 8315
```

The server is at `/artefact-checks/mcp`, and `/healthz` names the tools offered and the size cap.

Over stdio, a desktop client starts the server itself. `--local` adds `check_folder`, so an author
can check a folder before depositing it. For example, in Claude Desktop's or Claude Code's MCP
settings:

```json
{
  "mcpServers": {
    "artefact-checks": {
      "command": "uvx",
      "args": ["--from", "data-director-mcp-artefact-checks", "dd-mcp-artefact-checks", "stdio", "--local"]
    }
  }
}
```

`check_folder` is never offered over HTTP. The HTTP server refuses to start with it, and `serve`
has no `--local` option. Research data are not uploaded to a server: a folder is checked only by a
process on the computer that holds it.

## Answers

Each tool answers `structuredContent` of the form `{"records": [...]}`, valid against its
`outputSchema`, with a one-line summary as text. A record names the artefact at its top level:
`identifier` for a published artefact, `folder` (the folder's name, never its path) for a local
one. It carries:

- `source`, `fetch_outcome` and `fetch_detail`;
- the checker's `tool`, `files` (counts, tables among them), `checks` and `limitations`;
- `formats`: each file but code with its PRONOM identifier and name, how it was identified, and
  whether its format is open and structured (`null` where the checks do not judge it), so that a
  client can rate the data, such as by 5-star open data.

Records hold no integers: counts and line numbers are text.

| Case | Answer |
|---|---|
| Fetched and checked | One record with every check. |
| The host holds no such record, it is too large, a checksum differs, or an archive is unsafe | One record saying which, with no checks. |
| No rule reads the identifier | No records, and a summary naming what is read. |
| The host could not be reached | `isError`, so a client can tell "could not ask" from "nothing there". |
| A missing argument, or a path that is not an absolute folder | `isError`. |

The schemas are written out rather than generated, because a client such as the Data Director's
gateway pins each tool's name, description and schemas.

## Settings

| Setting | Meaning |
|---|---|
| `--max-bytes`, or `DD_ARTEFACT_CHECKS_MAX_BYTES` | The most an artefact may hold, in bytes (default 50 MiB). A larger record is refused before download. |
| `DD_ARTEFACT_CHECKS_HOSTS` | Comma-separated names clients reach the HTTP server by, beyond loopback (such as a container's service name). |
| `DD_REGISTRY_CONTACT` | The operators' address, sent to the hosts as `mailto:` in the User-Agent. Never a person's own address. |

Checking a published artefact makes the server reach Zenodo, figshare or GitHub, so a deployment
must allow those hosts. Each call downloads, checks and deletes. Nothing is cached, and each file
is checked on a worker thread so that the server keeps answering.

## Who calls it

The FAIR Assessor (`advisor.fairness`) calls `check_published_artefact` for a published record's
identifier, where a deployment grants it the server (#1677). No deployment runs the server yet.
Adding it to a deployment's `tools.yaml` with a pinned digest and granting it in the
institutional profile (`tool_servers`) is a decision for a later change. A gateway's call must
finish within 60 seconds, so give such a deployment a modest `DD_ARTEFACT_CHECKS_MAX_BYTES`.

## Credits and dependencies

It depends on:

- the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT), pinned to a minor
  version like the other servers;
- Starlette (BSD-3-Clause), Uvicorn (BSD-3-Clause) and AnyIO (MIT);
- `dd-artefact-fetch` and `dd-artefact-checks`.

Licence: MIT ([LICENSE](LICENSE)).
