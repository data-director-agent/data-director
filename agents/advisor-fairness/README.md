# advisor.fairness

**Model-backed alpha** (`0.3.0a1`): the FAIR Assessor persona
([Agents](../../docs/specs/agents.md)). Rules decide what the record meets, and a model, on by
default, writes the recommendations. It gives no FAIRness evaluation.

The FAIR Assessor looks at a dataset's metadata: a published dataset's, or the project's draft
metadata record while it is written. It serves three steps of the Blueprint's process flow (§8.2):

| Step | Input | What it does |
|---|---|---|
| `deposit.fairness` | `ProjectMetadataDraft` | Before submission, checks the project's draft record against the same checks, so that the researcher can still act on them. The step is ours, in no figure of the Blueprint. |
| `post.fairness` (R12) | `PublishedRecord` | Checks the metadata given for the published dataset against a short list of FAIR-related presence checks. |
| `post.retrofit` (R9) | `PublishedRecord` | Recommends what to add to the record for each check not met. |

All three steps are optional and advisory. The agent changes no record: the researcher decides what
to submit to the repository.

It also gives **feedback on the project's draft metadata at any time** (#430, #432), beyond that
step, so that each improvement to the record is visible as it is made: a positive feedback loop.
The orchestrator asks it whenever a researcher wants to know how FAIR their description is so far.
The draft is the Metadata Librarian's (`advisor.metadata`). The assessor takes nothing from the
Metadata Reviewer (`advisor.quality`, `deposit.validate`), which checks that a record is complete
enough to deposit and is the step that decides it. The two share a few presence checks (title,
creators, keywords, licence) and differ in purpose: the reviewer's score is about completeness and
the assessor's tallies are about the FAIR principles. `deposit.fairness` never gates the deposit
and marks no other step done.

## Input and output

It accepts two classes:

- `PublishedRecord` holds a published dataset's metadata as the researcher gives it: `identifier`
  (a DOI or URL), `title`, `description`, `licence`, `keywords`, `creators`,
  `creator_identifiers` (such as ORCID iDs), `formats` (media types), `related_identifiers` and
  `access_protocol`. With neither an identifier nor a title, the agent abstains.
- `ProjectMetadataDraft` asks for feedback on the project's metadata record. It mixes in the
  core's `GivenProjectMetadataRecord`, so in a project the conductor gives the record's latest
  version, whatever its state (`project_metadata_draft`), and the version a person approved last
  (`project_metadata_approved`). Outside a project, a caller sends the record as `draft_text`.
  The record is read in DataCite's JSON form, as the librarian drafts it for most repositories,
  and a value it leaves null reads as not given (`datacite.py`). A draft in another standard, such
  as Dublin Core for a repository that declares it, is not read yet: the version's standard is
  not given with it, and the agent abstains and says what it needs, as it does with no record or
  text that is not a JSON object.

`FairnessReport` holds one `FairCheck` per rule: the FAIR sub-principle (`F1`, `R1.1`, …), the
check's short identifier, the community `indicators` it bears on and their `maturity`
([below](#community-indicators)), whether it is `met`, and, for a check to act on, a `recommendation` with
its `recommendation_derivation` (`template` or `model`). The feedback is shaped to be constructive:

- **What is met comes first.** `checks` lists the checks met, then those to act on, most
  important first, then those left until deposit.
- **A tally for each of F, A, I and R** (`principle_tallies`): how many of its assessed checks the
  record meets. It is a count of presence checks, not a FAIR score (R4).
- **Next steps** (`next_steps`): the one or two checks to act on that matter most, by the rule
  table's `priority`.
- **What has changed.** For a draft, `newly_met` marks each check met now that the approved
  version (`compared_with`) did not meet. `assessed_version` names the version assessed.
- **What a draft cannot meet yet.** The DOI, the identifier in the record and how the data are
  accessed are supplied by the repository at deposit. A draft that lacks them has those checks
  marked `after_deposit`, with no recommendation, and they are not counted.

- **A 5-star open data rating** (`open_data_stars`, with `next_star_needs`):
  [below](#5-star-open-data).

It also lists the assessor's `limitations`. The app shows the tallies in the project area,
recognising the report by its class ([FAIR feedback](../../docs/ui/fair-feedback.md)). Comparing
with the previous assessment, rather than the approved version, is TODO(#1417).

## What it does

It applies the rules in `src/dd_agent_advisor_fairness/checks.yaml` to its input, or to a
published DOI's registered record ([below](#the-registered-record)) (`rules.py`): for example, whether the identifier is a DOI (F1), keywords are given (F2), the
formats are open (I1), related identifiers are given (I3), there is a licence (R1.1) and every
creator has an identifier (R1.2). Three more are checks of a published record's files, made only
where the files were checked ([below](#the-records-files)): a data dictionary (R1), well-formed
tables (R1.3) and units (I2). Whether a check is met is always decided by these rules, and so
are the order, the tallies and the next steps (`feedback.py`).

The recommendation for each check to act on comes from a writer (`write.py`):

- `template`: the rule table's own text, the same for every record. It needs no key.
- `model` (the default): a model is sent the record as given and the unmet checks with their template text, and
  writes a recommendation tailored to the record, such as naming the creator who has no
  identifier or saying what the description leaves out. Each is checked before it is used: one
  for a check not sent, an empty or overlong one, or one naming a DOI, ORCID iD or web address the
  record does not give, is dropped, and that check keeps its template text, marked `template`. A
  refusal, a reply that does not match the schema or a model that cannot be reached leaves every
  recommendation as the template's. The statement says which happened.

### Community indicators

Each check names the indicators it bears on (`indicators`), so that the report can be read beside
a community tool's:

- the [RDA FAIR Data Maturity Model](https://doi.org/10.15497/RDA00050) (v1.0, 2020), such as
  `RDA-F1-01D`;
- the [FAIRsFAIR data object assessment metrics](https://doi.org/10.5281/zenodo.6461229) (v0.5,
  2022) that [F-UJI](https://github.com/pangaea-data-publisher/fuji) implements, such as
  `FsF-F1-02D`.

`maturity` is the RDA model's priority of the check's first RDA indicator: `essential`,
`important` or `useful`. A check tests only part of what an indicator asks; for example
`keywords-present` is one attribute of `RDA-F2-01M`'s rich metadata. Both documents are under
CC BY 4.0; only their identifiers are used. Choosing which framework the Data Director adopts is
#431.

### The licence and formats

Where the deployment grants them, it looks up the licence and the formats through the harness's
tool gateway (`openness.py`). Both servers read a local copy, so nothing leaves the deployment.

- **Licence** ([`mcp-spdx`](../../mcp-spdx/README.md), `spdx.get_licence`): a licence the SPDX
  licence list marks as free (`isFsfLibre`) or open source (`isOsiApproved`) meets
  `licence-open`, as well as the open data licences the rule table lists, which SPDX does not
  mark (such as `ODC-By-1.0` and `PDDL-1.0`). So `MIT` for code counts, and `CC-BY-NC-4.0` does
  not. `licence_outcome` says what became of the lookup: `found`, `not_found` (not an SPDX
  identifier), `not_asked` (no server granted; only the table's licences count) or
  `unavailable`. The report cites the SPDX record (`tool:spdx/<id>`).
- **Formats** ([`mcp-fdd`](../../mcp-fdd/README.md), `fdd.find_format_descriptions`): the Library
  of Congress's sustainability description of each declared media type, listed in
  `format_descriptions` and cited (`tool:fdd/<fdd_id>`). The descriptions are prose, not a verdict
  on whether a format is open, so they decide no check.

Whether a format is open and structured comes from one table, `formats.yaml`, by media type
(`formats.py`), which both `open-format` and the 2-star and 3-star rating read, so they cannot
disagree: PDF, PNG and plain text are open but not structured; Excel is structured but not open.
Where the record's files were checked, the formats identified in them decide instead
([below](#the-records-files)).

To grant them, list the servers in the deployment's tool configuration and grant `spdx` and `fdd`
to `advisor.fairness` in the institutional profile (`tool_servers`).

### 5-star open data

The report rates the data on Tim Berners-Lee's [5-star open data](https://5stardata.info/) scheme
(`stars.py`, `stars.yaml`), by rule: one star for an open licence (`licence-open`), two for a
machine-readable structured format, three for one that is also non-proprietary (such as CSV
alongside a spreadsheet), four for a DOI (`identifier-is-doi`) and five for links to other
outputs (`related-identifiers-present`). The formats are those identified in the record's files
where they were checked, and otherwise those its metadata declare; `open_data_stars_from` says
which (`files`, or `registered` or `given` for the declared formats). The
stars are cumulative: a record has as many as it meets in a row from the first, and
`next_star_needs` says what the next one needs. A draft's rating stops at the fourth star, whose
DOI the repository supplies at deposit. It rates how open the data are, not how FAIR.

### The registered record

For a published record whose identifier is a DOI, it resolves the DOI where the deployment grants
it the PID resolver's DOI tools ([`mcp-pid`](../../mcp-pid/README.md), #704). It calls
`datacite.get_doi`, then `crossref.get_doi`, through the harness's tool gateway (`resolve.py`), and
makes the checks on the record the registration agency holds, which is what others see, rather
than on what the researcher typed:

- Each check says what it was made on (`assessed_from`): `registered`, or `given` where the DOI
  was not resolved or the agency does not give the field. DataCite gives every field the rules
  check; Crossref gives no keywords, formats or creator identifiers, so those are taken from what
  was given.
- `registry_outcome` says what became of the DOI: `resolved`, or `not_asked` (no resolver is
  granted), `not_doi`, `not_found` or `unavailable`. A limitation says the same in words.
- `record_differences` names each field in which what was given and the registered record
  disagree: a title or licence that differs, or creators, keywords or formats given that the
  registered record does not hold. Creators' names match whatever the order of their parts. The
  values are in the records cited, not copied into the report.

The report cites the DOI record (`tool:datacite/<doi>` or `tool:crossref/<doi>`). A licence the
registry gives as a Creative Commons or Open Data Commons URI is read as its SPDX identifier. Only
the DOI leaves the deployment ([what is sent](../../mcp-pid/README.md#what-is-sent-and-to-whom)).
To grant the resolvers, grant `datacite` and `crossref` to `advisor.fairness` in the institutional
profile (`tool_servers`), as for the Linking Adviser.

### The record's files

For a published record with an identifier, it also checks the record's files, where the
deployment grants it the artefact checks server ([`mcp-artefact-checks`](../../mcp-artefact-checks/README.md),
#1677). It calls `artefact-checks.check_published_artefact` through the harness's tool gateway
(`artefacts.py`). The server downloads a Zenodo or figshare record, or a GitHub repository, and
checks whether the files hold a README, a licence, citation metadata, a dependency file, a
described environment, relative file paths and files readable as text.

- `artefact_checks` lists each check: `met`, `not_met` or `not_applicable`, with the files it
  rests on (`path`, or `path:line`).
- `artefact_fetch_outcome` says what became of the files:
  - `fetched`;
  - `not_asked`: no server is granted;
  - `unsupported`: not a Zenodo, figshare or GitHub identifier;
  - `not_found`, `too_large` or `unavailable`.
- A limitation says the same in words.

These checks are of presence only, and are kept apart from the FAIR checks and their tallies.

Where the server has its data checks, the files also decide four FAIR checks, each marked
`assessed_from: files` (#1684):

- `open-format` (I1): at least one file is in an open format and none in a proprietary one, as
  identified from the files' content against PRONOM, not the media types declared. The 2-star and
  3-star rating reads the same formats.
- `data-dictionary` (R1), `tables-well-formed` (R1.3) and `units-given` (I2): the server's
  `data_dictionary`, `tables_well_formed` and `units` checks. Each is assessed, and counted in the
  tallies, only where the files were checked and it applies to them, such as a data dictionary
  where there are tables.

Where the files were not checked, these three are left out, `open-format` and the stars rest on
the declared formats, and a limitation says so. The report cites the tool's record (`tool:artefact-checks/<identifier>`) as well as its input. A draft
has no DOI yet, so its files are not checked.

Its grounding mode is `retrieval`: it records reading its input as a retrieval, and the gateway
records each tool's answer.

To grant the server, list it in the deployment's tool configuration and grant it to
`advisor.fairness` in the institutional profile (`tool_servers`). A download must finish within
the gateway's 60-second call limit, so set the server's `DD_ARTEFACT_CHECKS_MAX_BYTES` modestly,
such as 20 MiB. No deployment grants it yet.

## Settings

| Variable | Values |
|---|---|
| `DD_FAIRNESS_WRITER` | `model` (default) or `template` (no model, no key). `anthropic` is the older name for `model` with `DD_MODEL_PROVIDER=anthropic`. |
| `DD_MODEL_PROVIDER`, `DD_MODEL_ID`, `DD_MODEL_BASE_URL` and the provider's key | Unless `template` (`dd_sdk.model_provider`). The default model for Anthropic is `claude-sonnet-5-5`. |

Unless it is set to `template`, the record's metadata as the researcher gave them, or as the draft holds them, are sent to the configured model
([AI models](../../docs/guide/operations/ai-models.md)). An unknown value or an unusable model
setting stops `dd-advisor-fairness serve` at start-up.

## What it does not do

- It is not a FAIRness evaluation, and the Blueprint does not ask the tool to replicate one (R4).
- It resolves only a DOI, and only through the PID resolver where it is granted. It does not read
  the repository's landing page. It reads the record's files only through the artefact checks
  server, where one is granted. Running a community FAIRness tool such as F-UJI is TODO(#704).
- It does not discover related datasets or outputs: TODO(#954).
- It changes no record, draft or published.

## Reuse

`datacite.py` reads a record, DataCite's JSON form unless another standard is named, through the
pivot terms of its standard's definition in `dd-metadata-records`, the neutral library that holds
the codecs and definitions, and imports nothing from the Data Director contract.

## Run it

```sh
uv run dd-advisor-fairness serve --port 8117
uv run workbench invoke --agent advisor.fairness --input workbench/samples/published-record.json
uv run workbench invoke --agent advisor.fairness --input workbench/samples/project-metadata-draft.json
uv run pytest agents/advisor-fairness
```

With no model key, set `DD_FAIRNESS_WRITER=template` first. The model path runs against `dd_sdk.testing.FakeModel`;
no test needs a key.
