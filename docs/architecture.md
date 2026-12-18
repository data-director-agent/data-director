# Architecture

This page explains how the Data Director is put together. It starts with the whole system in one
picture and adds detail one level at a time, so a reader can stop at the level they need:

1. [The idea in one picture](#1-the-idea-in-one-picture): what the system is for.
2. [The parts](#2-the-parts): the packages in this repository and how they depend on each other.
3. [One run, step by step](#3-one-run-step-by-step): what the harness does every time an agent
   runs.
4. [Conversations and delegation](#4-conversations-and-delegation): how the orchestrator uses
   other agents.
5. [The loop, from files to package](#5-the-loop-from-files-to-package): the whole of the
   minimum loop, followed through the app.
6. [Configuration and deployment](#6-configuration-and-deployment): where it runs and who
   decides what it may do.

The reasons behind each choice are in the [specifications](specs/README.md). Terms are defined in the
[glossary](glossary.md). For one run followed with real output, see the workbench's
[walkthrough](../workbench/docs/walkthrough.md).

## 1. The idea in one picture

The [Blueprint](https://doi.org/10.15497/RDA00157) describes a Data Director as one assistant a
researcher talks to, backed by specialist sub-agents: one recommends metadata standards, another
reviews a metadata record, and so on. In this implementation every agent runs under a
**harness** that checks what the agent did and records it.

```mermaid
flowchart LR
    person(["Researcher or data steward"])
    app["Data Director app<br/>(browser)"]
    harness["Harness<br/>checks and records every run"]
    agents["Agents<br/>(separate services)"]
    sources[("Sources<br/>e.g. FAIRsharing")]
    runs[("Run store<br/>envelopes, traces,<br/>provenance")]
    projects[("Project store<br/>file inventories,<br/>documents")]

    person --> app
    app --> harness
    harness --> agents
    agents --> sources
    harness --> runs
    harness --> projects
```

Three ideas carry through the rest of this page.

- **Nothing reaches an agent except through the harness.** The app, the developer workbench and
  other systems all hand requests to the same function, the conductor. An agent is held to the
  same rules whichever way it is called.
- **An agent is a separate service with a declared contract.** Each agent says what input it
  reads, what result it returns and what that result may rest on (its *grounding mode*). The
  harness checks the agent against that declaration; it needs no code specific to any agent.
- **Every run ends in one record, the envelope.** It says what happened (`succeeded`,
  `abstained`, `referred`, `failed` or `suspended`), carries the result and the evidence it rests
  on, and names the person the run acted for. A refusal is an envelope too, not an exception.

## 2. The parts

The repository is a [uv](https://docs.astral.sh/uv/) workspace of separate Python packages, plus
the app's browser shell in TypeScript.

```mermaid
flowchart TB
    subgraph ways_in["Ways in"]
        web["app/web<br/>React shell"]
        app["app/ — dd_app<br/>the Data Director app"]
        workbench["workbench/<br/>CLI, viewer, evaluation<br/>(development only)"]
        a2a_callers["Other systems<br/>over A2A"]
    end

    harness["harness/ — dd_harness<br/>conductor, policy gate, checks,<br/>run store, provenance"]

    subgraph agent_services["agents/ — one service each"]
        director["orchestrator.stub<br/>orchestrator"]
        standards["advisor.standards"]
        quality["advisor.quality"]
        hello["example.hello<br/>template"]
    end

    sdk["sdk/ — dd_sdk<br/>contract, evidence, tracing,<br/>agent server"]

    web -- "HTTP /api" --> app
    app --> harness
    workbench --> harness
    a2a_callers -- "A2A" --> harness
    harness -- "A2A" --> agent_services
    harness -. "imports" .-> sdk
    agent_services -. "imports" .-> sdk
```

Solid arrows are calls at run time; dotted arrows are imports.

| Part | What it is | Read more |
|---|---|---|
| `sdk/` | What agents and the harness share: the contract (in LinkML, with generated JSON Schema), evidence hashing, tracing helpers, and the server that puts an agent behind A2A. | [`sdk/README.md`](../sdk/README.md), [contract](contract.md) |
| `harness/` | The governance every run goes through. Its centre is the conductor. It also serves its own A2A endpoint (`dd-harness serve`). | [`harness/README.md`](../harness/README.md), [conductor](../harness/docs/conductor.md) |
| `agents/` | One package and one A2A service per agent. `example-hello/` is the template for a new one. | [`agents/README.md`](../agents/README.md) |
| `app/` | The Data Director that people use (alpha). A Starlette server (`dd_app`) over the conductor, and a React shell (`app/web`) drawn from each agent's manifest. | [`app/README.md`](../app/README.md), [The app](specs/app.md) |
| `workbench/` | The test bed for people who write agents: a CLI, the Inspect and Chat pages, and evaluation. Not part of a deployment. | [`workbench/README.md`](../workbench/README.md) |
| `inventory/` | `dd-inventory`, the command a researcher runs where their data live. It writes the inventory of a dataset's files (paths, sizes, digests, PRONOM formats, table fields) and needs no other part of Data Director. | [`inventory/README.md`](../inventory/README.md), [Projects](specs/projects.md) |
| `mcp-pid/` | The PID resolver: an MCP server, one per registry, that resolves DOIs through DataCite and Crossref, ORCID iDs through ORCID and ROR identifiers through a pinned ROR dump. The tool gateway pins its tools and records what agents read from it. It needs no other part of Data Director. | [`mcp-pid/README.md`](../mcp-pid/README.md), [Agents](specs/agents.md#tools-mcp-servers-and-agent-skills) |
| `mcp-subjects/` | The subjects server: an MCP server that lists the fields of a subject classification, such as the ANZSRC Fields of Research, and gives one by its code, from the schemes `dd-subjects` holds. The Metadata Librarian chooses a repository's categories from it, through the tool gateway, and cites each field's record. It needs no other part of Data Director but `dd-subjects`. | [`mcp-subjects/README.md`](../mcp-subjects/README.md), [Agents](specs/agents.md#tools-mcp-servers-and-agent-skills) |
| `mcp-fdd/` | The format descriptions server: an MCP server for the descriptions `dd-format-sustainability` builds, looked up by identifier, PRONOM identifier, media type or extension. No deployment lists it yet. It needs no other part of Data Director but that library. | [`mcp-fdd/README.md`](../mcp-fdd/README.md) |
| `mcp-spdx/` | The SPDX server: an MCP server that looks up a licence by its identifier in a pinned release of the SPDX licence list, packaged with it. The Rights and Licensing Adviser retrieves its candidate licences from it through the tool gateway. It needs no other part of Data Director. | [`mcp-spdx/README.md`](../mcp-spdx/README.md), [Agents](specs/agents.md#tools-mcp-servers-and-agent-skills) |
| `mcp-doaj/` | The DOAJ server: a client and MCP server that reads an open access journal's terms (licences, copyright, deposit policy, preservation, charges) from the Directory of Open Access Journals. The Policy Adviser reads it as a library, live. It needs no other part of Data Director. | [`mcp-doaj/README.md`](../mcp-doaj/README.md) |
| `mcp-opf/` | The Open Policy Finder server: a client and MCP server that reads funders', publishers' and journals' open access policies from Jisc Open Policy Finder, live and with a free key. The Policy Adviser reads it as a library. It needs no other part of Data Director. | [`mcp-opf/README.md`](../mcp-opf/README.md) |
| `formats/` | `dd-formats`, a library that describes a file format (name, version, media types, extensions) from its PRONOM identifier, from a pinned PRONOM release. The File Archivist cites its records. It needs no other part of Data Director. | [`formats/README.md`](../formats/README.md), [Dependencies](specs/dependencies.md) |
| `format-id/` | `dd-format-id`, a library that identifies a file's format from its content against a pinned PRONOM release, with fido. The inventory and the artefact checks use it. It needs no other part of Data Director. | [`format-id/README.md`](../format-id/README.md) |
| `format-sustainability/` | `dd-format-sustainability`, a library that builds the Library of Congress's format descriptions where it is installed and looks one up by its identifier, PRONOM identifier, media type or extension: LoC's text for each sustainability factor of a format. Nothing of LoC's is committed. The File Archivist cites the descriptions that list a file's PRONOM identifier. It needs no other part of Data Director. | [`format-sustainability/README.md`](../format-sustainability/README.md), [Dependencies](specs/dependencies.md) |
| `units/` | `dd-units`, a library that turns a unit as a person writes it ("micrometres", "°C") into a UCUM code, by rule. The Documentation Editor fills a data dictionary's unit codes with it. It needs no other part of Data Director. | [`units/README.md`](../units/README.md), [Drafting documents](specs/drafting.md) |
| `artefact-checks/` | `dd-artefact-checks`, a library and command that check a published code or data folder for the basics of reuse: a README, a licence, citation metadata, dependencies, a described environment, relative file paths and files readable as text. Each check is a rule; it imports no other member. |
| `artefact-fetch/` | `dd-artefact-fetch`, a library and command that download a published artefact's files (Zenodo, figshare, GitHub) into a new folder, size-capped and checksum-checked, with archives unpacked safely. It imports no other member. |
| `availability-statements/` | `dd-availability-statements`, a library and command that find a paper's data and code availability statements in its JATS full text, extract the identifiers they cite and classify how access is offered, by rule. It imports no other member. |
| `reuse-survey/` | `dd-reuse-survey`, a command that runs papers through to a table of reuse criteria and measures its agreement with hand coding. It joins `dd-availability-statements`, `dd-artefact-fetch`, `dd-artefact-checks` and the PID resolver's DOI clients, and imports nothing else. |
| `mcp-artefact-checks/` | The artefact checks server: an MCP server that runs `dd-artefact-fetch` and `dd-artefact-checks` on a published artefact, and, over stdio only, on a local folder. It imports nothing else. |

### The dependency rules

The boundaries between packages are deliberate, and tests enforce the most important one.

- `sdk` depends on nothing in the repository.
- `harness` depends only on `sdk`. It never imports the app, the workbench or an agent
  (`harness/tests/test_harness_boundary.py`).
- An agent depends only on `sdk`. The harness reaches it over A2A, not by import
  ([Agents](specs/agents.md)).
- `app` and `workbench` each depend on `harness`, and never on each other. Neither imports an
  agent; each reaches every agent over A2A ([The app](specs/app.md)).

This is why adding an agent needs no change to the harness, the app or the workbench: each of
them learns about the agent from its *agent card*, the document every A2A service publishes,
which carries the agent's `AgentSpec` ([registry](../harness/docs/registry.md)).

### What it is built on

Data Director uses no agent framework (LangChain, LangGraph, CrewAI or similar). The harness has
to see and govern every step an agent takes, through one contract it owns, and a framework would
own the loop and hide steps behind its own abstractions
([rejected alternatives](specs/dependencies.md#rejected-alternatives)). So the governance is
written here, and the plumbing underneath is adopted.

- **Written in this repository:** the conductor, the policy gate, the input check, the grounding
  linter, evidence hashing, the outcome vocabulary and reason codes, each agent's decisions and
  the conformance traceability rule.
- **Adopted open standards:** A2A (`a2a-sdk`) between the harness and agents, MCP (`mcp`) for
  tools and data through the harness's tool gateway, AG-UI (`ag-ui-protocol`) from the harness to
  the browser, OpenTelemetry for traces, RO-Crate (`rocrate`) for provenance and deposit
  packages, and LinkML, JSON Schema and SHACL (`pyshacl`) for formats and validation.
- **Adopted libraries:** `pydantic`, `starlette`, `uvicorn`, `httpx`, `psycopg` and, in the app,
  React. Inspect AI is used for evaluation only.
- **Models:** an agent that calls a model does so through one seam, `dd_sdk.model`, with an
  `anthropic` adapter and an `openai` adapter for any OpenAI-compatible endpoint. There is no
  framework-level agent loop.

Every runtime dependency sits behind one thin internal interface and has a named fallback, and
our fixed formats never depend on a library's representation, so losing a library is a local
problem. The register of each dependency, its interface and its fallback is
[Dependencies](specs/dependencies.md). `scripts/check_dependencies.py` checks in CI that each
member declares what it imports.

### The shared formats

Some things are fixed so that everything else can change. The contract's request and envelope,
the `dd.*` trace attributes, the evidence canonicalisations, the identifiers and the outcome
vocabulary are settled formats; changing any of them changes a spec. The components that produce
and read them (agents, retrieval back ends, model explainers, front ends) sit behind interfaces
and can be replaced.

Each agent owns its own input and payload classes, declared in a LinkML file that imports the
shared core ([Contract](specs/contract.md)). Its card carries
each class's JSON Schema, pinned by a digest, so the harness can check inputs and results
without a copy of the agent's code.

## 3. One run, step by step

A *run* is one agent invoked on one input. Every run, from any way in, goes through
`Conductor.invoke` in `harness/src/dd_harness/conductor.py`.

```mermaid
sequenceDiagram
    autonumber
    actor P as Person
    participant W as Way in<br/>(app, workbench, A2A)
    participant C as Conductor
    participant A as Agent service
    participant S as Run store

    P->>W: input for an agent
    W->>C: request + who it acts for
    Note over C: fills in identifiers,<br/>timestamps, input hash
    C->>C: policy gate: may this agent run here?
    C->>C: input check: does it read this class?
    C->>A: A2A message (request, trace parent)
    A-->>C: outcome, payload, evidence, spans
    C->>C: grounding linter: does the result rest<br/>only on what its mode allows?
    C->>C: source check: do cited records match<br/>the pinned copies?
    C->>C: validate the envelope (JSON Schema)
    C->>S: envelope, trace, Process Run Crate
    C-->>W: envelope
    W-->>P: outcome, result and evidence
```

What each step is for:

- **Who the run acts for** comes from the way in, never from the request. Until there is sign-in,
  it is the one person the operator configured ([Policy and identity](specs/policy-and-identity.md)).
- **Policy gate.** The deployment's institutional profile says which agents are enabled, which
  action class each is assigned and which classes need a person's approval. A request cannot
  choose the profile ([Policy and identity](specs/policy-and-identity.md),
  [Policy and identity](specs/policy-and-identity.md)).
- **The agent** runs in its own process. It returns only an outcome, an optional payload and the
  evidence it used. The conductor, not the agent, sets identifiers, timestamps, telemetry and the
  grounding mode on the envelope.
- **Grounding linter.** Compares what the result cites with what the agent's trace shows it did,
  under the rules for its grounding mode: `retrieval`, `input_only`, `none` or `delegation`
  ([grounding](../harness/docs/grounding.md), [Evidence and grounding](specs/grounding.md)). It is a
  consistency check, not proof.
- **Source check.** Re-hashes each cited record against a pinned copy of its source, which does
  verify the citation ([Evidence and grounding](specs/grounding.md)).
- **Run store.** Keeps the envelope, the request, the trace, both checks' verdicts and a
  [Process Run Crate](specs/contract.md) behind the `RunStorage` protocol ([Storage](specs/storage.md));
  the file backend writes `invocations.jsonl` and a folder per run.

A run that belongs to a project is also given the project facts its input class asks for. The
conductor puts them into the input, so the agent never reads the project store itself. The
**project store** holds, for each project, an append-only log of what changed (an inventory
added, a document uploaded, a repository chosen) and any uploaded documentation, kept by digest.
It holds an inventory of the research data files, made where the data live, never the files
themselves. Which project content may go to an agent that calls a hosted model is the profile's
decision, its `hosted_models` ([Projects](specs/projects.md)). The inventory is made by
[`dd-inventory`](../inventory/README.md) and kept in the project store
([projects](../harness/docs/projects.md)); giving a drafter the version it regenerates is not
built yet (#394).

A **project document** (a metadata record, a README, a data dictionary) is a `Document` payload.
When a run in a project returns one, the conductor adds it to the log as a new version. A
person's edit is a version too. Each version is proposed, approved or rejected on its own, and
none is removed ([Projects](specs/projects.md)). A person approves or rejects the latest version, with a reason to reject or
edit, and the harness records the decision in the log under the principal who made it. The app
only shows it, at `/projects/{project_id}`, and nothing resumes a run
([Projects](specs/projects.md)).

A project is shared by its **members**, recorded in the same log. An owner adds and removes
members by their ORCID iD, and decides on document versions. Any member may read the whole
project, run agents in it and add a turn to any of its conversations, each turn acting for
whoever sent it. The harness checks membership before every run and read, and refuses a turn or
an edit made from a state of the project that is no longer the latest. Agents see each person
only as a pseudonymous label such as "Member 1" ([Projects](specs/projects.md); not
built yet, #388).

The loop ends with a **deposit package** for the repository the researcher chose, which may be
any repository in re3data. Its **requirements** come from YAML files of the deployment's: the set
for the metadata standard the repository declares (DataCite for most), and, for the few
repositories the deployment knows well, an override with the fields its form requires and the
formats, sizes and licences it accepts. The harness, not an agent, checks the project against
them and writes a SHACL Validation Report. Only from a report with no violation does it build the package: an RO-Crate
of the dataset that holds the approved documents, the inventory, the report and the audit trail,
and no data files. The researcher adds the files when depositing
([Deposit](specs/deposit.md)). Choosing the repository, validation and the package are built in
the harness and its command line, and in the app, which calls the harness in process and lets
the researcher download the package.

If a step refuses, the agent's result is withheld but the run is still recorded, and the person
gets an envelope that says why. Only a caller's own mistake (a malformed request, a reused
identifier, an unknown agent) raises an error instead. The step-by-step table, with each problem
type, is in [`conductor.md`](../harness/docs/conductor.md#the-steps).

## 4. Conversations and delegation

The app opens on a conversation with an orchestrator: the agent whose grounding mode is
`delegation`. Today that is `orchestrator.stub`, a rule-based stand-in that routes each message by the
patterns in its `routing.yaml`. A first message that matches no pattern is asked which of the
Blueprint's three entry points applies (before data collection, data being prepared for sharing,
ready to deposit), and the reply lists the steps from there, each with the agents that serve it or
"no agent yet" and its requirement ([Orchestration](specs/orchestration.md)). An orchestrator answers by asking other agents, but it never calls them directly. It
asks the harness, so that every child run passes through every step above. A model-backed
orchestrator has no other tools, no MCP server, web search or Skills, so whatever it says about a
case comes from a child's result ([Orchestration](specs/orchestration.md)).

```mermaid
sequenceDiagram
    autonumber
    participant App as App server
    participant C as Conductor
    participant D as Orchestrator<br/>(orchestrator.stub)
    participant X as Specialist agent

    App->>C: Message for the orchestrator
    C->>C: policy gate, input check
    C->>D: request + grant token + harness A2A address
    D->>C: ctx.delegate(agent, input) with grant (A2A callback)
    C->>C: check grant, then a full run of its own
    C->>X: A2A message
    X-->>C: result
    C-->>D: child envelope reference and evidence
    D-->>C: Reply citing the child run
    C->>C: grounding linter, source check
    Note over C: revoke the grant,<br/>record children as delegations
    C-->>App: envelope with delegations
```

- The **grant** is a random token, valid only while the orchestrator's run is in progress. The
  callback arrives on the harness's own A2A endpoint (`/a2a`), which in the app accepts nothing
  else.
- Each child run is stored as a run of its own, in a trace linked to its parent, acting for the
  same person and gated by the same profile.
- A child is never given a grant, so delegation is one level deep.
- The app builds each message's history from the stored turns; a caller cannot supply one
  ([The app](specs/app.md)). Conversations are read back from the run store.
- Each conversation belongs to one project, and a project can have many conversations, so what
  is known about a project survives a new conversation
  ([Projects](specs/projects.md)).

The rules are in [Orchestration](specs/orchestration.md) and
[`conductor.md`](../harness/docs/conductor.md#delegation).

## 5. The loop, from files to package

The minimum loop takes a researcher from their files to a package they can deposit. It is the
worked example of everything above: each step is a route of the app, which either runs an agent
through the conductor or calls the harness in process, and each leaves an event in the project's
log. [`app/tests/test_minimum_loop.py`](../app/tests/test_minimum_loop.py) runs the whole loop
in CI on the in-tree agents' deterministic paths, and checks the package's audit trail.

```mermaid
sequenceDiagram
    autonumber
    actor R as Researcher
    participant App as App server
    participant C as Conductor
    participant D as Orchestrator
    participant X as Drafter
    participant L as Project log

    R->>R: dd-inventory on their folder
    R->>App: turn with the inventory
    App->>L: inventory_added
    R->>App: choose ORDA
    App->>L: repository_chosen
    R->>App: turn choosing a drafting step
    App->>C: Message for the orchestrator
    C->>D: run
    D->>C: delegate a DraftRequest
    C->>X: run, with the project's inventory and requirements
    X-->>C: Document
    C->>L: document_version_added (proposed)
    R->>App: approve, or edit and approve
    App->>L: document_version_added (the edit), document_version_decided
    R->>App: validate, decide each marked file and confirm, then package
    App->>L: project_validated, deposit_item_decided, deposit_checks_confirmed, package_built
    App-->>R: the package, by its digest
```

| Step | The researcher | Route | Done by | In the log |
|---|---|---|---|---|
| Inventory | Scans their folder with `dd-inventory` and attaches the result to a turn. No data file leaves their computer. | `POST /api/conversations/{id}/turns` | The harness's project store | `inventory_added` |
| Choose a repository | Chooses by re3data identifier; the requirements are the deployment's DataCite set merged with ORDA's override. | `PUT /api/projects/{id}/repository` | The harness | `repository_chosen` |
| Draft | Chooses a drafting step the orchestrator offers. The orchestrator delegates a `DraftRequest`, and the conductor fills it with the project's inventory, requirements and latest approved record. | `POST /api/conversations/{id}/turns` | `advisor.metadata` (metadata record), `advisor.documentation` (README, data dictionary) | `document_version_added`, naming the run that drafted it |
| Check and approve | Approves each version, or edits it and approves the edit, with a reason. | `POST /api/projects/{id}/documents/{document_id}/decisions` | The harness | `document_version_added` for an edit, `document_version_decided` |
| Validate | Checks the project against the repository's requirements. | `POST /api/projects/{id}/validation` | The harness (SHACL) | `project_validated` |
| Decide before packaging | Decides each file the check marks (field notes, coordinates, someone else's material, an agreement, a possible identifier) and confirms ethics approval and consent, data protection advice and third-party rights. | `PUT /api/projects/{id}/review/items/{item_id}`, `PUT /api/projects/{id}/review/confirmation` | The harness | `deposit_item_decided`, `deposit_checks_confirmed` |
| Package | Builds the package and downloads it. | `POST /api/projects/{id}/package` | The harness | `package_built` |

The package's audit trail is the project log itself (`project-log.jsonl`), and, in its root
`ro-crate-metadata.json`, a `CreateAction` for each run behind an approved version, with that
run's crate under `runs/`, and an `AssessAction` for each decision, on a document or before
packaging, made by the researcher
([Deposit](specs/deposit.md)). Nothing in the loop deposits: the researcher uploads the package
and their files to the repository themselves.

A researcher can hand a matter to a data steward at any step, and a referred or stopped step offers
to. The handover is an **escalation**, a record in the same project log (`escalation_opened` and
the events that follow it), routed to a steward team the profile names. A steward whose
visibility allows it opens the project through a path of its own beside membership, every look is
recorded as `steward_viewed`, and what a steward does there (write to the researcher, propose an
edit, run an agent, clear a gate, pause the project) is a log event naming the steward. The
researcher still approves the content and the deposit. This is specified in
[Data stewards](specs/stewardship.md). Built: deployment roles (the profile names the steward
teams and the administrators, `dd_harness.stewardship`) and the escalation record, routed to the
project's support team and found by a team's queue in one read (`dd_harness.projects.escalations`,
`dd_harness.escalation_api`). Not built yet: a steward's path into the project and every action
there, TODO(#374).

## 6. Configuration and deployment

### The deployment decides

The harness ships no profile, agent list or source list. Each comes from the deployment, through
`DD_*` environment variables or defaults the way in passes to `Settings.from_env`:

| Setting | What it names |
|---|---|
| `DD_PROFILE` | The institutional profile: which agents may run, and with what approval. |
| `DD_AGENTS_CONFIG` | The list of agent URLs to read cards from. |
| `DD_SOURCES_CONFIG` | The pinned source copies the source check uses, and the re3data export a chosen repository is read from. |
| `DD_RUNS_DIR` | Where runs are written. |
| `DD_PROJECTS_DIR` | Where project records and uploaded documentation are kept ([Projects](specs/projects.md), not built yet). |
| `DD_REPOSITORIES_DIR` | The requirement sets for metadata standards and repository overrides ([Deposit](specs/deposit.md)). Only `dd-harness project choose-repository` reads them so far. |
| `DD_PRINCIPAL_ID`, `DD_PRINCIPAL_NAME` | Whom every run acts for where nobody signs in (the CLI, a development server). |
| `DD_OIDC_ISSUER`, `DD_OIDC_CLIENT_ID` | The OpenID Connect provider people sign in with ([Policy and identity](specs/policy-and-identity.md)). The app also takes the client's secret. |

The app's reference set is in `app/config/`; the workbench's development set is in `workbench/`.
Listing an agent makes it known; only the profile makes it permitted.

### Running it

On a developer's machine, `scripts/run-agents.sh` starts each agent on its own port and
`uv run data-director` starts the app (see the [README](../README.md#quick-start)). The shared
deployment is one Ubuntu VM that pulls `main` and serves it once CI has passed
([`deploy/README.md`](../deploy/README.md)):

```mermaid
flowchart LR
    browser(["Browser"])
    subgraph vm["Ubuntu VM"]
        nginx["NGINX<br/>HTTPS,<br/>/a2a closed"]
        app["data-director-app<br/>127.0.0.1:7860"]
        agents["data-director-agent@…<br/>hello :8101, quality :8102,<br/>standards :8105, director :8106"]
        runs[("/var/lib/data-director/runs")]
        projects[("/var/lib/data-director/projects")]
        timer["deploy timer<br/>every 5 min"]
    end
    github[("GitHub main<br/>+ CI passed")]

    browser -- HTTPS --> nginx --> app
    app -- "A2A (loopback)" --> agents
    agents -. "delegation callback" .-> app
    app --> runs
    app --> projects
    timer -- "fetch, build, switch" --> github
```

The app and agents listen on loopback only. The app signs people in with ORCID and answers 401 to
a request without a session; an agent reached directly carries no sign-in (#17), so only NGINX
is exposed. The VM holds no research
data: a project there holds only an inventory of its files and any uploaded documentation
([Projects](specs/projects.md)).

## Where to go next

| To understand | Read |
|---|---|
| What a request and an envelope contain | [`contract.md`](contract.md) |
| Each conductor step and its problem types | [`harness/docs/conductor.md`](../harness/docs/conductor.md) |
| Grounding modes and the linter's rules | [`harness/docs/grounding.md`](../harness/docs/grounding.md) |
| How agents are found and described | [`harness/docs/registry.md`](../harness/docs/registry.md) |
| How to write an agent | [`agents/README.md`](../agents/README.md) |
| The workbench's components, module by module | [`workbench/docs/architecture.md`](../workbench/docs/architecture.md) |
| How requirements are tested and reviewed | [`conformance.md`](conformance.md) |
| How each part is meant to work, and why | [`specs/`](specs/README.md) |
| What it is built on, and what it deliberately does not use | [What it is built on](#what-it-is-built-on), [Dependencies](specs/dependencies.md) |
