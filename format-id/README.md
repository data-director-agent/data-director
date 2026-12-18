# dd-format-id

Identifies a file's format from its content, not its name, against a pinned
[PRONOM](https://www.nationalarchives.gov.uk/PRONOM/) release, with
[fido](https://github.com/openpreserve/fido). PRONOM, the technical registry of The National
Archives, gives each file format an identifier (a PUID, such as `fmt/353`).

```python
>>> from pathlib import Path
>>> from dd_format_id import default_identifier
>>> identifier, unavailable = default_identifier()
>>> identifier.identify(Path("survey.xlsx"))
Identification(method='container', pronom_ids=['fmt/214'], media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
```

fido reads the start and end of a file and matches them against PRONOM's byte signatures, then
its container signatures for ZIP and OLE2 files, and falls back to the file's extension. Each
step can match several formats, so every PUID found is kept, with the step that found it
(`signature`, `container`, `extension`, or `none`). `dd-formats` turns a PUID into its record.

`default_identifier()` gives fido, or, where fido cannot be loaded or the pinned files do not
match their hashes, `ExtensionIdentifier`, which guesses a media type from the extension and gives
no PUID, together with the reason; a caller should report that reason. `Identifier` is a
protocol, so a caller can pass in another identifier, such as one for tests.

It is contract-free: it imports no other Data Director package, so it can be copied out and
published on its own ([System and boundaries](../docs/specs/system.md)). `dd-inventory` and the
data checks of `dd-artefact-checks` use it. Identification is local: no file's bytes leave the
machine.

## The pinned signatures

fido 1.6.1 ships PRONOM v109 (2022), so it is given the signatures pinned in
`src/dd_format_id/pronom/` instead: a fido format file converted from a recent PRONOM release
and PRONOM's container signatures, each checked against its SHA-256 in `manifest.json` before it
is read. The identifier's `description` names both. `scripts/pin_pronom.py` rebuilds them after a
PRONOM release (about every two months); the manifest lists any format it could not convert and
any record PRONOM updated after the release:

```bash
uv run format-id/scripts/pin_pronom.py --version 125 --container 20260907
```

Then rebuild `dd-formats`' records from the same release (`formats/README.md`), so the two stay
on one release.

## Honest limits

- A signature match is evidence, not proof: a file can match several formats, or none, and a
  match by extension says only what the file is called.
- Formats PRONOM has no signature for are identified by extension at best.
- The signatures are those of the pinned release; a format added since is not known until the
  next pin.

## Credits and dependencies

- [fido](https://github.com/openpreserve/fido) (`opf-fido`), by the Open Preservation Foundation,
  Apache Licence 2.0. Only its extension table is taken from the copy it ships.
- PRONOM signatures, © Crown copyright, The National Archives, under the
  [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)
  (`src/dd_format_id/pronom/LICENCE.md`).

The code is under the MIT licence (`LICENSE`).
