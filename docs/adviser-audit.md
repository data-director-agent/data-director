# Adviser audit: does one persona per kind of expertise need one agent?

An audit of the 16 in-tree agents under `agents/`, made in December 2026 on branch
`claude/youthful-clarke-fg2aum`. It asks whether the roster rule in
[Agents](specs/agents.md#the-roster), "one persona per kind of expertise", produces agents that
are deterministic code behind a thin model wrapper, and for each agent whether it needs to be a
separate agent at all. The facts are taken from the code and cited as `path:line`, relative to
`agents/` unless the path starts at the repository root. The specs are cited only for what they
claim, never as evidence of what the code does. This audit changes nothing: it is not a spec, and
no requirement, review or conformance record rests on it.

## Summary

The rule produces a mix. Four advisers are deterministic code with a model that writes one
sentence of prose beside the result: `advisor.files`, `advisor.linking`, `advisor.quality` and
`advisor.storage`, each through the shared `dd_sdk.summary`. A fifth, `advisor.repository`, does
the same with a rationale for each repository. In all five the model adds no fact the template
lacks. Measured by the same rule for every agent, 96–98% of their source lines are rules,
retrieval or templates. Four advisers do work that only a model can do, reading free text, and
have reasons of their own to stay separate: `advisor.dmp`, `advisor.documentation`,
`advisor.metadata` and `advisor.policy`. The rest fall in between.

Two of the four reasons for keeping an agent separate never apply in the code as it stands:

- No agent has a policy-gate class of its own: every card declares `advise`.
- No orchestrator turn runs two agents at once: delegations are called one after another.

So a separate agent is justified today only by its data scope, its egress or credentials, its
drafting, or the audit trail of the facts it proposes.

The orchestrator's tool count, 18 to 22 definitions, is below the 30–50 at which tool choice is
said to degrade. The size of those definitions is the real cost: their input schemas come to about
323,000 characters.

| Classification | Agents |
|---|---|
| Keep as a separate agent | `advisor.dmp`, `advisor.documentation`, `advisor.ethics`, `advisor.fairness`, `advisor.metadata`, `advisor.policy`, `orchestrator.model`, `orchestrator.stub` |
| Demote to a tool or MCP server behind a thinner agent | `advisor.files`, `advisor.linking`, `advisor.repository` |
| Fold into another agent as a Skill or a step | `advisor.quality` (into `advisor.fairness`), `advisor.storage` (into `advisor.documentation`) |
| Undecided | `advisor.rights`, `advisor.standards` |
| Outside the question | `example.hello`, a template that is nevertheless offered to the orchestrator as a tool |

## Method

- **Read.** For each agent: its README, `agent.py`, `factory.py`, every prompt file and every
  other module under `src/`, leaving out `evals/`. The specs read were
  [Agents](specs/agents.md), [Orchestration](specs/orchestration.md),
  [System and boundaries](specs/system.md) and the [Architecture review](architecture-review.md),
  together with the reference deployment in `app/config/agents.yaml` and
  `app/config/profile.yaml.example`.
- **Deterministic share.** Lines (`wc -l`) under each agent's `src/`, leaving out `evals/`,
  `factory.py`, `testing.py` and `__init__.py`. A line counts as model work if it is in a prompt
  file or in a module that exists only to prompt the model, call it, or parse and check its reply.
  The modules counted as model work were:
  - `advisor.dmp`: `match.py`, `read_plan.py`, `describe.py`, `review_model.py`
  - `advisor.documentation`: `prose.py`, `replies.py`, `revise.py`, `suggestions.py`,
    `readme_facts.py`, `checks.py`
  - `advisor.ethics`: `reader.py`
  - `advisor.fairness`: `write.py`
  - `advisor.metadata`: `suggest.py`, `categories.py`
  - `advisor.policy`: `advise.py`, `extract.py`, `tools.py`, `verify.py`, `reading.py`,
    `policy_text.py`, `pdf_text.py`, `attached.py`
  - `advisor.repository`: `explain.py`, all of it, though its template half is rules
  - `advisor.rights`: `interpret.py`
  - `advisor.standards`: `advise.py`, `tools.py`

  Everything else counts as deterministic: rules, retrieval, scoring, validation and templated
  text, including YAML rule tables. The shared `dd_sdk/summary.py` and `dd_sdk/explain.py` are not
  counted in any agent. Model modules hold some rules and rule modules hold a few model-handling
  lines, so read each share as ±5 percentage points, not as a precise measure.
- **Tool count.** From the code that builds the orchestrator's tools, applied to the reference
  deployment's registry. See [The orchestrator's tool count](#the-orchestrators-tool-count).
- **Roster state.** As the roster table gives it (`docs/specs/agents.md:229-234`), confirmed by
  `uv run pytest scripts/tests/test_roster.py`: 59 passed, and 1 skipped because no agent is a
  mock.

## Facts that hold for every agent

- **Policy-gate class.** Every card declares `action_class="advise"`, for example
  `advisor-dmp/src/dd_agent_advisor_dmp/agent.py:147` and
  `advisor-policy/src/dd_agent_advisor_policy/agent.py:65`. The reference profile assigns
  `advise` to all 16 agents (`app/config/profile.yaml.example`, `agents:`). The gate matches the
  assigned class against `actions_requiring_approval` ([Policy and identity](specs/policy-and-identity.md),
  invariant 3), so today no agent is gated differently from another.
- **Parallelism.** `orchestrator.model` runs a turn's tool calls one after another in a `for`
  loop (`orchestrator-model/src/dd_agent_orchestrator_model/agent.py:360-369`). Each call is
  `ctx.delegate(...)` (`agent.py:417`), a synchronous protocol that returns the child's envelope
  (`sdk/src/dd_sdk/agent.py:401-410`, at the repository root). A turn makes at most four
  delegations by default (`agent.py:151`). `orchestrator.stub` delegates in a list
  comprehension, also one after another
  (`orchestrator-stub/src/dd_agent_orchestrator_stub/agent.py:436-439`). Within a turn, no agent
  runs alongside another.
- **Handover.** No agent calls another. Context passes only through the harness's project facts
  and documents, after a person decides. For example:
  - the ethics adviser proposes a `SENSITIVITY` fact
    (`advisor-ethics/src/dd_agent_advisor_ethics/agent.py:402`), which the rights adviser reads
    once it is decided (`advisor-rights/src/dd_agent_advisor_rights/given.py:20-32`);
  - the Standards Librarian proposes `STANDARD` facts
    (`advisor-standards/src/dd_agent_advisor_standards/propose.py:59`) and reads the decided field
    of study (`advisor-standards/src/dd_agent_advisor_standards/decided.py:36`).
- **Model account.** Every model-backed adviser builds its model through the same
  `optional_model` seam. The reference registry marks only `advisor.standards`, `advisor.policy`,
  `advisor.documentation` and `orchestrator.model` as calling through the model broker
  (`app/config/agents.yaml`). That is a deployment's statement about the agent, not a need the
  agent has.
- **Versions.** The card's version is the one each envelope records. It disagrees with the
  package version in 10 of 16 packages: card `version=` against `pyproject.toml`. Examples:
  - `advisor.documentation`: 0.10.0a1 against 0.3.0a1
    (`advisor-documentation/src/dd_agent_advisor_documentation/agent.py:163`)
  - `advisor.standards`: 0.6.0 against 0.1.1-alpha.4
    (`advisor-standards/src/dd_agent_advisor_standards/agent.py:70`)
  - `advisor.quality`: 0.1.0 against 0.1.1-alpha.2
    (`advisor-quality/src/dd_agent_advisor_quality/agent.py:66`)

  The other seven are `advisor.dmp`, `advisor.fairness`, `advisor.policy`, `advisor.repository`,
  `example.hello` and both orchestrators. An "independently versioned audit trail" is a reason
  for separation only if the recorded version is reliable. Today it is written by hand.

## The roster

"Share" is the deterministic share of source lines, as defined in [Method](#method). "Classes" is
the number of input classes, which is the number of tools the orchestrator is offered for the
agent. Every adviser declares no Agent Skills (`skills=()`), and none has a `skills/` folder.

| Agent and state | Model use | Share | Tools, MCP servers and egress | Classes | Steps | Classification | Evidence |
|---|---|---|---|---|---|---|---|
| `advisor.dmp`, model-backed alpha | Three call sites with four prompts. It reads attached proposals and plans into proposed facts, each with a quote that code checks; reviews a plan against six requirements; and pairs commitments the rules left over. Without a model the review and the reading of a plan both abstain. | 39% | None; model endpoint only | 3 | `setup.project`, `setup.dmp-review`, `governance.dmp` | **Keep: own permissions.** It reads attached documents (`reads_attached`), which are the `documentation` content class, so a hosted model needs `documentation` in `hosted_models`. Reading free text is work a model must do. | `advisor-dmp/src/dd_agent_advisor_dmp/match.py:195`, `read_plan.py:144`, `read_plan.py:344`, `review_model.py:118`; `agent.py:170`, `agent.py:235`, `agent.py:266` |
| `advisor.documentation`, model-backed alpha | README prose and revision (`prose.py`); suggested answers beside open questions (`suggestions.py`). The data dictionary and the plan text are written by rule. | 66% | None; model endpoint only | 1 (`DraftRequest`) | `setup.documentation`, `preparation.documentation`, `setup.dmp-create` | **Keep: drafts documents.** Its payload is the core `Document`. It is the one agent the reference profile names for the `documentation` content class. | `advisor-documentation/src/dd_agent_advisor_documentation/agent.py:181`, `agent.py:301`; `prose.py:189`; `suggestions.py:212`; `dictionary.py:11`; `plan.py:14` |
| `advisor.ethics`, model-backed alpha | It reads field and file names for sensitive data that the keyword table missed. It may only add flags and up to three questions (`check`). | 71% | None; model endpoint only. Uses the `dd-duo` library. | 1 | `governance.sensitive-data-identify`, `governance.embargo` | **Keep: independently versioned audit trail.** Its `SENSITIVITY` proposals feed the decisions that the rights adviser, the Data Management Planner and the Documentation Editor read later. The embargo step is all template, and could be a step of this agent or of another. | `advisor-ethics/src/dd_agent_advisor_ethics/reader.py:142`, `reader.py:203`; `agent.py:172`, `agent.py:402` |
| `advisor.fairness`, model-backed alpha | One structured call writes a recommendation for each unmet check. The template gives the text from `checks.yaml`, and `met` never changes. | 88% | Five gateway servers: `artefact-checks`, `datacite`, `crossref`, `spdx`, `fdd`. The artefact checks server downloads a record's files. | 2 | `deposit.fairness`, `post.fairness`, `post.retrofit` | **Keep: own permissions.** It has the widest `tool_servers` grant, including a server that fetches published files, and it reads the project's draft metadata record (`documentation` class). | `advisor-fairness/src/dd_agent_advisor_fairness/agent.py:181`, `agent.py:210`; `write.py:134` |
| `advisor.files`, model-backed alpha | One summary through `dd_sdk.summary`. The template summary is the outcome statement. | 98% | None at run time. It imports `dd_format_sustainability` as a library, where the FAIR Assessor reaches the same descriptions through the `fdd` server. | 1 | `preparation.files` | **Demote** its format lookup and open-format judgement to the existing libraries and the `fdd` server. The harness's deposit review runs the same `inventory_hints`, and the step is shown done when an inventory is added, not by this agent. | `advisor-files/src/dd_agent_advisor_files/agent.py:40`, `agent.py:239-247`, `agent.py:303`; `harness/src/dd_harness/deposit_review.py:43`; `harness/src/dd_harness/progress.py:104` |
| `advisor.linking`, model-backed alpha | One summary through `dd_sdk.summary`; the template is the outcome statement. | 98% | Five gateway servers on the PID resolver: `datacite`, `crossref`, `orcid`, `ror`, `grants` | 1 | `deposit.links`, `post.links` | **Demote**, which is mostly done already. Resolution is on `mcp-pid`, and what remains is regex schemes, a checksum and a relation table. The agent adds the contract and a summary a template could write. | `advisor-linking/src/dd_agent_advisor_linking/agent.py:154`, `agent.py:192-203`; `resolve.py:125` |
| `advisor.metadata`, model-backed alpha | It suggests values beside questions: title, description, keyword, language, and a subject code from a closed set. It never writes the record. | 72% | `subjects` server (`list_terms`, `get_term`) | 1 (`DraftRequest`) | `preparation.metadata-standard`, `preparation.metadata` | **Keep: drafts documents.** It drafts the metadata record, a `Document`. | `advisor-metadata/src/dd_agent_advisor_metadata/agent.py:133`, `agent.py:138`, `agent.py:143`; `suggest.py:125`; `categories.py:59` |
| `advisor.policy`, model-backed alpha | A tool loop with five search tools that adds obligations, each standing on a quote that code finds in the record, and an extractor that reads policy pages, PDFs and attached documents. It is the most model-dependent adviser after the Data Management Planner. | 70% | Its own live HTTP, not through the gateway: Crossref, Open Policy Finder (with a key), DOAJ, FAIRsharing (with a login), ROR, and any address a record names. The `policy_text` setting turns page reading off. | 1 | `setup.requirements`, `governance.policies`, `repository.mandated` | **Keep: own permissions.** Its egress and credentials are its own, and it reads attached documents. Its handover to the Repository Librarian (`mandated_repositories`) is empty with the committed snapshot. | `advisor-policy/src/dd_agent_advisor_policy/advise.py:26`, `advise.py:438`; `extract.py:182`; `policy_text.py:35`; `factory.py:72`; `agent.py:93`, `agent.py:152`; `assess.py:93`; `advisor-policy/README.md:244-250` |
| `advisor.quality`, persona | One summary through `dd_sdk.summary`. The template joins the findings' messages. | 96% | None | 1 | `deposit.validate` | **Fold into `advisor.fairness` as a step.** Its six slot-presence checks repeat five of the FAIR Assessor's (identifier, title, keywords, creators, licence). The step is shown done by the harness's own validation event, not by this agent. | `advisor-quality/src/dd_agent_advisor_quality/checks.yaml`, `agent.py:106-114`, `agent.py:140`; `advisor-fairness/src/dd_agent_advisor_fairness/checks.yaml:35-136`; `harness/src/dd_harness/progress.py:97`, `progress.py:254-256` |
| `advisor.repository`, persona | It writes a free-text rationale for each repository, through the shared explainer. A rationale that names an identifier it was not given is replaced by the template's. It cannot add, drop or reorder candidates. | 97% | `fairsharing` server (`get_record`), or a committed snapshot; re3data and DataCite read from pinned snapshots | 1 | `repository.recommend`, `repository.pid`, `repository.access-and-costs`, `repository.certification` | **Demote.** The registry readers (re3data, DataCite, DFG subjects) and the rule-based ranking speak no contract and could be a library or MCP server. The model's output is one field, and the template already states its basis. | `advisor-repository/src/dd_agent_advisor_repository/agent.py:228`, `agent.py:362-371`; `explain.py:54`; `gateway.py:28` |
| `advisor.rights`, model-backed alpha | It reads a free-text reuse wish into one of four values, orders at most five licences and adds up to three questions, all from a closed set. When the reuse wish is free text, the model's reading narrows the five licences the template would offer. | 68% | `spdx` server (`get_licence`), or a packaged table | 1 | `deposit.licence`, `deposit.access` | **Undecided.** The template already asks the same four-way choice (`REUSE_QUESTION`), so a choice question might replace the model. No run with a real model has measured whether the model's reading beats that question, and the `licence-choice` Skill is not written. | `advisor-rights/src/dd_agent_advisor_rights/interpret.py:162`; `agent.py:82`, `agent.py:204`; `retrieval.py:31`; `advisor-rights/src/dd_agent_advisor_rights/evals/README.md:88-89` |
| `advisor.standards`, persona | A tool loop searches FAIRsharing and adds standards and concerns that the rule ranking missed, each checked against a retrieved record. The rationale has a template. | 72% | Its own FAIRsharing search from the agent, not through the gateway, and not declared in `tools=`; a committed snapshot by default | 1 | `setup.formats`, `preparation.formats`, `preparation.vocabularies` | **Undecided.** The additions are the one model contribution here that rules cannot reproduce, but they are unevaluated. If they add little, this is a demotion like the Repository Librarian's. | `advisor-standards/src/dd_agent_advisor_standards/advise.py:23`, `advise.py:360`; `tools.py:26`; `propose.py:59`; `advisor-standards/README.md:157-159` |
| `advisor.storage`, model-backed alpha | One summary through `dd_sdk.summary`. The card's own description says "Rules only". | 96% | None. Reads the profile's `institution_storage`, which the conductor fills. | 1 | `setup.storage` | **Fold into `advisor.documentation` as a step.** The Documentation Editor already reads the same `institution_storage` and orders it by the sensitivity decision, by rule. The referral to a data steward when no service suits personal data would move with it. | `advisor-storage/src/dd_agent_advisor_storage/agent.py:79`, `agent.py:143-166`; `advisor-documentation/src/dd_agent_advisor_documentation/storage.py:1-10`, `storage.py:49-59` |
| `example.hello`, deterministic by design | None | 100% | None | 1 | none | **Outside the question.** It is a template, but the reference registry lists it, so the model orchestrator is offered it as a tool. | `example-hello/src/dd_agent_example_hello/agent.py:56`; `app/config/agents.yaml` |
| `orchestrator.stub`, deterministic by design | None; routes by rules in `routing.yaml` | 100% | None; delegates through the harness | 1 (not offered) | none | **Keep: own permissions.** It has `delegation` grounding, and only a delegation agent is given a grant. | `orchestrator-stub/src/dd_agent_orchestrator_stub/agent.py:199`, `agent.py:436-439` |
| `orchestrator.model`, deterministic by design or not an adviser | Every turn: it chooses tools and writes the reply | — | None of its own by design; delegates through the harness | 1 (not offered) | none | **Keep: own permissions.** It has `delegation` grounding. | `orchestrator-model/src/dd_agent_orchestrator_model/agent.py:318-332`, `agent.py:360-369` |

## The orchestrator's tool count

`orchestrator.model` builds one tool per input class of every agent in the harness's manifest. It
leaves out delegation agents and itself
(`orchestrator-model/src/dd_agent_orchestrator_model/delegations.py:55-92`, `delegable` at
`delegations.py:33-38`). The manifest lists every registered agent, whether or not the profile
enables it ([Orchestration](specs/orchestration.md), invariant 9). The orchestrator then adds its
own tools (`agent.py:318-332`).

The count, for the reference registry (`app/config/agents.yaml`):

| Source | Definitions |
|---|---|
| `advisor.dmp` (`ProjectDescriptionRequest`, `DmpCommitments`, `DmpReviewRequest`) | 3 |
| `advisor.fairness` (`PublishedRecord`, `ProjectMetadataDraft`) | 2 |
| The other 11 advisers, one class each | 11 |
| `example.hello` (`Salutation`) | 1 |
| `orchestrator.stub` and `orchestrator.model` (delegation, left out) | 0 |
| **Delegation tools** | **17** |
| `ask_questions`, always | 1 |
| `name_project`, if the project has not been named by a person | 0–1 |
| `propose_data_description`, in a project | 0–1 |
| `set_entry_point`, in a project whose entry point the researcher has not chosen | 0–1 |
| `suggest_setup_answers`, while an intake question is unanswered | 0–1 |
| **Total offered in one call** | **18–22** |

The class counts come from each card's `accepts`, read by importing every agent's spec. They
agree with the cards' `accepts=` in the code, for example
`advisor-dmp/src/dd_agent_advisor_dmp/agent.py:148-152`.

The total is below the roughly 30–50 definitions at which tool choice is said to degrade. That
threshold is taken as given in the request for this audit, not checked here. Folding the two
advisers above would take the count to 16–20, and leaving `example.hello` out of a production
registry would take one more off.

Count is not the constraint; size is. Each tool's input schema is the class's JSON Schema, with
the shared definitions inlined (`tool_schema`, `delegations.py:95-103`). Measured with
`json.dumps`:

- The 17 delegation tools come to about 323,000 characters.
- The orchestrator's own tools come to about 5,400 characters.
- `DraftRequest` is the largest schema at 58,000 characters, and it is offered twice: once for
  the Documentation Editor and once for the Metadata Librarian.
- `RepositoryNeeds` is 36,000 characters, and `DatasetProfile` 28,500.

At a rough four characters per token, that is in the order of 80,000 tokens of tool definitions
sent on every call. This audit did not test whether that harms tool choice. It is a larger cost
than the number of tools.

## What this does not show

- **A line count is not a value.** A share of 96% says how much code is rules, not how much the
  model's 4% is worth to a researcher. Neither this audit nor the code measures whether a model
  summary helps a researcher more than the template.
- **No evaluation with a real model.** The evaluation sets cited above run with fake models.
  Where a classification turns on whether a model beats a template (rights, standards), the
  evidence is missing, and it is marked undecided for that reason.
- **One deployment.** Permissions were read from the reference profile and registry. A
  deployment could give an agent a different action class or grant, and that would add a reason
  to keep it separate. Nothing in the code needs one today.
- **No runtime behaviour.** Parallelism was read from the code, not observed. Turns of
  different conversations do run side by side; this audit covers one turn only.
- **Folding and demoting are not designed here.** For example, folding `advisor.quality` into
  `advisor.fairness` would give the FAIR Assessor a step whose input class (`MetadataRecord`) it
  does not accept today. Each change would need its own issue and a spec change to the roster.
- **The tool threshold** of 30–50 definitions is the figure given in the request, not one this
  audit verified.
