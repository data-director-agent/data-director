# dd-artefact-fetch

Downloads a published artefact's files into a new folder, so that they can be checked (for
example with [`dd-artefact-checks`](../artefact-checks/README.md)). It reads the identifier a
paper cites:

| Identifier | Host | Files |
|---|---|---|
| `10.5281/zenodo.N`, `zenodo.org/records/N` | [Zenodo](https://developers.zenodo.org/) | every file of the record, checked against its MD5 checksum |
| `10.6084/m9.figshare.N[.vV]`, `figshare.com/articles/…/N[/V]` | [figshare](https://docs.figshare.com/) | every file of the article, or of that version, checked against its MD5 checksum |
| `10.15131/shef.data.N[.vV]`, `orda.shef.ac.uk/articles/…/N[/V]` | [ORDA](https://orda.shef.ac.uk/), the University of Sheffield's figshare portal | as figshare |
| `github.com/owner/repo[/tree/ref][/releases/tag/tag]` | [GitHub](https://docs.github.com/en/rest/repos/repos) | the repository at that ref, or at its default branch, as GitHub's tarball |

Any other identifier is `unsupported`: the library never guesses where files might be.

```console
$ uv run dd-artefact-fetch 10.5281/zenodo.123 ./artefact
$ uv run dd-artefact-checks ./artefact
```

```python
>>> from pathlib import Path
>>> from dd_artefact_fetch import fetch
>>> result = fetch("https://github.com/owner/repo", Path("artefact"))
>>> result.outcome, result.files[:2]
('fetched', ['README.md', 'src/run.py'])
```

It is contract-free. It depends only on [httpx](https://www.python-httpx.org/) and imports no
other Data Director package, so it can be copied out and published on its own
([System and boundaries](../docs/specs/system.md)).

## Install

From PyPI (an alpha, hence `--pre`):

```sh
pip install --pre data-director-artefact-fetch
```

## Outcomes

`fetch` answers a `FetchResult` with one outcome. Every outcome but `fetched` leaves nothing on
disk.

| Outcome | When |
|---|---|
| `fetched` | Every file was downloaded (and checked, where the host gives a checksum). |
| `unsupported` | No rule here reads the identifier. |
| `not_found` | The host holds no such record (HTTP 404 or 410). |
| `empty` | The record lists no files. |
| `too_large` | The record declares more than `max_bytes` (refused before anything is downloaded), a download passes it, or an archive would unpack past it. |
| `checksum_mismatch` | A file's MD5 differs from the one the host publishes. |
| `unsafe_archive` | An archive holds a link, a device, an absolute path, a path with `..`, a member larger than it declares, or more than 20,000 members. |
| `unavailable` | The host could not be reached or kept failing after two retries. |

The folder must not exist yet, so nothing already there is overwritten. The default limit is
200 MiB (`--max-bytes`).

## Archives

Archives (`.zip`, `.tar.gz`, `.tgz`, `.tar`) are unpacked in place of the file, so that a checker
reads what they hold rather than one binary file:

- a GitHub tarball goes into the folder's root;
- any other archive goes into a folder named after it;
- a single top directory that holds everything, such as `repo-v1.0/` in a release archive, is
  left out.

An archive is someone else's file, so every member is checked before anything is written. Only
regular files and directories are allowed, with relative paths that stay inside the folder. The
counts and declared sizes are capped. Each file is then written with its bytes counted.

## Network

Each request names this library and where its source is, and nothing about who asked. With
`DD_REGISTRY_CONTACT` set, the command adds the operators' address as `mailto:` in the
User-Agent, as polite API use asks. A busy or failing host (HTTP 429 or 5xx) is asked twice more,
after 1 and 4 seconds.

## What it does not do

- It reads only the hosts above. Dryad, OSF, Dataverse, Software Heritage and other
  institutional repositories are not read yet; each is a rule and a listing to add. Another
  institution's figshare portal is one entry in `FIGSHARE_PORTALS` (`sources.py`), once its DOIs
  are seen to end in the figshare article number.
- It does not sign in, so restricted, embargoed or draft records are `not_found` or
  `unavailable`.
- A Zenodo concept DOI (one for all versions) is read as Zenodo resolves it, normally the latest
  version.
- A GitHub repository is read at a ref, which can move: record `result.source` and, where it
  matters, prefer a tag or an archived release with a DOI.
- It does not judge what it downloads.

## Credits and dependencies

It depends on httpx (BSD-3-Clause) and Python's standard library. It reads Zenodo's, figshare's
and GitHub's public REST APIs.

Licence: MIT ([LICENSE](LICENSE)).
