# dd-availability-statements

Finds a paper's data and code availability statements in its JATS full text. For each statement
it extracts the identifiers cited and classifies, by rule, how access is offered. It answers the
paper-side questions of a study of research artefacts:

- Does the paper say how to access its data or code?
- Which identifier does it cite?
- Is access open, restricted or only on request?
- If restricted, does it say why?

```console
$ uv run dd-availability-statements 10.1038/s41597-023-01234-5
$ uv run dd-availability-statements PMC10012345
$ uv run dd-availability-statements paper.xml
```

```json
{
  "outcome": "found",
  "article_type": "data-paper",
  "statement_present": true,
  "statements": [
    {
      "kind": "data",
      "source": "sec[@sec-type='data-availability']",
      "text": "The data are deposited in Zenodo (https://doi.org/10.5281/zenodo.123) …",
      "identifiers": [{"kind": "doi", "value": "10.5281/zenodo.123", "scheme": null}],
      "access": "repository",
      "access_classes": ["repository", "restricted"],
      "rules": ["deposited", "named-repository", "restricted", "repository-identifier"],
      "restriction_reasons": ["personal-data"],
      "restriction_justified": true
    }
  ]
}
```

It is contract-free. It depends on [httpx](https://www.python-httpx.org/) and
[lxml](https://lxml.de/) and imports no other Data Director package, so it can be copied out and
published on its own ([System and boundaries](../docs/specs/system.md)).

## Install

From PyPI (an alpha, hence `--pre`):

```sh
pip install --pre data-director-availability-statements
```

## Where statements are found

JATS has no single element for an availability statement, so the library reads each of these,
in document order:

- `<sec>`, `<notes>` or `<fn>` whose `sec-type`, `notes-type` or `fn-type` names availability,
  such as `data-availability` or `code-availability`;
- `<custom-meta>` whose `<meta-name>` is such a title, such as Springer Nature's "Data
  Availability";
- any `<sec>`, `<notes>`, `<fn>` or `<app>` titled, for example, "Data availability",
  "Availability of data and materials", "Code availability", "Data sharing statement" or "Data
  and code availability".

A statement inside one already found is not read again. Each statement's `kind` is `data`,
`code` or `combined`, from its type or title.

## Identifiers

The library reads `<ext-link>`, `<uri>` and `<pub-id pub-id-type="doi">` in the statement, and
any DOI or URL written in its text:

- A DOI is kept bare and lower-case, so it compares exactly with a DataCite or Crossref record.
  This also applies to a DOI written as a doi.org URL.
- An `<ext-link>` typed as a database (such as `gen` for GenBank) with no link is kept as an
  accession number, with that type as its `scheme`.

## Access

Classes come from phrase rules in
[`access_rules.toml`](src/dd_availability_statements/access_rules.toml), matched without regard
to case. Classes also come from the identifiers cited: a DOI prefix or host of a known repository
(`identifiers.py`) gives `repository`, and any other link gives `linked`.

| Class | Meaning |
|---|---|
| `repository` | In a repository or database: by identifier, by name, or "deposited in". |
| `linked` | At a DOI or URL that is not a known repository, such as a lab's website. |
| `restricted` | Not openly available ("cannot be made publicly available", "controlled access", embargoed). |
| `on_request` | From the authors on request. |
| `within_paper` | In the article or its supplementary material. |
| `not_applicable` | No data or code to share. |
| `unclear` | No rule applies. |

A statement often says several things, so:

- `access_classes` lists every class that applies, in the order above;
- `access` is the first of them;
- `rules` names each rule that matched, so that any classification can be traced and disputed.

For a restricted statement, `restriction_reasons` lists the kinds of reason it gives, following
UKRI's requirement that restricted access be justified: personal data, ethics or consent, a third
party or licence, or security or law. `restriction_justified` is true when it gives at least one.

## Full text

A DOI is looked up in [Europe PMC](https://europepmc.org/RestfulWebService) to find its PMCID,
and the full text is `/{PMCID}/fullTextXML`. Europe PMC serves full text for its open-access
subset only.

Each attempt has one `outcome`:

| Outcome | Meaning |
|---|---|
| `found` | The full text was read. |
| `not_found` | Europe PMC holds no PMCID for the DOI. |
| `no_full_text` | There is a PMCID, but no open full text. |
| `unavailable` | Europe PMC could not be reached. |
| `not_jats` | The input could not be parsed as XML. |

`statement_present` is only set when the outcome is `found`: a paper that could not be read is
not counted as lacking a statement. `article_type` gives the article's JATS `article-type` (such
as `research-article`, `correction` or `editorial`), so that a study can leave out articles that
never carry a statement.

With `DD_REGISTRY_CONTACT` set, the command adds the operators' address as `mailto:` in the
User-Agent. The XML is parsed with entities, DTDs and network access turned off.

## What it does not do

- It reads JATS only. It does not read PDFs, HTML or publisher-specific formats, so a paywalled
  paper is out of reach unless you supply its JATS.
- Its rules are phrases. They record what a statement says, not whether it is true: a cited
  identifier may not resolve, or may not hold what the paper describes. Check identifiers with
  the [PID resolver](../mcp-pid/README.md) and artefacts with
  [`dd-artefact-fetch`](../artefact-fetch/README.md) and
  [`dd-artefact-checks`](../artefact-checks/README.md).
- It uses no language model. A statement no rule reads is `unclear`, never guessed. Validate the
  rules against hand-coded statements before relying on them in a study.
- Statements outside these elements are missed, for example in the methods or in a
  supplementary file.

## Credits and dependencies

It depends on httpx (BSD-3-Clause), lxml (BSD-3-Clause) and Python's standard library, and reads
Europe PMC's public REST API.

Licence: MIT ([LICENSE](LICENSE)).
