# dd-artefact-checks

Checks a published code or data folder for the basics that anyone reusing it needs: a README, a
licence, citation metadata, the code's dependencies and environment, file paths that work on
another computer, and files that can be read without proprietary software. With the `data` extra
it checks the data too: a data dictionary for each table, tables that are well formed, units for
numeric columns, and each file's format as read from its content. Each check is a fixed rule, so
the same folder always gets the same report.

```console
$ pip install "data-director-artefact-checks[data]"
$ dd-artefact-checks path/to/unzipped-archive -o report.json
```

```python
>>> from pathlib import Path
>>> from dd_artefact_checks import check_folder
>>> [(c["check"], c["status"]) for c in check_folder(Path("analysis"))["checks"]]
[('readme', 'met'), ('licence', 'met'), ('citation', 'not_met'), ('dependencies', 'met'),
 ('environment', 'not_met'), ('relative_paths', 'not_met'), ('text_formats', 'met')]
```

It is for studies of whether published artefacts *could* be reused, such as checking the
archive a paper links to, and for authors checking their own before deposit. It reads only the
folder it is given and needs no network access.

It is contract-free: the code checks use only the standard library, and the data checks use the
`data` extra, which installs [Frictionless](https://framework.frictionlessdata.io/) and three
contract-free Data Director libraries, [`dd-units`](../units/README.md),
[`dd-formats`](../formats/README.md) and [`dd-format-id`](../format-id/README.md). It can be
copied out and published on its own ([System and boundaries](../docs/specs/system.md)). Without
the extra, the data checks are left out of the report and its limitations say so.

## Install

From PyPI (an alpha, hence `--pre`):

```sh
pip install --pre data-director-artefact-checks
```

## The checks

Each check answers `met`, `not_met` or `not_applicable`, with evidence: the relative paths it
rests on and, for code, line numbers. A report never quotes a file's content, so it can be shared
without sharing the artefact.

| Check | Met when | Serves |
|---|---|---|
| `readme` | A `README*` file is at the top of the folder, or a file with "readme" as a word later in its name, such as `Survey_ReadMe.txt` (evidence `name_contains_readme`). | A README accompanies the data and code (TADA, SORTEE); supporting documentation (UKRI) |
| `licence` | A `LICENSE*`, `LICENCE*` or `COPYING*` file is at the top, or a top-level file has an `SPDX-License-Identifier:` line. The SPDX identifier is reported as written. | A clear licence (UKRI, FAIR R1.1, FAIR4RS, TADA, SORTEE) |
| `citation` | `CITATION.cff`, `codemeta.json` or `.zenodo.json` is at the top: metadata that can name the paper the artefact belongs to. | The artefact links to its manuscript (TADA); citation information (UKRI) |
| `dependencies` | Code or notebooks are present and a file names their dependencies (such as `requirements.txt`, `pyproject.toml`, `environment.yml`, `DESCRIPTION`, `renv.lock`, `package.json`, `Project.toml`, `Makefile`). Not applicable to a folder without code. | Dependencies (TADA) |
| `environment` | Code or notebooks are present and the environment is described: a container (`Dockerfile`, Apptainer), a lock file with exact versions (`uv.lock`, `renv.lock`, `Manifest.toml`), Nix or Guix, or a `.devcontainer` or `binder` directory. Not applicable to a folder without code. | Software versions, computational environments (TADA) |
| `relative_paths` | No string literal in code or notebooks starts with a path on one person's computer: `/home/…`, `/Users/…`, `/mnt/…`, `/scratch/…`, `~/…`, `C:\…` and the like. Each one is reported by file and line. | Relative file paths (TADA) |
| `text_formats` | Every file can be read as text (no NUL byte in its first 8 KB) and none is in a format that needs proprietary software (`.docx`, `.xlsx`, `.sav`, `.dta`, `.mat`, `.pdf` and others). Each other file is listed with why: `binary` or `proprietary_format`. | Files open in a text editor (TADA); interoperable, non-proprietary formats (UKRI, SORTEE) |

### The data checks

These run with the `data` extra. The first three read CSV and TSV files (tables); a file named as
a codebook or data dictionary is not one of them. Each is not applicable to a folder with no
tables, or, for `file_formats`, with no files but code.

| Check | Met when | Serves |
|---|---|---|
| `data_dictionary` | Each table's columns are explained: by a Frictionless data package (`datapackage.json`) or CSVW metadata (`*-metadata.json`) that describes the table's fields, by a file named as a codebook, data dictionary or list of variables (in any format), or by a text file such as a README that names at least 80% of the table's columns. Evidence pairs each table with what explains it, or lists it as `no_dictionary`. | Data richly described (FAIR R1, R1.3); supporting documentation (UKRI) |
| `tables_well_formed` | [Frictionless](https://framework.frictionlessdata.io/) validates every table: no blank or duplicate header, every row as wide as the header, no blank rows, up to 10,000 rows each. In each column, at most one spelling of a missing value (`NA`, an empty cell, `-999` and the like) is used. Each error is reported with Frictionless's error type, and its row and column. | Community standards: the Frictionless Table Schema (FAIR R1.3) |
| `units` | Every numeric column has a unit that reads as a [UCUM](https://ucum.org/) code by [`dd-units`](../units/README.md), or says it has none. The unit is read from a data package field's `unit`, from a data dictionary table's units column, or from the column's name (`mass (kg)`, `depth [m]`, `mass_kg`). Identifier, code and calendar columns (`site_id`, `year`) are not asked for one. Each column is reported with its UCUM code, or as `no_unit` or `not_ucum`. | Qualified references for measurements (FAIR I2, R1) |
| `file_formats` | No file but code is in a proprietary format, as identified from its content against [PRONOM](https://www.nationalarchives.gov.uk/PRONOM/) by [`dd-format-id`](../format-id/README.md), not from its declared media type. Whether a format is open and structured comes from `openness.json`, a table by PRONOM identifier; a format it does not list is not judged. | Open formats (FAIR I1; UKRI; 5-star open data) |

With the `data` extra the report also lists, under `formats`, each file but code with its PRONOM
identifier and name, how it was identified (`signature`, `container`, `extension` or `none`), and
whether its format is open and structured (`null` where the table does not judge it). A caller can
rate a dataset from these, as 5-star open data does: two stars for structured data, three for
structured data in an open format. PDF, for example, is open but not structured; Excel is
structured but not open.

A report also counts the folder's files, code files, notebooks and tables, and lists its
limitations.

## What it does not do

Like the work it was written for, it measures only what is needed on the way from a paper to the
reuse of its artefacts, and nothing about their value:

- It says whether something is **present**, never whether it is adequate: a one-line README
  meets `readme`. It does not judge quality, correctness, completeness or the likelihood of
  reuse.
- It reads the folder and not the repository's record. A deposit often gives its licence and
  citation only in its DOI record, so read `licence` and `citation` beside that record.
- It does not identify a licence from a licence file's text. Use an SPDX matcher for that, and
  check an SPDX identifier against the [SPDX licence list](../mcp-spdx/README.md).
- A binary file is not necessarily a problem. Images, PDF, HDF5 and NetCDF are binary, open
  formats. `text_formats` lists them so that a person can decide; `file_formats` judges whether
  each is open.
- It does not judge whether a data dictionary explains a column well, whether a unit is the right
  one, or whether a value is plausible. A table's types are inferred from a sample of rows, and
  formats that PRONOM has no signature for (CSV among them) are identified by their extension.
- It does not run the code or check that it reproduces anything.
- It does not read version-control or tool directories (`.git`, `__pycache__`,
  `node_modules`, virtual environments) or other hidden directories, and does not follow
  symbolic links. The report's limitations name each hidden directory it left out.
- It reads files of at most 1 MB for SPDX lines and absolute paths. A notebook's line numbers are
  those of the file as stored, which for `.ipynb` is JSON.

The DOI records of the [PID resolver](../mcp-pid/README.md) give the other half: whether the
artefact's identifier resolves, its licence, its version and the paper it is related to.

## Credits and dependencies

The code checks depend on nothing beyond Python 3.14's standard library. The `data` extra
installs [Frictionless](https://framework.frictionlessdata.io/) (MIT), by the Open Knowledge
Foundation and Datopian, which reads and validates the tables; `dd-units`, which reads units as
UCUM codes; and `dd-format-id` and `dd-formats`, which identify formats with
[fido](https://github.com/openpreserve/fido) (Apache 2.0) against The National Archives'
PRONOM (Open Government Licence v3.0). The checks were chosen from the UKRI research data policy,
TADA, SORTEE, FAIR, FAIR4RS and 5-star open data, as the points that any software or data
artefact in any field needs for reuse, and that can be measured by rule.

Licence: MIT ([LICENSE](LICENSE)).
