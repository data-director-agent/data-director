# dd-reuse-survey

Runs a list of papers through to a table of reuse criteria: one row per paper and artefact cited,
one column per criterion. It also measures how far that table agrees with a person's coding of
the same papers. It is the instrument for a study of whether published research artefacts could
be reused: whether a paper says how to reach its data or code, and whether what it points to
carries what reuse needs.

```console
$ uv run dd-reuse-survey run papers.csv -o out/
$ uv run dd-reuse-survey agree labels.csv out/criteria.csv -o out/agreement.json
```

It joins four contract-free libraries and adds only the pipeline and the agreement measure:

- [`dd-availability-statements`](../availability-statements/README.md): a paper's availability
  statements and the identifiers they cite;
- the [PID resolver](../mcp-pid/README.md)'s DataCite and Crossref clients and cache: each DOI's
  record, licences, version and related works;
- [`dd-artefact-fetch`](../artefact-fetch/README.md): the artefact's files;
- [`dd-artefact-checks`](../artefact-checks/README.md): the files' basics of reuse.

It imports nothing else of the Data Director and runs without it.

## Install

From PyPI (an alpha, hence `--pre`):

```sh
pip install --pre data-director-reuse-survey
```

## Running a survey

`papers.csv` lists one paper per row, as a DOI or a PMCID, in a column named `paper`, `doi` or
`pmcid`. Other columns are ignored and duplicates are surveyed once. For each paper, `run`:

1. reads the paper's open-access full text from Europe PMC and finds its availability
   statements, the identifiers they cite and the article type;
2. reads the paper's own DOI record (from DataCite, then Crossref);
3. for each identifier cited (at most `--max-artefacts`, 5 by default; the paper's own DOI is
   never one):
   - reads the identifier's DOI record;
   - checks whether it names the paper among its related works (`links_back`), and whether it
     declares a version or a relation to another version (`versioned`);
   - downloads the artefact (at most `--max-bytes`, 100 MiB by default), checks it, and deletes
     the files unless `--keep`.

Each step that fails records an outcome, and the run goes on.

Outputs in `out/`:

| File | Holds |
|---|---|
| `results.jsonl` | One record per paper, written as each paper finishes: every statement, record, fetch outcome and check report, and the version of each library used. |
| `criteria.csv` | The criteria table, rebuilt from `results.jsonl` at the end of every run. |
| `cache/pid.sqlite3` | DataCite's and Crossref's answers, so a rerun asks neither again within a week. |

`--resume` skips papers already in `results.jsonl`, so a long run can be stopped and restarted.
It surveys again any paper whose full text was `unavailable`, because Europe PMC failed or timed
out: a passing outage should not leave a paper `unknown` for good.
Papers are surveyed one at a time, `--delay` seconds apart (1 by default). `--contact`, or
`DD_REGISTRY_CONTACT`, adds an operators' address to the User-Agent, as Crossref, DataCite and
Europe PMC ask of polite clients.

## Criteria

Each criterion is one of four values:

- `met` or `not_met`;
- `not_applicable`: it does not arise, for example artefact criteria for a paper that cites no
  artefact;
- `unknown`: it could not be judged, for example because the full text or a host could not be
  read.

`unknown` is never counted as `not_met`. A few columns hold a value instead.

| Column | Value | Serves |
|---|---|---|
| `paper`, `artefact` | The paper as listed; the identifier cited (empty on a paper's row with no artefact). | |
| `article_type` | The JATS article type, so corrections and editorials can be left out. | |
| `statement_present` | The paper has a data or code availability statement. | UKRI: a data access statement |
| `statement_access` | How the statement offers access: `repository`, `linked`, `restricted`, `on_request`, `within_paper`, `not_applicable` or `unclear` (all a paper's classes, `;`-separated, on a row with no artefact). | UKRI: how to access the data; restrictions justified |
| `identifier_cited` | The statement cites an identifier. | UKRI: cite the identifier |
| `identifier_resolves` | A DOI has a DataCite or Crossref record; a URL's artefact was fetched. | Persistent, unique identifier |
| `artefact_type` | The record's resource type (such as `Dataset`, `Software`). | |
| `licence_declared` | The record declares a licence. | A clear licence (UKRI, FAIR R1.1, TADA) |
| `licence_spdx` | The first licence given as an SPDX identifier, which a machine can act on. | A machine-actionable licence (UKRI) |
| `links_back` | The record names the paper among its related works. | The artefact links to its manuscript (TADA) |
| `versioned` | The record declares a version, or a relation to another version. | Versions have distinct identifiers (FAIR4RS, TADA) |
| `fetch_outcome` | `fetched`, `unsupported`, `not_found`, `too_large`, … (`dd-artefact-fetch`), or `not_attempted` for an accession number. | |
| `readme` … `file_formats` | Each check of [`dd-artefact-checks`](../artefact-checks/README.md) on the fetched files, its data checks included. | README, licence file, dependencies, environment, relative paths, text formats, data dictionary, well-formed tables, units, open formats (TADA, SORTEE, UKRI, FAIR) |

## Measuring agreement

Measure the instrument against people before using it in a study. Do it like this:

1. Draw a sample of papers.
2. Have a person code them by hand without seeing the survey's output, in a `labels.csv` with
   the criteria file's key columns (`paper`, and `artefact`, empty for a paper's row with no
   artefact) and any criterion columns they code. A blank cell is not coded.
3. Run `agree`. For each criterion it reports:
   - the rows both coded (`n`);
   - percent agreement;
   - Cohen's κ (Cohen 1960), which is agreement beyond chance and undefined when chance
     agreement is total;
   - a confusion matrix;
   - every disagreement, by paper.

   Labelled rows the survey did not produce are listed as `unmatched`. Read κ beside its `n`: a
   few rows give a hint, not a measurement.

The checks on an artefact's files are tested a second way. Seeded defects
(`dd_artefact_checks.defects`) take a folder that meets every check and break it in one named way
(no README, an absolute path, an `.xlsx` file, …). The tests require each defect to turn exactly
its own check to `not_met`.

## What it does not do

- It reads open-access full text from Europe PMC only. A paper with no open full text is
  `unknown`, not lacking a statement, so report how many papers could be read.
- It fetches from Zenodo, figshare and GitHub only. An artefact elsewhere is
  `fetch_outcome=unsupported`, and its file checks are `unknown`.
- Its classifications are rules. They say what is present, never whether it is adequate or
  correct, and they need the agreement check above before a study relies on them.
- It does not decide which papers to sample, or whether an article type belongs in a study.

## Credits and dependencies

It depends on the four libraries above, on [httpx](https://www.python-httpx.org/)
(BSD-3-Clause), and on Python's standard library. It reads Europe PMC's, DataCite's, Crossref's,
Zenodo's, figshare's and GitHub's public APIs. Cohen's κ is from J. Cohen (1960), "A coefficient
of agreement for nominal scales", *Educational and Psychological Measurement* 20(1), 37–46,
[doi:10.1177/001316446002000104](https://doi.org/10.1177/001316446002000104).

Licence: MIT ([LICENSE](LICENSE)).
