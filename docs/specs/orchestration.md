# Orchestration

## Intent and scope

The Blueprint's Data Director is one agent a person converses with, which hands work to
specialist agents (§9.3). This spec covers how that works here: conversations made of turns, an
orchestrator that delegates to other agents only through the harness, and how an orchestrator
places agents in the researcher's work by the Blueprint's entry points (§8.1) and process flow
(§8.2). The step-by-step mechanics of a delegated run are in
[the conductor](../../harness/docs/conductor.md#delegation) and
[Architecture §4](../architecture.md#4-conversations-and-delegation).

An orchestrator is an ordinary agent whose grounding mode is `delegation`. Two exist and share one
specification (`Message` in, `Reply` out): `orchestrator.stub`, a fixed, model-free reference that
routes by rules, and `orchestrator.model`, which lets a model decide. The contract admits either
without change.

Out of scope here: the grounding mode's linter rules and the `invocation:` canonicalisation
([Evidence and grounding](grounding.md)); the grant's wire keys, the callback's envelope encoding
and the child's trace link ([Transport and tracing](transport.md)); the registry, manifest and
roster ([Agents](agents.md)); which agent the app opens on and how the browser shows a
conversation ([The app](app.md)); a conversation's project and who may see it
([Projects](projects.md)). Governance as an entry point (open, restricted or unshared paths) is
deferred by the Blueprint to v2.0 (Appendix G, comment 1).

## Invariants

1. **A turn is one invocation.** A conversation is the set of top-level invocations sharing a
   `conversation_id`; a delegated child belongs to the conversation but is not a turn. Each turn
   is held to every rule any invocation is. (`harness/tests/test_conversations.py`)
2. **Conversations are derived from the run storage, never stored apart from it.** Turn order is
   the order in which the conductor stored the turns ([Storage](storage.md), invariant 3). So is
   a conversation's title, taken from the first turn that did not fail (or the first turn, if
   every turn failed), so that a message nobody answered does not name the conversation or its
   project: that turn's `Reply.conversation_title` if a model wrote one, otherwise the start of
   its message, with `title_source` saying which (`harness/tests/test_conversations.py`).
3. **The history is part of the input.** What an agent was shown of earlier turns travels inside
   `Message`, so the input hash covers it and every transport gives the agent the same document.
   (`agents/orchestrator-stub/tests/test_orchestrator_stub.py`,
   `test_history_is_part_of_the_input_hash`) So does what the conductor says of the
   conversation's project: a `Message`'s `project_inventory` names the inventory the project
   holds, and `orchestrator.model` opens the current message with a note of it, so it neither
   asks for the inventory again nor copies one into an agent's input ([Projects](projects.md)).
   The note gives the inventory's media types and tables, so the model states the kinds of data
   for the researcher to confirm instead of asking what the files are (#1287).
4. **A turn follows the latest.** A turn names the turn it follows, and one that does not follow
   the conversation's latest stored turn, or that arrives while another turn of the conversation
   is running, is refused before anything runs. So a message resent after a dropped connection
   never runs twice, two windows cannot fork a conversation, and each turn's history is exactly
   the conversation as it stood. The app enforces this at its turn endpoint, where it also builds
   the history from the stored turns rather than taking one from the caller, under a lock kept in
   the run store, so app processes over one store refuse alike ([Storage](storage.md), "Turn
   locks"). Not yet on `main`:
   TODO(#337, #390).
5. **An orchestrator reaches other agents only through the harness, under a grant.** The grant is
   live only while the orchestrator's own invocation runs; the harness refuses a callback with an
   unknown or expired grant, and a delegation to the orchestrator itself. Each child is an
   ordinary invocation: gated by the conductor's profile, input-checked, linted, stored and given
   its own trace. (`harness/tests/test_delegation.py`)
6. **Delegation is one level deep.** A child is never given a grant, and `orchestrator.model`
   offers no delegation-mode agent, itself included, as a tool.
   (`test_self_delegation_and_a_second_level_are_refused`;
   `agents/orchestrator-model/tests/test_orchestrator.py`,
   `test_delegation_agents_and_itself_are_not_tools`)
7. **Only the conductor sets lineage.** A caller's request carrying `parent_invocation_id` is
   refused. A child's conversation, project and the human it acts for come from the grant, never
   from whoever sent the callback. The parent's `delegations` is the conductor's record of the children
   it ran under that grant, kept when the parent later fails and including a child that finishes
   after the parent returns.
   (`test_a_caller_may_not_set_lineage_or_use_an_unknown_or_expired_token`,
   `test_a_child_acts_for_its_parents_principal_not_its_callers`,
   `test_delegations_are_kept_when_the_parent_fails_after_delegating`,
   `test_a_child_that_finishes_after_its_parent_is_still_recorded`)
8. **An orchestrator has no tools except its delegations, `ask_questions`, `name_project`,
   `set_entry_point`, `propose_data_description` and `suggest_setup_answers`.** A
   model-backed orchestrator is offered one tool per input class of each agent in the harness's
   manifest, and `ask_questions`, which reaches nothing: called alone it ends the turn, and the
   reply carries its questions as `Reply.reply_questions`. In a project no person has named
   (`Message.project_title_by_researcher` false) it is also offered `name_project`, which reaches
   nothing either: the reply carries the name as `Reply.new_project_title`, which the conductor
   records as the project's title ([Projects](projects.md), invariant 21), and the turn goes on.
   In a project whose researcher has not chosen an entry point
   (`Message.project_entry_by_researcher` not true) it is also offered `set_entry_point`, which
   reaches nothing: the reply carries the entry point the model worked out from what the
   researcher said as `Reply.new_project_entry`, which the conductor records (invariant 18), and
   the turn goes on. In a project it is also offered `propose_data_description`, which reaches
   nothing: the reply carries, as `Reply.proposed_facts`, a `data_description` fact in the
   researcher's own words, with the words it rests on as `proposed_because`, which the conductor
   records as a proposal for a person to confirm ([Projects](projects.md), invariant 28), and the
   turn goes on. Only a confirmed description reaches an agent, so a model's reading of what the
   researcher said never becomes a fact without a person. While the project's intake has a question the researcher has not answered
   (invariant 20), it is also offered `suggest_setup_answers`, which reaches nothing: the reply
   carries, as `Reply.intake_suggestions`, the answers the model read in what the researcher
   said, each a question id and one fixed option of a question asked from the project's entry
   point, never "Not sure". The conductor records them as suggestions, not answers
   ([Projects](projects.md), rule 20), and the turn goes on. The model suggests only what the
   researcher said plainly and leaves a question it cannot settle. It is offered once the project
   has an entry point, and may suggest an answer to a question already answered when what the
   researcher said since contradicts it, such as data about people after "No" to sensitive data;
   the journey then offers to revisit the answer (#1698). Nothing else is offered: no MCP server, no server tool
   (web search, web fetch, code execution), no Agent Skills; its package depends on and imports
   nothing that could provide one: only the SDK, and `dd_subjects`, the subject classifications
   the discipline question suggests fields from (invariant 16), which is data read with the
   standard library. This holds on every provider: the tools are offered as
   `dd_sdk.model.ToolSpec`s and the loop keeps its conversation in `dd_sdk.model`'s neutral
   types, which each adapter translates, so the orchestrator imports no provider's client.
   (`agents/orchestrator-model/tests/test_orchestrator_only_delegates.py`, for Claude's adapter
   and the OpenAI-compatible one)
9. **An orchestrator learns what it may invoke from the harness's manifest**, read through its
   grant, and keeps no list of agents of its own. The manifest lists every registered agent; the
   policy gate still refuses a child the profile does not enable, and the orchestrator relays that
   refusal like any other outcome. The manifest is the harness card's manifest extension: one
   entry per agent, its `describe(spec)` without the class schemas and with `schemas_digest`, the
   digest of the schemas the harness serves for that agent at `/a2a/schemas/{agent_id}`
   (`dd_sdk.manifest`). An orchestrator gets an agent's schemas through `delegate.schemas_of`,
   which fetches them only when the card names a digest it does not already hold and refuses a
   document that does not match it. (#1590;
   `test_a_delegation_agent_reads_what_it_may_invoke_from_the_harness_card`,
   `test_a_child_refused_by_policy_is_recorded_and_relayed`,
   `harness/tests/test_delegation_schemas.py`)
10. **An orchestrator succeeds once it has replied, whatever its children's outcomes.** A failed
    child stays failed on its own envelope and in the parent's `delegations`, and the reply says
    what went wrong and what to try next. The parent fails only when it cannot reply at all: for
    a model, when the provider fails (`dd_sdk.model.ModelCallError`, such as an endpoint that
    refuses tools) or the model declines. A model-backed orchestrator needs a model that calls
    tools; a tool call whose input cannot be read runs nothing, is answered with an error and
    counts against the turn's limit of delegations, so the loop ends whatever the model sends.
    (`test_a_failed_or_refused_child_is_reported_and_the_parent_succeeds`,
    `test_a_declined_turn_fails_the_run`, `test_a_provider_that_does_not_answer_fails_the_run`,
    `test_a_tool_call_whose_input_cannot_be_read_runs_nothing`)
11. **The process flow is Blueprint data in the SDK and names no agent.** It holds the three entry
    points and six phases; each step has a stable id `<phase>.<step>` and the requirements its
    figure caption names, often none. Step ids are unique and never a requirement ID.
    (`sdk/tests/test_process_flow.py`)
12. **An agent's `serves` names process-flow steps only.** A requirement ID, or any unknown name,
    is a `SpecError`. A description without `serves` serves nothing. The requirements an agent
    bears on are derived from its steps, never declared. (`sdk/tests/test_agent_spec.py`,
    `test_serving_anything_but_a_step_is_refused`)
13. **A step's agents are exactly the agents whose manifest entry serves its id.** The SDK's
    `plan` and the app shell's phase tracker make the same join; no orchestrator or page keeps a
    map of its own. (`test_an_agent_is_planned_at_the_steps_it_names_and_no_other`;
    `app/web/src/flow/serving.test.ts`)
14. **A step with no agent is named as one no agent can help with yet, in plain words.** An
    orchestrator never skips such a step or does it itself. What a researcher reads names no
    requirement ID, step id or agent id and does not mention the Blueprint: those are for
    traceability (`serves`, rationales, traces, `docs/requirements.yaml`). The model-backed
    orchestrator is shown no requirement ID at all, in its prompt's flow or its tools'
    descriptions, so it has none to repeat; asked for a step with no agent, it says what the step
    is for, gives general background, does not send the researcher to an agent that serves a
    different step, and offers steps that have one as a choice question.
    (`test_entry_two_lists_phases_two_to_six_with_the_agents_and_the_gaps`;
    `test_the_flow_for_a_researcher_facing_model_names_no_requirement`;
    `test_the_prompt_carries_every_entry_point_and_phase_and_names_no_agent`)
15. **On a first turn that names no task, an orchestrator asks which entry point applies**, then
    follows the phases from that entry. In a project whose entry point is already known
    (`project_entry`, from the intake of invariant 20 or the phase tracker), it does not ask
    again, and suggests the next step from that entry instead (invariant 19). The stub's question and its list of steps are templates
    that delegate nothing and rest on the input alone; it asks as a choice question keyed `entry`
    whose values are the entry numbers, and reads `reply_answers` choosing one before any rule. The model's prompt carries the whole flow
    with step ids, tells the model not to show ids to the researcher, names no agent, and is the
    same on every run so that it caches.
    (`test_the_prompt_carries_every_entry_point_and_phase_and_names_no_agent`,
    `test_a_project_whose_intake_gave_an_entry_point_is_not_asked_for_it_again`,
    `test_a_project_with_no_entry_point_is_asked_for_one_on_its_first_turn`,
    `test_a_first_turn_in_a_project_with_an_entry_point_suggests_a_step_and_does_not_ask`,
    `test_the_prompt_says_not_to_ask_again_and_is_the_same_with_or_without_an_entry_point`)
16. **Questions never hold up the conversation.** A reply that asks a series of questions ends
    `succeeded` like any other; nothing is suspended or waits for the answers. The researcher
    answers them one at a time in the app, and the next turn sends every answer together, as
    `reply_answers`, or ignores them and says anything; either is a `Message`. Any question may be
    skipped. The history writes the questions as text after the reply that asked them, so the
    agent sees on a later turn what it asked, and the answers are the next turn's `message_text`.
    The answers are checked against the questions the latest turn asked before the turn runs: each
    names a question asked, once; a choice answer's values are from its options, one unless
    several may be chosen, with words only where allowed; a text answer is words alone, within its
    kind's length; and at least one question is answered.
    (`test_questions_show_in_history_and_answers_are_checked_against_them`,
    `test_asking_questions_ends_the_turn_and_the_reply_carries_them`)
    The model orchestrator asks for the researcher's discipline with the question key
    `discipline`, which it always shows as a short text question suggesting the fields of a
    published subject classification (`Question.question_suggestions`, from `dd_subjects`),
    never fields the model wrote. No list is required, because the registries downstream each use
    their own (re3data the DFG classification, many institutional repositories ANZSRC), so the
    answer stays the researcher's own words. Which classification is suggested is the
    deployment's choice, through the orchestrator's `fields_of_study` setting (the profile's
    `agent_settings`, [Policy and identity](policy-and-identity.md), invariant 22): `anzsrc-for`,
    the ANZSRC 2020 Fields of Research (CC BY 4.0), by default; `oecd-fos`, the OECD Fields of
    R&D; or `none` (#1406; `test_the_profile_chooses_the_scheme_or_none`).

17. **A step the Blueprint has and this project does not yet do is in the flow, marked
    `out_of_scope`.** No step is marked now: the Data Management Plan steps are all in scope.
    Writing a plan (`setup.dmp-create`) and reviewing one (`setup.dmp-review`) are served by
    alpha agents; updating it after publication (`post.dmp-update`) has no agent yet, so it is a
    gap like any other, and verifying a deposit against an existing plan (`governance.dmp`, R8)
    is in scope. The marker stays for a step a deployment keeps in the flow and does not do. The
    phase tracker and the stub name such a step and say "out of scope for now"; the model's
    prompt marks it and tells the model not to offer to do it or look for a tool. An agent that
    serves one is a `SpecError`, so none can appear to cover it, and a researcher may not mark
    one. (`test_the_data_management_plan_steps_are_in_the_flow_and_in_scope`,
    `test_data_management_plan_steps_are_in_scope`,
    `test_serving_a_step_that_is_out_of_scope_for_now_is_refused`,
    `test_the_prompt_tells_the_model_not_to_offer_a_step_marked_out_of_scope`)
18. **Where a project is in the flow is derived from its log on every read, never stored.** No
    orchestrator, page or store keeps a current step. The harness reads each step's state (open,
    started, done or skipped) from the project log (`dd_harness.progress`): an inventory shows the
    files described, a repository chosen shows one recommended, and a document's versions show its
    step started once drafted and done once approved, a README with any data dictionary drafted
    alongside it. A README drafted before the project's inventory is added plans the
    documentation, so its versions show `setup.documentation`; one drafted after shows
    `preparation.documentation` (#1017). A summary of the project proposed shows `setup.project`
    started, and one a person decided shows it done. The last validation shows `deposit.validate` done if it conforms and started if
    not, and a package built shows `deposit.finalise` done. Everything else is the researcher's own word, an `entry_chosen` or `step_marked`
    event, which they may change at any time; what the log produced outranks a skip. The one
    exception is the entry point an orchestrator's model worked out from what the researcher said,
    such as data already collected: a succeeded `Reply`'s `new_project_entry` is an
    `entry_chosen` event with `entry_source` `model`, caused by the run, so that the journey the
    app shows matches what the reply told the researcher. It is a weaker word. The researcher's own
    choice (`entry_source` `researcher`, or none on an older event) replaces it, and once they have
    chosen, the store refuses a model's and records nothing, so the model is no longer offered
    the tool (`Message.project_entry_by_researcher`). The phase tracker says when Data Director set
    the entry point. A model's suggested answer to another intake question
    (`Reply.intake_suggestions`, invariant 8) is weaker still: it is not a word at all, and marks no
    step skipped and no step done, because a wrong "No" to sensitive data would skip the
    governance steps on a guess the researcher never saw. Only the researcher's answer marks
    steps. The conductor
    puts the entry point and the states into a `Message` in a project (`project_entry`,
    `project_progress`), so the input hash covers them, and the project summary carries the same
    derivation for the phase tracker. With each state it gives the word that decided it
    (`step_reasons`): the log's work, naming the event and any document; the researcher's mark; or
    the intake question whose answer skipped it, with when it was recorded. So the app can say why
    a step stands where it does and the shell works out no state of its own. It also gives the
    intake's decision points (`decisions`), each with the step it sits before in §8's figures
    (`IntakeQuestion.before`) and its current answer, which the journey map draws. Neither reaches
    a `Message`. Work done out of order, or before the entry phase, counts.
    (`harness/tests/test_progress.py`,
    `test_a_message_in_a_project_is_told_its_entry_point_and_progress`,
    `test_a_reply_records_the_entry_point_a_model_worked_out`, the storage conformance kit's
    `check_a_researchers_entry_point_is_never_replaced_by_a_models` (`dd_harness.testing.storage`),
    `agents/orchestrator-model/tests/test_orchestrator_entry.py`)
19. **The next step is a suggestion, never a gate.** `suggested_next` names one step: the first
    from the entry phase that is neither done nor skipped, in scope and not optional, with a step
    begun before one not begun. Within the phase of that first open step, a step an agent the
    deployment enables serves comes before one no agent serves, so that a new project's card does
    not open on a step nothing can help with (#1377);
    the suggestion never leaves that phase for an agent, and where none of its steps is served it
    is the first open one, named as having no agent (invariant 14). The steps it passed over for
    a served one are named (`dd_sdk.process_flow.passed_over`, the progress's `passed_over`), so
    the app can say why the suggestion is not the first in §8's order. The harness reads the enabled
    agents from the app's conductor (`ProjectProgress.serving`), and the model's note from the
    manifest it is given, so the card, the tracker and both orchestrators agree. With no entry point recorded,
    where the researcher is is not known, so it names only a step begun, from any phase, or none:
    it never sends a researcher whose data are collected back to Phase 1. The tracker then asks
    where they started, and the model's note names no step and tells it to find out. Both orchestrators and the
    tracker use that one function; none refuses a step because it is not yet time. The stub offers
    the suggestion with a few other open steps as a choice question whose values are step ids;
    choosing one delegates the inputs `routing.yaml` gives for that step to the agent serving it,
    which the conductor fills from the project, and a step with no agent is named as having none
    (invariant 14). The model is told the states in a note from the harness, and its prompt tells
    it to suggest the next step and follow the researcher. No orchestrator records a step as done.
    (`sdk/tests/test_process_flow.py`;
    `agents/orchestrator-stub/tests/test_guides_the_loop.py`;
    `agents/orchestrator-model/tests/test_orchestrator_guides_the_loop.py`;
    `test_the_model_is_told_where_the_project_is_only_in_a_project`)
20. **A new project opens with the harness's intake, which asks the least that places it in the
    flow.** Before the first turn of a project with no entry point, the app shows the intake. Data
    Director asks first, so the researcher need not know what to type. The questions are Blueprint
    data in the SDK (`dd_sdk.intake`, beside `dd_sdk.process_flow`). They name no agent and run no
    orchestrator, so the stub and the model behave the same. Each question is a core
    `Question` of kind `choice` and is asked one at a time. Each, apart from the first, is asked only from the
    entry points that reach its step:

    | Question id | Asks | From entry | An answer of "No" marks skipped | An answer of "Yes" marks skipped |
    |---|---|---|---|---|
    | `intake.entry` | Where are you with your research data? | always, first | (the answer is the entry point: `entry_chosen`) | |
    | `intake.dmp` | Do you have a Data Management Plan for this project? | 1, 2 | `setup.dmp-review` | `setup.dmp-create` |
    | `intake.sensitive` | Does the data include personal or otherwise sensitive information? | 1, 2 | `governance.sensitive-data-identify`, `governance.sensitive-data-handle` | nothing, but it says at once not to share the data itself |
    | `intake.repository-mandated` | Has a funder, journal or institution said where the data must go? | 1, 2, 3 | `repository.mandated` | `repository.recommend` |

    So the intake asks at most four questions, and two from entry 3. The entry question's option
    values are the entry numbers; the others' are `yes`, `no` and `not-sure`, each a single choice
    with no "Something else" (`sdk/tests/test_intake.py`). Every question but the first
    offers "Not sure", which records the answer and marks nothing. No answer ever shows a step as
    done. "Yes" to a mandated repository marks the recommendation of one skipped, as Figure 3's
    "Yes" branch does. The Data Management Plan question follows Figure 1's branches: "Yes" marks
    creating a plan skipped and "No" marks reviewing one skipped. The skip records the branch not
    taken; once a plan written in the project after "No" is approved, the review is open again
    ([Projects](projects.md), rule 20), and a skip before the entry point does not bring its phase into the tracker (`dd_sdk.process_flow.progress`). "Yes" to sensitive data
    says at once, in the card, not to paste or upload the data itself into the conversation, and
    that the governance step covers how it is handled: Blueprint §5.2 asks that sensitive data not
    reach the model without institutional authorisation, and Figure 2 asks that it be anonymised
    first in a cloud deployment. The notice marks no step and does not depend on the deployment.
    The questions are the same for every deployment: a profile may not change or extend them. The
    intake gathers nothing else. Funder, discipline, data types,
    embargo and licence are asked by the step that needs them, when the researcher reaches it.
    What the project is and the data it will produce are the first such step, and the first of
    Phase 1: "Describe your project" (`setup.project`), our addition to Figure 1, which every later
    planning step builds on. The Data Management Planner serves it, proposing what the researcher
    said and what an attached proposal or award letter says as project facts for them to confirm
    ([Projects](projects.md), invariant 28). It is a step and not part of the intake because its
    answers are read from the researcher's documents and confirmed like any fact, and are asked
    only once the researcher reaches planning: a researcher who joins at entry 2 or 3 is not
    asked them first.
    The rest of Phase 1 runs in this order (#1534): what the funder and institution require of the
    data plan (`setup.requirements`, our addition, served by the Policy Adviser as it serves
    `governance.policies`), then Figure 1's Data Management Plan decision (`setup.dmp-create` or
    `setup.dmp-review`), then documentation, storage and formats, which work out sections of the
    plan in more detail. Figure 1 has the plan last; requirements come first because they decide
    what the plan must cover, and the plan before its sections because it is what a funder asks
    for at application. The plan does not move to a later phase: Entry 2 joins at Phase 2, after
    collection, and `governance.dmp` (R8) checks sharing against a plan that must already exist.
    The repository and licence chosen in Phases 3 and 5 enter the plan as intentions and are
    updated later (`setup.dmp-review`, `post.dmp-update`).
    Answers are the researcher's own word, recorded in the project log and read like
    `step_marked` ([Projects](projects.md)). They can be changed at any time, from the phase tracker
    or by answering again. The researcher may skip a question, dismiss the intake, or type instead.
    None of these holds up the conversation (invariant 16). When the intake ends, the app says which
    phase the project starts at, by its researcher-facing name, and which step `suggested_next`
    proposes, and offers to start the conversation with that step: the researcher's press sends
    their opening turn naming it ([App](app.md), rule 25). The conductor gives the orchestrator
    the answers beside the entry point on every turn (`Message.project_intake`), "Not sure"
    included, since no step state shows it, so that the model neither asks them again nor denies
    them; when the researcher said they have a Data Management Plan and attached no document, the
    model invites them to attach it and mark it as their plan (#1374), and when documents are
    attached but none is marked as the plan, to mark which one it is ([Projects](projects.md),
    invariant 32; #1447). When the researcher said they have none, the model offers to help write
    one, and, once a plan written in the project is approved (`setup.dmp-create` done), offers to
    review it instead. A researcher who dismisses the intake or types instead may still say where they are
    in their own words; the model then records the entry point it worked out (invariant 18).

    The intake asks only what the researcher has not answered, but it does not ask from scratch
    what they have already said. A researcher who types before answering, as the card invites,
    may say where they are, whether the data are sensitive, or that a funder has named a
    repository. The model records the entry point it worked out and suggests the other answers
    (invariant 8). The card still asks each question that has only a suggestion, with the
    suggestion chosen and a note that Data Director took it from what the researcher wrote; Next
    makes it the researcher's answer. An entry point the model set counts at once, so the phase
    tracker and the next turn are not held up, but the card still asks the entry question, with
    that entry point chosen, until the researcher confirms or changes it; until then the intake
    stays pending. A question with neither answer nor suggestion is asked with nothing chosen.
    When a later answer in the conversation, or a fact an agent proposed, contradicts a setup
    answer, the note says so beside the answer, and the model neither describes the data by it nor
    says the researcher gave it as if it still held; it tells them they can revisit it on their
    journey ([Projects](projects.md), rule 20; #1698). The confirmation of the entry point is not
    built yet, TODO(#908): today a model's entry point answers the entry question, which the card shows chosen with that note
    but does not hold pending, and the other questions are asked with nothing chosen. A
    Blueprint reading checked the wording, the entry points and the mapping
    ([The intake against §8](intake-reading.md)).
21. **What people decided reaches the model as decided.** In a project, the model-backed
    orchestrator opens the current message with a note from the harness naming the repository the
    researcher chose (`Message.project_repository`, by name and re3data identifier) and each fact
    people decided (`Message.project_decisions`), written from their structured values only,
    never from anyone's words about why. Like the progress note it is derived from the project
    record on every turn, so a choice made after the conversation started reaches the next turn.
    The prompt tells the model to treat each as decided until the researcher changes it, not to
    say it is undecided, and to put a decided value into an agent's input where the input has a
    place for it. With nothing chosen or decided there is no note, and none says that nothing is
    decided, since a profile may keep `decisions` from a hosted model ([Projects](projects.md),
    invariant 8). A standard is chosen on the project page, not in the conversation: when the
    Standards Librarian recommends standards, the prompt has the model say that each is proposed
    there for the researcher to confirm or reject, and not ask for a choice that would not be
    recorded (#1391). (#1168; `agents/orchestrator-model/tests/test_orchestrator_decisions.py`;
    `harness/tests/test_project_repository_given.py`)
22. **The model speaks of the latest draft, and of the inventory as it now is.** A drafted
    document reaches the model within a turn as the drafter's result, and in later turns only as
    its own earlier replies, which describe the version it saw then. So, in a project, the
    inventory note says when the inventory replaced an earlier one and how many files that one
    listed (`InventorySummary.inventory_revised_from_file_count`), as when a researcher leaves
    files out in Edit inventory, without naming what was left out; and a note gives the latest
    version of each drafted document, its state, and whether it was drafted since the inventory
    was last added (`Message.project_drafts`). Both are derived from the project record on every
    turn. The prompt tells the model that such a revision has taken effect, and to say which
    files a draft lists only from a draft's text in this turn's results, never from its memory
    of an earlier version. (#1280;
    `agents/orchestrator-model/tests/test_orchestrator_inventory_revision.py`;
    `harness/tests/test_project_runs.py`)
23. **Unsettled consent pauses the sharing steps but leaves a way on.** When the data involve
    people and the researcher does not know whether participants' consent and ethics approval
    cover sharing, the model-backed orchestrator pauses the sharing steps and asks one fixed
    choice question, `consent-provisional`: continue provisionally, for planning only
    (`provisional`), or wait (`wait`). The orchestrator puts the question's wording and options in
    itself, whatever the model wrote, and reads the choice from `reply_answers`, never from the
    message's words, so one click is enough. Once `provisional` is chosen, a note from the harness
    opens the message: advice such as a repository shortlist, README or metadata record is
    labelled provisional and says it depends on consent and ethics approval. Building and
    depositing stay blocked whatever is chosen: the confirmation before packaging covers
    participants' consent, and no package is built, so none is deposited, until it is given
    ([Deposit](deposit.md)). The pause on sensitive data itself is unchanged. (#1327;
    `agents/orchestrator-model/tests/test_orchestrator_provisional.py`)
24. **The orchestrator offers a data steward and raises nothing.** When an agent abstains or is
    referred, or the researcher is stuck on something no agent can help with, the model-backed
    orchestrator may offer one fixed choice question, `ask-steward`: ask a data steward (`send`)
    or not now (`not-now`). As with `consent-provisional`, the orchestrator puts in the
    question's wording and options itself. The app shows the offer and, on `send`, opens the
    escalation only once the researcher has seen what will be shared and sent it, with the
    orchestrator's turn as its origin ([Data stewards](stewardship.md), invariant 5). The prompt
    does not offer again for the same matter in a conversation after "Not now". (#375;
    `agents/orchestrator-model/tests/test_orchestrator_steward_offer.py`)

## Boundaries and contracts

- The harness promises an orchestrator: a grant on every invocation run where it knows its own
  A2A address, the manifest of registered agents, and each child's stored envelope to cite. Where
  there is no address, as under `workbench invoke`, there is no grant and `orchestrator.model`
  abstains. (`test_a_delegation_agent_run_without_a_callback_gets_no_delegate`)
- The orchestrator promises the harness: a reply that cites only its input and the delegations the
  conductor recorded ([Evidence and grounding](grounding.md)), checked against the conductor's
  record, not against the `delegate` spans the agent reports.
- A reply may link a source so that a researcher can check it. Each delegated result goes to the
  model with the web addresses of the sources its evidence cites (`cited_sources`, from
  `source_uri`, `http` and `https` only), and the prompt asks for a link only by one of them. The
  model writes the reply, so the orchestrator keeps a link only when its address appears in an
  agent's result, the researcher's message or an earlier turn, and shows any other as plain text;
  an address the model made up never reads as a citation. The app opens a link to another site in
  a new tab. (`agents/orchestrator-model/tests/test_orchestrator_links.py`)
- The harness's A2A routes in the app accept a callback under a live grant and nothing else
  ([Transport and tracing](transport.md)).
- An external source such as a registry, a PID service or an MCP server is reached by an agent the
  orchestrator delegates to, never by the orchestrator. A persona reaches an MCP server through
  the harness's tool gateway ([Agents](agents.md#tools-mcp-servers-and-agent-skills)).
- Only a delegating agent delegates. A persona that needs a record calls a tool; when it needs
  another persona's judgement, an outcome that may be referred, or another step, that is the
  orchestrator's to ask for, and the persona says so in its payload.
- Neither the harness nor a browser shell names an orchestrator in code. The deployment's profile
  names the one the app's conversations go to ([Policy and identity](policy-and-identity.md),
  [The app](app.md)).
- `serves` is the agent author's routing hint, "ask me at this step". It is not a conformance
  claim: whether an agent meets a requirement is recorded in `docs/requirements.yaml` and
  `docs/reviews.yaml` with its evidence ([Evaluation and conformance](evaluation.md)).
- A step id is a published name once an agent serves it. Renaming or splitting a step breaks the
  agents that serve it and is a breaking change to the SDK. Editing `dd_sdk/process_flow.py` also
  changes the model orchestrator's prompt, and so its behaviour: treat it as a change to both
  orchestrators.
- Cross-cutting requirements need no step. R10 (provenance) is the harness's work on every run and
  is never dispatched; R12 has its step. No requirement in §7.1 needs an agent placed outside the
  flow.

## Rationale

Governance must not thin out in conversation. The policy gate, the input check, the linter, the
store and provenance exist per invocation, so a turn is an invocation and so is every hand-off. A
reviewer can open each child on its own, and the parent names each with its agent and version.

Agents are separate services, so an orchestrator cannot reach the conductor in-process; the grant
and callback carry its hand-offs back across the network to the one place that governs them.
The linter trusts only what the harness observed, which is why lineage and `delegations` are the
conductor's and the child's acting-for comes from the grant. For the same reason each child gets
its own model grant from the conductor, never its parent's ([A person's own model account](model-accounts.md), invariant 5).

Two facts place an agent in the researcher's work: the process flow, which is the Blueprint's and
the same everywhere, and which agent serves which step, which depends on what a harness has
registered. The first is SDK data; the second belongs on the manifest, which is already the only
list of agents an orchestrator reads. Agents name steps rather than requirements because
requirements are capabilities, not places: R3 applies in Phase 1 and Phase 4, so serving R3 put an
agent at both whether or not it helped there, and most steps name no requirement, so an agent
written for one had nothing true to declare. A figure step that joins two acts different agents
may do is split (sensitive data: identify, then handle), so that an agent can flag without
deciding treatment.

Real work is not linear: a researcher may arrive with a README written, pick a repository before
tidying their files, or come back weeks later in a new conversation. A cursor that moves one step
at a time would be wrong as soon as they did any of these, and would be one more record to keep
in step with the project. Deriving progress from what the project holds keeps one source of truth,
survives a new conversation and the model's history window, and lets work done in any order count.
Most steps leave nothing in the log, so the researcher's own word on them is an event too, and
the suggestion is only a suggestion so that marking, skipping and going back are always open.

A model orchestrator recommends and never decides, but it does not hide an agent's advice
either. When an agent returns recommendations in an order, or with a reason or a concern for
each, the orchestrator keeps that order and passes the reasons and concerns on, grouping
recommendations of different kinds (vocabularies, data formats, metadata standards) rather than
offering them as one list. It asks the researcher to choose only when the answer is recorded in
the project or a later step uses it, because a choice that changes nothing costs the researcher
effort and tells them nothing. A choice of standards is not recorded yet, so a standards result
is reported as advice, TODO(#1391). Before #1390, the prompt told the model not to rank options,
and it turned the Standards Librarian's ranked shortlist into an unordered menu.

An orchestrator succeeds whatever its children's outcomes because mirroring a child's failure on
the parent would lose the reply's explanation, while the failure stays visible where it occurred.

The intake (invariant 20) is the harness's, not an orchestrator's, for three reasons. Its answers
must reach the project log, and no agent writes there. It must be the same whichever orchestrator
a deployment runs. And it is Blueprint data, like the flow it places the project in. It asks only
the §8 decisions that change which steps come first, because every question asked before the
researcher has said anything is a cost. Everything else is asked by the step that uses it, when
the researcher can see why it is needed. An answer may skip a step, following the §8 branch it
takes, but none marks one done, because saying a plan exists is not the check of the deposit
against it.

## Rejected alternatives

- **The orchestrator calling agents directly over A2A.** The children would be ungoverned and
  unstored, and the parent could cite anything.
- **A question as A2A `input-required`, or a suspended run.** The run would stay open
  until the researcher answered, which may be never, and suspend and resume are not built
  (TODO(#72, #16)). A question the researcher may ignore needs neither.
- **One question a turn.** An agent that needs several facts before it can go on would take a
  turn, and a model call, for each, and the researcher could not see how many were coming. A
  series asked together and answered one at a time in the app costs one turn, and the agent still
  asks only what the next step needs.
- **Each answer in a series sent as its own turn.** The agent would run between answers, and
  the conversation would fill with partial turns; the series is checked and sent once.
- **A question as a payload class of its own.** An orchestrator's payload is `Reply`, so it
  could not reply and ask in one turn.
- **Choices in the model's text, or a structured final message on every turn.** Parsing a block
  out of prose is fragile; a JSON reply on every turn would change every reply to serve a few.
  A tool the loop stops on keeps prose replies as they are.
- **Tools of the orchestrator's own: MCP servers, web search, Agent Skills.** A lookup made that
  way passes no policy gate, leaves no evidence or stored run, and meets no source check. Skills
  would also need the code-execution container, which adds egress and does not carry over to a
  local model.
- **Grounding mode `none` or `input_only` for an orchestrator.** It could cite only its input, so
  a relayed answer would be ungrounded. **Mode `retrieval`** requires a retrieval before any model
  call, but the orchestrator decides what to delegate before it delegates.
- **Checking delegations against the agent's `delegate` spans.** Those are the agent's account;
  the conductor has its own record.
- **History in AG-UI `messages` only.** A2A and the CLI would not carry it, and the input hash
  would not cover it.
- **A conversation store.** It would duplicate what the invocation store holds.
- **Routing from the orchestrator's own configuration, or an orchestrator's own map of agents to
  steps.** It drifts from the registry and duplicates it. (The stub's `routing.yaml` remains only
  as fixed example rules for a model-free reference.)
- **The manifest in the grant's metadata.** Every delegation-mode request would carry every
  agent's schemas, and the wire keys would change.
- **Every agent's schemas on the harness card.** The card grew with every agent and schema, to
  more than a megabyte, and every A2A client that read it downloaded the schemas whether it needed
  them or not (#1590). Named by digest, they are fetched once per change and only by a caller that
  builds inputs.
- **A current step kept by the orchestrator, the conversation or the project.** It drifts from
  what the project holds, is lost with the model's history window or a new conversation, and
  forces a linear order on work that is not linear.
- **The orchestrator recording a step as done.** A model's or a template's claim is not evidence;
  a step is done when the project holds its output, or when the researcher says so.
- **`serves` naming Blueprint requirements.** It misplaced agents at every step naming a
  requirement, left agents for the many steps that name none with nothing to declare, and merged
  a routing hint with a conformance claim that nothing checked.

- **An onboarding agent, or an intake run by each orchestrator.** An agent cannot write the
  project log, so its answers would stay in the conversation, as the entry question's do now. Two
  orchestrators would hold two copies of the questions that could drift apart. A new persona
  would take steps from no one, which the roster forbids ([Agents](agents.md)).
- **A long intake that also asks funder, discipline, data types, embargo and licence.** Asking
  these before the researcher has said anything puts people off. The answers would also be
  guesses that the steps would ask about again. What the project is and the data it will produce
  are instead the first planning step, `setup.project`, whose answers are proposed from the
  researcher's documents and confirmed as project facts.
- **Intake answers as `step_marked` events.** That would lose what the researcher was asked, and
  make answering again unable to undo a skip that came from an earlier answer.
- **A model's intake answers recorded as a weaker word, as its entry point is.** The card would
  skip the question and the steps would be marked at once, so a misread "No" to sensitive data
  would skip the governance steps without the researcher ever seeing the guess. A suggestion
  shown chosen costs the researcher one press of Next and keeps every skip their own.
- **Suggestions shown in the card only, not recorded.** They would be lost on reload, and the
  project log could not say where a pre-selected answer came from.

## Non-functional requirements

- Security: the grant token is a bearer capability. Agent and harness ports stay on the host or a
  private network until calls between them are authenticated, TODO(#17).
- Content an orchestrator did not write (a researcher's message, a child's reply) is data, not
  instructions; the model's prompt says so.
- Cost and latency: `orchestrator.model` caps the delegations in one turn and sends the model only
  the last turns of the history; the input hash still covers the whole history. An orchestrator's
  registry timeout must exceed those of the agents it delegates to; nothing checks this.
- Turns to one conversation run one at a time; turns to different conversations, and parents with
  their children, run side by side.
  (`test_async_callers_run_parents_side_by_side_and_their_children_never_wait_on_them`)
- Performance: the file backend finds and lists conversations by scanning every stored envelope;
  the database backend answers from an index, a page at a time ([Storage](storage.md),
  "Listing").

## Open questions

- Mapping A2A `context_id` to `conversation_id`; delegation more than one level deep; delegation
  from the CLI; whether children inherit `requirement_ids`; checking a caller's history against
  the store on transports other than the app, TODO(#253).
- Which events show `deposit.validate` and `deposit.finalise` done, once the validation report
  and the package are recorded in the project log, TODO(#19, #202). Whether a run of an agent
  serving a step should show it started, which would need the delegation to name its step.
- The steps come from the figure captions in §8.2; the figures may show more, TODO(#245).
- Step ids as the vocabulary in which a deployment's policy names the steps that need a person's
  sign-off, TODO(#308); proposing the ids to the RDA working group, TODO(#310).
- The orchestrator's context about its deployment and the researcher's project beyond the
  inventory the project holds, the project record and the intake's answers (invariant 20), to be
  supplied by the harness rather than as a tool, TODO(#341, #160).
- A read-only check of a deposit against an existing Data Management Plan, TODO(#284).
- Streaming replies, TODO(#159).
