# dd-format-sustainability

File formats' sustainability factors, from the Library of Congress's
[Sustainability of Digital Formats](https://www.loc.gov/preservation/digital/formats/) format
descriptions (FDDs). Each description, such as `fdd000323` for CSV, assesses one format against
eight factors: disclosure, documentation, adoption, licensing and patents, transparency,
self-documentation, external dependencies and technical protection. This library builds the
descriptions from LoC's XML where it is installed, then looks one up by its identifier or by a
PRONOM identifier (PUID), media type or file extension it lists, with no network and sending
nothing anywhere.

```bash
uv run dd-format-sustainability fetch
```

```python
>>> from dd_format_sustainability import by_puid, lookup, release
>>> csv = lookup("fdd000323")
>>> csv.name, csv.puids, csv.media_types
('CSV, Comma Separated Values (RFC 4180)', ('x-fmt/18',), ('text/csv',))
>>> csv.factors["licensingAndPatents"]
'None.'
>>> [d.fdd_id for d in by_puid("x-fmt/18")]
['fdd000323']
>>> release().snapshot_ref
'loc-fdd:2026-12'
```

`lookup` gives None for an identifier the build does not have. `by_puid`, `by_media_type` and
`by_extension` give every description that lists the value, which may be none or several: a media
type is matched without its parameters and an extension with or without its dot, both without
regard to case. `release()` says what the build holds. With no build, each of these raises
`NotBuiltError`, a configuration error that names the command to run; `installed()` says whether there
is one. `Snapshot.open(directory)` reads a build elsewhere, and `Snapshot(release, descriptions)`
holds descriptions made in memory, for tests.

The factors are LoC's prose. They say nothing in a form a program can read as "open" or "not
open": that judgement is for the caller to make, and to cite the text it rests on.

It is contract-free: it imports no other Data Director package and nothing outside the standard
library, so it can be copied out and published on its own
([System and boundaries](../docs/specs/system.md)). The File Archivist (`advisor.files`) cites the
descriptions that list a file's PUID beside its own judgement of whether the format is open, and
registers the build with `dd-sources prepare`; [`mcp-fdd`](../mcp-fdd/README.md) serves them to
any MCP client.

## Install

From PyPI (an alpha, hence `--pre`):

```sh
pip install --pre data-director-format-sustainability
```

The package holds no format descriptions: `dd-format-sustainability fetch` builds them where it
is installed ([Building the descriptions](#building-the-descriptions)).

## Building the descriptions

Nothing of LoC's is committed or packaged: the Library states no terms for reusing the
descriptions, so each installation builds its own copy (below).

`dd-format-sustainability fetch` downloads
[`fddXML.zip`](https://www.loc.gov/preservation/digital/formats/fdd/fdd_xml_info.shtml) (about
4 MB) and builds `fdd.jsonl.gz`, one line per description, and `manifest.json` in the data
directory: `src/dd_format_sustainability/data/`, or the directory `DD_FORMAT_SUSTAINABILITY_DATA`
names. `dd-format-sustainability check` says whether a build is there and matches its manifest.
`dd-sources prepare` does the same through the File Archivist, with the Data Director's other
built sources.

LoC rebuilds the zip after each change to a description and gives it no version, so a build cannot
be pinned to the bytes of a download as other sources are. It is named instead by the month it was
retrieved (`loc-fdd:2026-12`). `fetch` keeps that month's zip (`fddXML-2026-12.zip`, in the data
directory or `--cache-dir`) and downloads it only if it is not there, so a machine downloads it at
most once a month and the same month builds the same bytes. The manifest records the month, the
SHA-256 of the zip and the SHA-256 and count of the records, and the loader refuses records that
do not match it. A build from an earlier month is still read; run `fetch` to build this month's.

The XML is read with expat, refusing any description that declares a document type, so no entity
is expanded, and any member of the zip larger than a description could be.

## Sources and licences

The code is under the MIT licence (`LICENSE`). The descriptions are the Library of Congress's
(`src/dd_format_sustainability/data/SOURCE.md`). The Library states no terms of use for them. They
are largely a work of the United States Government, not subject to copyright in the United States,
but some have outside contributors and their status elsewhere is not stated, so the Data
Director's review of its sources adopted them with no redistributed copy (#952) until the Library
confirms, TODO(#1656). Source: Library of Congress, Sustainability of Digital Formats.

## Honest limits

- Each record keeps the identification, status, date and the text of the eight sustainability
  factors. LoC's description, quality and functionality factors, notes and references are left
  out; the record's `url` links to them.
- Many descriptions list no PUID, and some give PUIDs only at the level of a subtype (PDF's says
  "See note"), so a format PRONOM identifies may be found here by its media type or extension and
  not by its PUID.
- Markup is taken out of LoC's text: links keep their words but not their targets.
- A build holds the descriptions as they were in the month retrieved.

## Dependencies

None beyond Python 3.14's standard library.
