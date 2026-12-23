# System and boundaries

## Intent and scope

Data Director is built as separate packages in one uv workspace, so that each can be installed,
deployed and eventually moved on its own. This spec says what each package is for, what it may
depend on, which way the dependencies run, when a package may leave this repository, and where
each kind of asset is published. It also fixes what the word "harness" names.

| Member | Distribution | What it is |
|---|---|---|
| `sdk/` | `data-director-sdk` | What agents and the harness share: the core contract, evidence, span helpers and the A2A agent server. |
| `harness/` | `data-director-harness` | The governance of an invocation: conductor, policy gate, input check, grounding linter, source check, run store and provenance, its A2A way in, the AG-UI binding other ways in mount, and its test kit. Deployable. |
| `workbench/` | `data-director-workbench` | The development way in to the harness: CLI, viewer, evaluation, and a development configuration. Not deployed. |
| `app/` | `data-director-app` | The Data Director app that researchers use. A way in to the harness. |
| `admin/` | `data-director-admin` | A read-only view of one deployment for its operators: its health, agents, settings, and the runs and projects in its stores across every person. Listens on loopback only, with no sign-in. Not a way in: it runs nothing. |
| `broker/` | `data-director-model-broker` | The model broker: holds people's own model keys, sealed, and makes model calls for an agent that presents a model grant ([A person's own model account](model-accounts.md)). A separate service that runs as its own user. Not a way in. |
| `agents/<name>/` | `data-director-agent-<name>` | One package and one A2A service per agent ([Agents](agents.md)). |
| `inventory/` | `data-director-inventory` | The command a researcher runs where their data live to describe a dataset's files ([Projects](projects.md)). |
| `mcp-pid/` | `data-director-mcp-pid` | The PID resolver: a framework-neutral MCP server that resolves DOIs (DataCite, Crossref), ORCID iDs, ROR identifiers, ISSNs and grant numbers (Crossref, OpenAIRE) to records an agent cites through the tool gateway ([Agents](agents.md#tools-mcp-servers-and-agent-skills)). Imports only `dd-journals`. |
| `units/` | `data-director-units` | Turns a unit as a person writes it into a UCUM code, by rule; the Documentation Editor fills a data dictionary's unit codes with it ([Drafting documents](drafting.md)). Imports no other member. |
| `artefact-checks/` | `data-director-artefact-checks` | Checks a code or data folder for the basics of reuse (README, licence, citation metadata, dependencies, environment, relative paths, text formats), by rule; with its `data` extra, also a data dictionary, well-formed tables (Frictionless), units (UCUM) and open formats identified from the files' content. The code checks use the standard library only; the extra imports `units`, `formats` and `format-id`, and no other member. |
| `artefact-fetch/` | `data-director-artefact-fetch` | Downloads a published artefact (a Zenodo or figshare record, or a GitHub repository) into a new folder: size-capped, checked against published checksums, archives unpacked safely. Depends only on httpx; imports no other member. |
| `availability-statements/` | `data-director-availability-statements` | Finds a paper's data and code availability statements in its JATS full text (from a file or Europe PMC), the identifiers they cite and how access is offered, by rule. Depends on httpx and lxml; imports no other member. |
| `reuse-survey/` | `data-director-reuse-survey` | Runs papers through to a table of reuse criteria (availability statement, identifier, licence, links back, versions, the artefact's files) and measures agreement with hand coding. Depends on `availability-statements`, `artefact-fetch`, `artefact-checks` and `mcp-pid` only. |
| `mcp-artefact-checks/` | `data-director-mcp-artefact-checks` | An MCP server that downloads a published artefact and checks it for the basics of reuse; over stdio with `--local`, it also checks a folder on the same computer. The FAIR Assessor calls it where granted. Depends only on `artefact-fetch` and `artefact-checks`. |
| `subjects/` | `data-director-subjects` | Subject classifications held as data with their sources and licences (OECD Fields of R&D, ANZSRC 2020 Fields of Research); the model orchestrator suggests fields of study from them when it asks for a researcher's discipline ([Orchestration](orchestration.md)). Imports no other member. |
| `formats/` | `data-director-formats` | File formats described from the records of a pinned PRONOM release, held as data with their source and licence; the File Archivist names each file's format from the PRONOM identifiers the inventory gives, and cites the record ([Grounding](grounding.md)). Standard library only; imports no other member. |
| `format-id/` | `data-director-format-id` | A file's format identified from its content against the signatures of a pinned PRONOM release, with fido, falling back to its extension and saying why. `dd-inventory` and the data checks of `dd-artefact-checks` use it. Imports no other member. |
| `journals/` | `data-director-journals` | Journals by ISSN and title, from a pinned OpenAlex snapshot built at install with a SQLite index; the PID resolver serves it to agents, and each journal links to its ISSN Portal record (#1514). Standard library only; imports no other member. |
| `dmp-template/` | `data-director-dmp-template` | The core requirements of a Data Management Plan, after Science Europe's; the Documentation Editor drafts a plan to them and the Data Management Planner has a model review one against them ([Drafting documents](drafting.md)). |
| `registry-cache/` | `data-director-registry-cache` | A local cache in front of a registry that changes slowly: its own time to live, `ETag` revalidation, and an expired copy when the registry cannot be asked. The SDK's FAIRsharing client is built on it ([Grounding](grounding.md)). Standard library only; imports no other member. |
| `mcp-fairsharing/` | `data-director-mcp-fairsharing` | The FAIRsharing server: a framework-neutral MCP server that looks up a FAIRsharing record, and searches the registry with an account, answering records an agent cites through the tool gateway. Imports no other member. The Repository Librarian reads database records through it; the standards and policy advisers do not yet (TODO(#1143)). |
| `mcp-spdx/` | `data-director-mcp-spdx` | The SPDX server: a framework-neutral MCP server that looks up a licence in a pinned release of the SPDX licence list, packaged with its source and licence, answering records the Rights and Licensing Adviser cites through the tool gateway ([Grounding](grounding.md)). Reaches no network; imports no other member. |
| `mcp-subjects/` | `data-director-mcp-subjects` | The subjects server: a framework-neutral MCP server that lists the fields of a subject classification held by `dd-subjects` (ANZSRC Fields of Research, OECD Fields of R&D) and gives one by its code, answering records the Metadata Librarian cites for a category it suggests through the tool gateway ([Grounding](grounding.md)). Reaches no network; imports only `dd-subjects`. |
| `mcp-doaj/` | `data-director-mcp-doaj` | The DOAJ server: a framework-neutral client and MCP server that reads an open access journal's terms (licences, copyright, deposit policy, preservation, charges) from the Directory of Open Access Journals by ISSN or title. The Policy Adviser reads it as a library. Imports no other member. |
| `mcp-opf/` | `data-director-mcp-opf` | The Open Policy Finder server: a framework-neutral client and MCP server that reads funders', publishers' and journals' open access policies from Jisc Open Policy Finder, live and with a free key. The Policy Adviser reads it as a library. Imports no other member. |
| `metadata-records/` | `data-director-metadata-records` | The codecs and the definitions of metadata standards that write, read and check a metadata record in any standard ([Metadata standards](metadata-standards.md)). Speaks no Data Director contract and imports no other member. |

Beside the Python members, `inventory/browser/` is `@data-director/inventory`, a TypeScript
library that reads a `FileInventory`: it parses, summarises, arranges the files as folders,
searches them and puts the facts into words. It has no runtime dependencies, holds no user
interface and no policy, and imports nothing else in the repository. `app/web` links it as source
(`file:../../inventory/browser`) and never the reverse. Its `src/scanner/` is the browser
scanner: a Web Worker, with no network, that runs the browser bundle over a folder the researcher
chooses, which the app offers as **Describe a folder…** where it serves the bundle. Its readme says how it is checked. Its `bundle/` folder
builds the browser bundle of `dd-inventory`: Pyodide, the command's wheel built from `inventory/`
and its dependencies, with licence notices for all of them, for the app to serve from its own origin. It builds from the `inventory/`
member's own source and lock, so it crosses no boundary, and Pyodide is a development dependency
of the library only, which nothing under its `src/` imports: the worker is handed Pyodide's files
with the rest of the bundle. A CI job checks that the bundle writes the command's inventory, natively and in the
worker in Chromium, Firefox and WebKit.

Likewise `sdk/browser/` is `@data-director/agent-view`, a TypeScript and React library for
inspecting what an agent publishes: its A2A agent card, the Data Director extensions on it
(`agent-spec/v0`, `manifest/v0`) and the payloads it returns, laid out from each class's JSON
Schema with their derivations and the evidence they rest on. Its headless entry point has no
runtime dependencies; its components need only React, and a host lends them anything else
(Markdown, a document view, renderers for particular classes) through a provider. It names no
agent class. `app/web` links it as source (`file:../../sdk/browser`); the workbench viewer, which
has no build step, is to move to it too.

The contract, transport, grounding and the app's own process boundary are specified elsewhere:
[Contract](contract.md), [Transport and tracing](transport.md),
[Evidence and grounding](grounding.md), [The app](app.md).

## Invariants

1. The dependency graph between members at run time is:
   - `sdk` depends on `registry-cache` only;
   - `harness` depends on `sdk` and `metadata-records` only;
   - `workbench` depends on `harness` and `sdk`, and on nothing else in the workspace;
   - `app` depends on `harness`, `sdk` and `inventory`, the last to describe a folder on a local
     install ([Projects](projects.md)), and on nothing else in the workspace;
   - `admin` depends on `harness` and `sdk`, and on nothing else in the workspace; no member
     depends on it;
   - `broker` depends on `sdk` only; no member depends on it;
   - each agent depends on `sdk` only, and an agent that drafts or reads a metadata record also on
     `metadata-records`;
   - `inventory` depends on no other member;
   - `registry-cache` depends on no other member;
   - `metadata-records` depends on no other member.

   The graph is what each member declares in `[project].dependencies`; no check compares the
   declarations with this list, so a new first-party dependency is a change to this spec.
   Import Linter contracts in the root `pyproject.toml` (`uv run lint-imports`, CI) fail an
   import, direct or indirect, that runs against the direction above: the layers `sdk`,
   `harness`, then `workbench`, `app`, `admin` and each agent, with no agent importing another,
   `admin` importing neither the app, the workbench nor an agent, nothing importing `admin`,
   `broker` importing no member but `sdk` and nothing importing `broker`, and `inventory` and
   `registry-cache` importing no member. A known exception is an `ignore_imports` entry naming the
   issue that removes it. `scripts/check_boundaries.py` (CI) fails code that imports a member it
   does not declare, and `scripts/check_wheels.py` (CI) installs each built wheel alone and
   imports it. Invariants 2 and 3 test the two edges most likely to be added by mistake.
2. Nothing under `harness/src/` imports the workbench, the app, any agent package or Inspect AI.
   Enforced by `harness/tests/test_harness_boundary.py`.
3. Nothing under `app/src/` imports the workbench or any agent package. The app reaches every
   agent over A2A through the conductor and registers no agent object in its own process.
   Enforced by `app/tests/test_app_boundary.py`; detail in [The app](app.md).
4. No agent runs in the process of the harness or of a way in to it, except in tests, where
   `dd_harness.testing.in_process` serves the agent over A2A on an in-memory transport so the
   real wire is exercised.
5. Each member keeps to its own directory:
   - a module under its `src/` imports only first-party packages it declares in
     `[project].dependencies` or an extra;
   - any other Python file in it (tests, scripts) may also import those in its own
     `[dependency-groups].dev`;
   - no Python file in it reads a path outside its directory.

   Enforced by `scripts/check_boundaries.py` in CI. Each known exception is listed in
   `scripts/boundaries.toml` with the issue that removes it; an exception that no longer occurs
   fails the check, so the list only shrinks. Do not add an exception to let a new tie pass.

   The checks run together in the CI job "Architecture", which "CI passed" requires.
   `scripts/tests/test_architecture_canary.py` plants a violation of each kind (direction,
   undeclared import, read outside the member) in a copy of the repository and fails unless the
   check reports it, so a misconfigured check cannot pass silently.
   TODO(#497): add a canary for a cycle in `app/web` when its checks exist.
6. The harness ships no deployment configuration: no institutional profile, agent list or source
   list, and no default run directory. Every path comes from its `DD_*` variable or from a default
   the caller passes; with neither, start-up stops with `SettingsError`. No harness module
   computes a configuration path from its own location (`harness/src/dd_harness/settings.py`).
   The test kit's own profiles are the one exception, and they serve tests only.
7. Each way in brings its own configuration: the workbench's development set lives in
   `workbench/`, the app's reference set in `app/config/`. A `DD_*` variable overrides any file,
   so a deployment replaces configuration without changing the repository.
8. A name in `sdk/` or `harness/` for something the harness does says "harness", never
   "workbench": the delegation callback variable `DD_HARNESS_URL`, the harness's A2A agent card,
   the SDK's delegate class, the default trace `service.name` (`data-director-harness`) and the
   core schema's identity (`https://w3id.org/data-director/schema/core`). No alias for an older
   "workbench" name is kept. "Workbench" names only the workbench: its CLI, its development
   configuration and its viewer.
9. Test module basenames are unique across the workspace, because test directories are not
   packages and pytest imports each module by its basename (root `pyproject.toml`, pytest
   configuration).

## Boundaries and contracts

**The harness is a library with one way in of its own.** Each way in (the workbench, the app,
the harness's A2A endpoint) builds a conductor and calls it; the conductor alone fills
identifiers, timestamps and lineage ([Orchestration](orchestration.md)). `dd-harness serve`
serves the A2A routes and agent card and nothing else, for a deployment that needs no viewer;
`uvicorn` is an optional extra so that a way in which embeds the conductor does not install it;
a storage backend's driver is an extra for the same reason ([Storage](storage.md)).
`workbench serve` builds the same conductor and adds the harness's AG-UI binding and the viewer. The CLI stays with the
workbench.

**The test kit belongs to the harness.** The scripted doubles, the in-memory agent server and
the test profiles are `dd_harness.testing`, in the deployable package beside the code they
exercise, so a test of an agent or of a way in needs nothing from the workbench.

**The workbench contains neither agent code nor governance code.** It is a test bed for people
who write agents. The app must not depend on it.

**Agents are separate services.** The harness reaches each agent over A2A at a URL from
configuration, so an agent can be served from this repository or from anywhere else; the
mechanics are in [Agents](agents.md) and [Transport and tracing](transport.md).

**The model broker is a service of its own**, beside the harness rather than in it, because it
holds people's own model keys and nothing else may (`broker/`,
[A person's own model account](model-accounts.md)).

**Documents are kept with what they describe.** A package's own design notes are in its
`docs/`; what governs every package (the specs, contract, glossary, requirements register and
review record) is in the repository-level `docs/`.

**The organisation and its repositories.** A resource is *contract-bound* if it imports `dd_sdk`
or speaks the Data Director contract: the SDK, the harness, the workbench, the app and A2A
agents. It is *framework-neutral* otherwise: Agent Skills, MCP servers, evaluation sets,
vocabulary snapshots and libraries usable without the contract.

- Contract-bound resources live in this repository. A new agent is added under `agents/`.
- A framework-neutral resource may have its own repository from the start, but a repository is
  created only when its first real content is ready to commit. The organisation holds no empty
  placeholder repositories.
- Where an agent's work is useful without the contract (a lookup in a public registry, say), that
  work is built as a framework-neutral library or MCP server, and the agent is a thin wrapper
  that adds the contract: classes, grounding and evidence.
- Prefer open, standard interfaces to private ones (A2A, MCP, Agent Skills, JSON Schema, LinkML,
  SHACL), and keep each unit single-purpose with its own tests, README, licence and version, so
  that publishing it separately is a copy. The SDK holds only what speaks the contract. An agent
  may use MCP servers and Agent Skills if what it retrieves through them is still hashed and
  cited; the orchestrator may not ([Orchestration](orchestration.md)).
- A repository that evaluates an approach without committing to it (such as `classmark`) says it
  is an experiment in its README and in the organisation profile. Its work enters the ecosystem
  as a capability under the previous rule.
- Repositories are named by kind: `agent-<name>` for an A2A agent, `mcp-<name>` for an MCP
  server, and one `skills` repository for Agent Skills, which is also a plugin marketplace.
  Libraries and experiments take a plain descriptive name.

**When a package leaves this repository.** All of these must hold:

- it has maintainers beyond the core team, or needs a release cadence of its own;
- it requires only packages published to a package index, with bounded versions. Not possible
  yet: the SDK and harness are on TestPyPI only ([Publishing](#publishing)) and versions between
  members are not bounded (TODO(#276));
- it does something real, with evaluations behind it ([Evaluation and conformance](evaluation.md));
- it passes the boundary check with no exception.

It then moves with its history to a repository of its own and is registered by URL like any
other remote agent. The SDK and the harness move last, if at all, and not before the contract
reaches 1.0.

## Publishing

Each kind of asset has one channel, the open one its users already search, and every asset meets
the same bar before its first publication. [RELEASING.md](../../RELEASING.md) has the jobs and
the set-up each channel needs.

### Channels

| Asset | Channel and name | At alpha | Owner |
|---|---|---|---|
| Contract-free libraries (`units`, `subjects`, `formats`, `format-id`, `format-sustainability`, `duo`, `journals`, `dmp-template`, `metadata-records`, `registry-cache`, `artefact-checks`, `artefact-fetch`, `availability-statements`, `reuse-survey`) | PyPI, `data-director-<name>`, rehearsed on TestPyPI | Public | #1627 |
| MCP servers (`mcp-pid`, `mcp-spdx`, `mcp-subjects`, `mcp-doaj`, `mcp-opf`, `mcp-fairsharing`, `mcp-artefact-checks`, `mcp-fdd`) | PyPI, `data-director-mcp-<name>`, rehearsed on TestPyPI and run with `uvx`; an image on GHCR, `ghcr.io/data-director-agent/mcp-<name>`; listed in the MCP Registry as `io.github.data-director-agent/mcp-<name>` | Public, from each server's next release | #1626 |
| The inventory command | PyPI, `data-director-inventory` | Public (published) | #552 |
| `sdk`, `harness` | TestPyPI; PyPI when the 1.0 criteria say so | TestPyPI only (published) | #110, #260 |
| Agents, app, workbench, admin, model broker, deposit broker | Wheels on the index the SDK is on, `data-director-<name>` and `data-director-agent-<name>`; and the container image below | TestPyPI | #110 |
| Container image (app and every in-tree agent) | GHCR, `ghcr.io/data-director-agent/data-director`, `edge` and release tags | Public (published) | #223 |
| Agent Skills | The organisation's `skills` repository, which is also a plugin marketplace; agents vendor a pinned release ([Agents](agents.md#tools-mcp-servers-and-agent-skills)) | Public once one has real content | #1628, #280 |
| Browser libraries (`@data-director/agent-view`, `@data-director/inventory`) | npm, `@data-director` scope | Public | #1629 |
| Contract schemas and `dd.*` trace conventions | Their `https://w3id.org/data-director/` URIs, served with the documentation site | Not yet resolvable | #1219, #3 |
| A deployment's agent card | Its own `/.well-known/agent-card.json`; no registry listing | Not served | #1221 |

A member names the indexes it is published to in its own `pyproject.toml`
(`[tool.data-director] publish`), so the choice moves with it, and the release workflow reads it
there rather than naming packages. A library's data that is built where it is installed
(`journals`, `format-sustainability`) is not in its wheel.

A service's wheel follows the SDK's channel because it requires the SDK: on an index without the
SDK it would not install. The app's wheel is published only once it carries the built `app/web`
shell (#110).

An MCP server also says `mcp-registry = true` beside `publish`:

- **It runs over stdio.** Each server has a `stdio` command beside `serve` (HTTP), and a console
  script named after its distribution, so that an MCP client starts it with
  `uvx data-director-mcp-<name> stdio` or `docker run -i ghcr.io/data-director-agent/mcp-<name>`.
  The PID resolver takes the registry to serve (`stdio datacite`), one per connection, since
  DataCite and Crossref both offer `get_doi`.
- **Its registry entry is committed** as `server.json` beside the package, with one PyPI package;
  release-please keeps its versions with the package's. The release workflow adds the image, whose
  tag is in its identifier, when it lists the release. The README says `mcp-name:` and the image
  carries the `io.modelcontextprotocol.server.name` label, which is how the registry checks that
  this organisation publishes both. The `io.github.data-director-agent` namespace is proved by the
  release workflow's OIDC token, so no token is stored.
- **Its image** (`docker/mcp.Dockerfile`) holds the server and what it requires from `uv.lock`,
  runs as a user other than root, and is published only for a release, on both platforms, with an
  SBOM and a build provenance attestation, like the app's image.
- **Data goes where its terms allow.** Data licensed for redistribution and small enough ships in
  the wheel and the image (the SPDX licence list, CC0). Data whose terms do not allow it (the
  Library of Congress's format descriptions) or that is large (the OpenAlex journal index) is built
  on each installation and is in neither; until it is built, a server started over stdio lists its
  tools and each call says how to build it.

The `skills` repository is itself one installable package, so that a person using an agent harness
adds the Skills and the MCP servers in one step:

- **One package in an open format.** Its root is a plugin in the vendor-neutral
  [Agent Plugins](https://agent-plugins.org/specification) format: `plugin.json`, `mcp.json` and
  `skills/<name>/SKILL.md`. Two files under `.claude-plugin/` make the same root a Claude Code
  plugin and marketplace, and point at the same `mcp.json`, so there is one list of servers.
- **Harnesses.** Claude Code, Codex and Antigravity install the package. OpenCode does not read the
  format, so the repository carries a configuration for it, generated from `mcp.json` and checked
  in CI. A harness is called supported once a real install on it has been recorded in the
  repository's README. TODO(#1758): Antigravity is not tested yet.
- **Format version.** The manifests name version 1.0.0 of the format while a supported harness
  refuses a later one, as Codex 0.180.0 does 1.1.0.
- **Servers.** Each is run with `uvx` at an exact published version, or from this repository at one
  full commit until it is on PyPI (TODO(#1758)). Only servers that start with
  no key, account or local data build are in the package, because the format has no portable way to
  ask for a secret and what `mcp.json` holds is public. The others are documented as additions.
- **Skills** use only the front matter the Agent Skills format defines, and hold text only, so that
  an agent can vendor the same release ([Agents](agents.md#tools-mcp-servers-and-agent-skills)).
- **What it leaves out.** The package gives lookups and guidance, not the agents' governed answers,
  which need the conductor (TODO(#1215)).

### From the kind of capability to a channel

How a capability is placed (a lookup, a procedure, a computation or a decision) is decided by
where it goes (TODO(#1621)). Each place has one channel:

| The capability is | It is built as | Published to |
|---|---|---|
| A lookup in an external or pinned source | An MCP server, reached through the tool gateway | PyPI, GHCR and the MCP Registry |
| A procedure a model follows | An Agent Skill | The `skills` repository and its marketplace |
| A computation another project could reuse | A library, wrapped by an MCP server if an agent needs it as a tool | PyPI |
| The agent's own decision | Agent code, with the decision in its evidence | The agent's wheel and the container image |

### The bar for publishing

Before an asset is first published, all of these hold, and a check in CI keeps them holding
(`scripts/publishing.py check` for items 1 to 3 on a package index):

1. It has a README that says what it does, what it needs (data, network, keys), what it depends
   on and what is open about it; a licence file and licence metadata; and data it bundles is
   licensed for redistribution, with its source recorded.
2. It has its own release-please component, so its version and changelog are its own.
   TODO(#110): several agents have none yet.
3. Its package metadata passes the channel's strict check (`twine check --strict` on PyPI), and
   every first-party requirement is bounded below and capped at the next breaking version of
   what it requires ([RELEASING.md](../../RELEASING.md#versions-packages-require-of-each-other)).
   TODO(#276): the requirements of members not yet published are not all bounded.
4. It is published from `.github/workflows/release.yaml` by trusted publishing (OIDC) from a
   protected environment limited to `main`; no publishing token is stored. A PyPI environment
   has a required reviewer, because a release there cannot be replaced.
5. What is published carries a build provenance attestation (on PyPI and TestPyPI, a PEP 740
   attestation signed by the publishing workflow); an image also carries an SBOM.
6. A CI job installs it from the published form in a clean environment and uses it (imports a
   library, starts a server, runs a command, renders a component).

For an MCP server, `scripts/publishing.py check` also checks its `server.json`, its README's
`mcp-name:` line and its console script (`scripts/mcp_registry.py`). CI starts every server over
stdio, and builds and starts its image, and lists its tools (`scripts/smoke_mcp_stdio.py`,
`mcp-images.yml`); the release does the same with the published package and image before it
lists them in the registry.

Every distribution name, published or not, is reserved on its index, so that nobody else can
publish under it and be installed in its place (TODO(#81)).

## Rationale

The harness was once packaged inside the workbench. The app, which must not depend on a
development tool, could then not reach the harness, so its runs were neither checked nor
recorded nor attributed. With the harness on its own, every way in, the product included, is
governed identically, and a deployment installs the SDK and harness without the viewer, Inspect
AI or development configuration.

Configuration belongs to the deployment, as the institutional profile does
([Policy and identity](policy-and-identity.md)). A default derived from the harness's own
location silently ties a deployment to the repository's development files.

Keeping each member to its own directory makes the separation real. The workspace installs
every member together, so an undeclared import or a read of a sibling's files passes every test
and fails only when the member is installed alone. The boundary check and the wheel check catch
those ties before they accumulate.

Contract-bound packages stay together because the contract still changes often: a contract
change in one repository is one pull request, across several it is one per repository, made in
step. Framework-neutral resources carry no such cost and can be used by any agent framework, so
contributors who do not need the contract should not have to learn it.

"Workbench" in a harness name misleads the people who operate or integrate a deployment, which
uses the harness without the workbench.

Contract-free assets are public at alpha because reuse is their purpose and they do not change
with the contract; the SDK and harness wait, because an outside agent built on an alpha contract
would break with it. Publishing through PyPI, npm, the MCP Registry and a plugin marketplace puts
each asset where its users already look, with the trust those channels already offer (trusted
publishing, attestations), so the project runs no index of its own.

## Rejected alternatives

- **Leaving the harness inside the workbench.** The app could not use it without depending on a
  development tool.
- **The app running an agent in its own process.** It is a second way of reaching an agent with
  behaviour that diverges from A2A (a protobuf `Struct` turns integers into floats, so payloads
  differed and tests did not see it). It also needed special rules for model keys and a second
  agent list. One path, A2A, for every agent.
- **Splitting contract-bound packages into their own repositories now.** Every contract change
  would need coordinated pull requests, and nothing is installable from a package index.
- **Placeholder repositories for planned resources.** They signal work that does not exist.
- **Aliases for the old "workbench" names.** Every user of those names was in this repository and
  every package is alpha, so a clean rename cost less than carrying both.
- **Giving the harness its own CLI.** The harness is a library with an A2A endpoint; a CLI for
  developers is the workbench's job.
- **A Data Director registry or catalogue of its own.** It would duplicate the open channels and
  ask every user to trust one more.
- **One repository per Agent Skill.** One `skills` repository is one marketplace to add, one set
  of checks and one release process.
- **A separate plugin for each harness.** Each would carry its own copy of the server list and the
  Skills, and the copies would drift. An npm plugin for OpenCode is the same cost for one harness;
  it can be added if people ask for it.
- **Publishing a service's wheel to PyPI before the SDK.** It would not install.
- **A stored publishing token.** It can leak and be replayed; trusted publishing proves the
  workflow instead.

## Non-functional requirements

- **Security.** Calls between the harness and its agents, and to the harness's own server, are
  not authenticated yet (TODO(#17, #43)). Until they are, agent ports and the harness server must
  not be exposed beyond the host or a trusted private network.
- **Portability.** Each member builds a wheel that installs and imports alone (invariant 1).

## Open questions

- TODO(#275): remove the remaining boundary exceptions. The standards advisor's evaluations and
  test kit import the workbench and the harness from its `src/`; most agents' tests read samples
  from `workbench/samples`; the app reads its revision from the repository root; several
  repository-level tests sit in `workbench/tests`.
- TODO(#225): whether configuration may come from one file rather than four variables, how the
  source list pins a source copy stored outside the repository, and how a steward edits and
  reviews the profile in a deployment.
- TODO(#170): whether the read-side views of runs and conversations belong to the harness server.
- TODO(#255): some shared documentation (`docs/contract.md`, the requirements register) and
  `agents/README.md` still say "the workbench" where they mean the harness.
- TODO(#3): whether `https://w3id.org/data-director/schema/core` is registered with w3id.
- TODO(#260): the criteria for the contract, and so the SDK and harness, reaching 1.0.
- TODO(#1629): the `@data-director` npm scope is not yet held by the organisation.
- TODO(#280): the first framework-neutral repositories, and whether agents are also reached over
  MCP. How a persona consumes an MCP server or an Agent Skill is decided in
  [Agents](agents.md#tools-mcp-servers-and-agent-skills).
