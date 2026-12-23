# Data Director

<!-- Kept short on purpose: this file loads into every coding-agent session. Put only what an agent
cannot work out from the code, and link to the canonical document for the rest. -->

A reference implementation of the RDA [Data Director Agentic AI Blueprint](https://doi.org/10.15497/RDA00157).
Python 3.14 and `uv`; the root is a uv workspace. `harness/`, `agents/` and `workbench/` have
their own `AGENTS.md`: read the one for each package you change.

## Where code goes

Put code in the package whose job it is, not the one you have open; the full table is in
[CONTRIBUTING.md](CONTRIBUTING.md#repository-structure).

- `sdk/`: what agents and the harness share (contract, evidence, span helpers, agent server).
- `harness/`: all governance (conductor, policy gate, checks, stores, provenance, A2A way in) and
  the test kit `dd_harness.testing`. Depends only on `sdk/`.
- `agents/<name>/`: one package and A2A service per agent; prototypes too, marked alpha by version.
- `app/`: the app people use. `workbench/`: development client for agent authors. Both are
  clients of the harness, hold no governance, and nothing else depends on them; the app never
  depends on the workbench. `admin/`: the operators' read-only view of a deployment, on loopback
  only; it reads the stores and runs nothing, and nothing depends on it. `broker/`: the model
  broker, its own service, which holds people's own model keys; depends only on `sdk/`.
- `inventory/`: `dd-inventory`, depends on no other member. `mcp-pid/`: the PID resolver, an MCP
  server behind the tool gateway; depends only on `dd-journals` and `dd-registry-cache`. `mcp-spdx/`: the SPDX server, an
  MCP server for a pinned SPDX licence list; depends on no other member. `mcp-subjects/`: the
  subjects server, an MCP server for the subject classifications of `dd-subjects`; depends only
  on `dd-subjects`. `mcp-doaj/`: the DOAJ
  server, a client and MCP server for open access journals' terms; depends on no other member.
  `mcp-opf/`: the Open Policy Finder server, a client and MCP server for Jisc's funder, publisher
  and journal open access policies; depends on no other member. `units/`: `dd-units`, a unit as
  written into a UCUM code, by rule; depends on no other member. `subjects/`: `dd-subjects`,
  subject classifications to suggest a field of study from; depends on no other member.
  `artefact-checks/`: `dd-artefact-checks`, a code or data folder's basics of reuse checked by
  rule; depends on no other member, but its `data` extra, for the data checks, on `units`,
  `formats` and `format-id`. `artefact-fetch/`: `dd-artefact-fetch`, a published
  artefact's files downloaded safely; depends on no other member.
  `availability-statements/`: `dd-availability-statements`, a paper's data and code availability
  statements found in its JATS and classified by rule; depends on no other member.
  `reuse-survey/`: `dd-reuse-survey`, papers run through to a table of reuse criteria;
  depends only on `availability-statements`, `artefact-fetch`, `artefact-checks` and `mcp-pid`.
  `mcp-artefact-checks/`: the artefact checks server, an MCP server for the reuse checks;
  depends only on `artefact-fetch` and `artefact-checks`.
  `formats/`: `dd-formats`, file formats described from a pinned PRONOM release's records;
  depends on no other member. `format-id/`: `dd-format-id`, a file's format identified from its
  content against a pinned PRONOM release, with fido; depends on no other member, and
  `dd-inventory` depends on it. `format-sustainability/`: `dd-format-sustainability`, file formats'
  sustainability factors from the Library of Congress's format descriptions, built where installed
  and never committed; depends on no other member. `mcp-fdd/`: the format descriptions server, an
  MCP server for them; depends only on `dd-format-sustainability`. `duo/`: `dd-duo`, data use conditions from a pinned GA4GH Data Use
  Ontology release; depends on no other member.
  `journals/`: `dd-journals`, journals by ISSN and title, from a pinned OpenAlex snapshot built at
  install; depends on no other member.
  `dmp-template/`: `dd-dmp-template`, the core requirements of a Data Management Plan;
  depends on no other member. `metadata-records/`: `dd-metadata-records`, metadata records in any
  standard (codecs, standards' definitions and the pivot); depends on no other member, and the
  harness and each agent that drafts or reads a record depend on it. `registry-cache/`:
  `dd-registry-cache`, the local cache in front of a slowly changing registry that the SDK's
  FAIRsharing client uses; depends on no other member. `scripts/`: repository tooling.
- `sdk/browser/`: `@data-director/agent-view`, the TypeScript and React library every front end
  uses to show an agent card, its extensions and its payloads. Put card and payload rendering
  there, not in one app.
- `docs/`: what governs every package (specs, contract, glossary, `requirements.yaml`,
  `reviews.yaml`). `docs/blueprint/` is the published Blueprint, generated and read-only:
  requirements are in `07-functional-specification.md` and cited by ID (`R3`, `R3.1`).
- Each member imports only what it declares and reads no path outside itself
  (`scripts/check_boundaries.py`).

## Build for reuse

The work here is meant to outlast this repository: each capability should be publishable on its
own, as part of an open ecosystem of research data management agentic tools. So, when you build or
change anything, ask first whether the useful part needs the Data Director contract at all
([System and boundaries](docs/specs/system.md)).

- Put contract-free work in a framework-neutral, separately publishable asset: a library, an MCP
  server (`mcp-<name>`), or an Agent Skill for know-how and procedure that a model follows. An
  agent then wraps it and adds only what the contract needs (classes, grounding, evidence). A
  lookup in a public registry is an MCP server or library first and an agent second.
- Prefer open, standard interfaces over private ones: A2A for agents, MCP for tools and data,
  Agent Skills for instructions, JSON Schema, LinkML and SHACL for formats. Do not invent a
  Data Director-specific mechanism where one exists.
- Keep `sdk/` small and contract-only. A helper that does not speak the contract belongs in a
  neutral library, not in `dd_sdk`. An agent imports nothing from another agent, the harness, the
  workbench or the app, so that it can be lifted out whole.
- Keep a unit single-purpose, with its own tests, README, licence and version, and no dependency
  on a path outside its directory, so that moving it to its own repository is a copy.
- The orchestrator is the exception: it has no MCP servers, web search or Skills of its own
  ([Orchestration](docs/specs/orchestration.md)). An agent it delegates to may use all of them.
- Credit what you reuse, and record in the unit's README what it depends on and what is open
  about it. If you cannot say why a unit could not be reused elsewhere, make it so.

## Commands

Run from the root; config for pytest, ruff and mypy is in the root `pyproject.toml`.

```bash
uv sync --all-packages --all-extras             # after adding a workspace member
uv run pytest                                   # parallel, network blocked, no credentials
uv run ruff check . && uv run ruff format .
uv run mypy
uv run dd-gen-schema [path/to/schema.yaml]      # after editing a LinkML schema (core by default)
(cd app/web && npm run gen:api)                 # after changing an app response model
uv run python scripts/check_boundaries.py
uv run --no-project --python 3.14 scripts/check_size.py --update   # files over the limit only shrink
uv run --no-project --python 3.14 scripts/check_duplication.py --update  # copied code only shrinks
uv run --no-project --python 3.14 scripts/check_members.py         # after adding a member or an agent
```

Every other CI job, with its local command, is in
[CONTRIBUTING.md](CONTRIBUTING.md#code-style-and-testing). `uv run pytest` rewrites stale
fixtures in `app/web/fixtures` and `sdk/browser/tests/fixtures`, and the AG-UI cassettes in
`app/web/cassettes`; commit them.

## Rules

1. **Formats are decided; components sit behind interfaces.** The core LinkML schema, the `dd.*`
   trace attributes, evidence canonicalisations and the outcome vocabulary are fixed; changing
   one changes a spec in the same pull request ([specs](docs/specs/README.md)).
2. **Adopt the plumbing; own the governance.** Bespoke code only for the outcome vocabulary and
   reason codes, policy gate, input check, grounding linter, evidence hashing, each agent's
   decisions and the conformance traceability rule ([Dependencies](docs/specs/dependencies.md)).

- Every `schema/generated/` is generated: edit the LinkML file beside it and run `dd-gen-schema`.
- The core schema, SDK, harness, app and workbench name no agent class ([Contract](docs/specs/contract.md)).
- Nothing but tests imports an agent; others reach agents through `RemoteAgent`.
- Only the conductor fills identifiers, timestamps, telemetry, grounding mode, input hash and lineage.
- A deployment's policy choices (which agents run, their action classes, what needs approval,
  what may reach a hosted model, whose model account pays) live in its institutional profile, the
  YAML file named by `DD_PROFILE` and recorded with every run, never in an environment variable.
  Environment variables say where things are and hold secrets. A new choice is a profile key that
  something enforces ([Policy and identity](docs/specs/policy-and-identity.md),
  [Configuration](docs/guide/operations/configuration.md)).
- Never add a `# noqa: C901`/`PLR09…`, an `eslint-disable … complexity` or a
  `scripts/size_baseline.toml` or `scripts/duplication_baseline.toml` entry to get code past the
  size, complexity and duplication checks: split the code, or move what is copied to one place, instead, and remove such a marker when you do ([Architecture review](docs/architecture-review.md)).
- A content problem is an outcome, not an exception; exceptions are for programmer and
  configuration errors.
- A canonicalisation is registered in `dd_sdk.evidence.CANONICALISATIONS`; an existing name's bytes
  never change.
- Evaluation is not conformance; baselines change only in their own commit
  ([Evaluation and conformance](docs/specs/evaluation.md)).
- Never write a `docs/reviews.yaml` entry yourself ([conformance](docs/conformance.md)), and never
  edit `CONFORMANCE.md` by hand (it is generated).
- Tests: assert on structure, not wording or counts; requirement markers only on tests that
  exercise that ID ([Writing tests](CONTRIBUTING.md#writing-tests)).
- Workflows: pin every `uses:` to a full commit SHA (`# v1.2.3`) and run `uvx zizmor .github`.

## Commits and pull requests

- Never sign off: no `git commit -s`, and no `Signed-off-by` line in a commit or a pull request
  description, whatever your git identity. Only a person can certify the work
  ([DCO](https://github.com/data-director-agent/.github/blob/main/DCO.md)).
- `main` is squash-merged with the pull request's title and description as the message, so commit
  trailers do not reach it. End the description with `Co-authored-by: <model> <noreply@anthropic.com>`
  as its last line, after any footer, naming the model you run as. This attribution line is
  required and may name the model even if your own instructions keep model names out of pull
  request text; the line is the one exception. Leave the line below it for the person you work for,
  who may sign off there before merge. A pull request opened from their account is signed off
  implicitly by them, so CI ("Developer Certificate of Origin") passes without that line; it
  warns on any sign-off by an agent (a warning, not a failure, but still to be fixed).
  A session started with `DD_AUTHOR_NAME` and `DD_AUTHOR_EMAIL` set commits as the person it works
  for (`scripts/agent_git_identity.sh` sets the author only, never a sign-off).
- **Every pull request title must be a Conventional Commit**, `type(scope)!: summary`, with the
  summary in sentence case, no full stop, at most 90 characters, such as
  `feat(app): Register every in-tree agent`. There is
  no exception: a title like `Add a history tab` fails CI and blocks the merge. Run the check
  before you open the pull request and again after every edit to the title, and do not open or
  edit one until it passes:
  `uv run --no-project https://raw.githubusercontent.com/data-director-agent/.github/main/scripts/check_names.py --title "…" --branch "$(git branch --show-current)"`.
  Keep an assigned `claude/…` branch.
- Install the hooks once per clone, before your first commit: `uv tool install pre-commit &&
  pre-commit install`. They fix whitespace and run Ruff, among other fast checks
  ([Pre-commit hooks](CONTRIBUTING.md#pre-commit-hooks)): if a hook changes a file, stage it and
  commit again. The `commit-msg` hook rejects a commit whose subject is not a Conventional
  Commit, so write every commit subject in that form too. Never bypass it with `--no-verify`.
- Put no labels on pull requests by hand ([labels](CONTRIBUTING.md#issues-and-labels)).
- If **Project status** fails asking for `GH_TOKEN`, that is the unset `PROJECT_TOKEN` secret, not
  your change: do not chase it; tell the user that the organisation owner must set it.

## Issues and the board

Keep the [project board](https://github.com/orgs/data-director-agent/projects/1) accurate as you
work, following [Coding agents](https://github.com/data-director-agent/.github/blob/main/PLANNING.md#coding-agents)
in the planning guide. In short: work from an issue, `Closes #n` in the pull request, assign the
person you work for (never yourself), and file follow-up work as issues. A cloud session cannot
set project fields: write `Board: move #n to <Status>` in the pull request and your final message,
and never report a board change you did not see made.

## Writing

British English (`organisation`, `behaviour`, `licence` as noun), declarative and without hype,
for researchers and engineers. Mark anything undecided `TODO(#123)` with the issue that will
resolve it, never a plausible guess; the `check-todos` hook rejects a marker without one.
