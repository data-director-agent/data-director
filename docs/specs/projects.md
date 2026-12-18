# Projects

## Intent and scope

A project is the unit of work of the minimum loop: a researcher describes a dataset, agents draft
a metadata record, a README and a data dictionary (R2, R5), a person approves each one, and a
deposit package is built from what was approved ([Deposit](deposit.md)). Every step after the
first works on the same dataset, so the project is a record of its own that outlives any one
conversation. A conversation belongs to exactly one project, and a project may have many. A
conversation is in a project when it is started from that project. One started from no project is
in none, which the app still allows, TODO(#160). The app's shell starts every conversation from a
project, which a researcher creates on purpose from the Projects page ([The app](app.md), rule 27).

A project holds four things:

- an **inventory** of the dataset's files: facts about them, never their content;
- **documentation** a researcher already has, such as a README, a codebook or a data management
  plan, as text;
- **documents** and their **versions**, each version drafted by an agent or edited by a person,
  and the **decision** a person made on it;
- its **members**, who share all of the above.

The harness keeps the project as an append-only log of events, each saying what changed, whom
it acted for and what caused it. The run store is separate and unchanged: conversations are still
derived from it ([Orchestration](orchestration.md)), and the project is not. The log's events and
how they are stored are the harness's format, described in
[`harness/docs/projects.md`](../../harness/docs/projects.md); how each event is read into the
project's PROV-O history is in [Provenance](provenance.md). The inventory command is described
in [`inventory/README.md`](../../inventory/README.md).

Out of scope: research data files, which are never uploaded or read by the platform; actions on
anything outside the project, which no agent performs; a steward's route into a project, which is
an escalation and a deployment role, not membership ([Data stewards](stewardship.md)).

What is built: the project log with its creation (with an optional title), renaming (invariant
20), deletion and restoration (invariants 22 to 25), inventory, repository choice and conversation-start events, and a summary of each project, reached through the
`dd-harness project` command; the conductor taking a run's project from its conversation, giving
an agent the project's facts and recording its draft; document versions and a person's decision on each,
which the app shows and takes at `/projects/{project_id}`; a person's answers to a draft's
questions, taken on the draft's card in the conversation and given to the next draft
([Drafting documents](drafting.md)); the app's list of a person's projects
at `/projects` (`GET /api/projects`), the one created last first and a page at a time, which
leaves out a project the app started for a conversation while it has nothing in it yet, lists one
a person created with **New project** (`POST /api/projects`) from the start, and finds the
person's projects from an index
(docs/specs/storage.md, "Listing"); the
access check `dd_harness.project_access`, which reads each principal's role from the log, and its
use by the conductor before a run in a project and by every route of the app's server under
`/api/projects/{project_id}`; membership, whose events an owner appends to add, re-role and
remove members by principal identifier (`dd_harness.projects.membership`, `dd-harness project
member-add`) and from the project's People tab (`/api/projects/{project_id}/members`); the app
starting each conversation in a project of its own and adding an inventory attached to a turn;
researcher facts a person keeps from their own public ORCID record, given to the project's
agents (invariant 27); the inventory command; and the core
classes `FileInventory`, `InventorySummary` and `Document`. All of the log is kept by `dd_harness.projects`. The rest of this spec is the
intended design, and each part says where it is not built yet.

## Invariants

1. **The project never holds a data file's content.** An inventory entry gives a path relative to
   the dataset's root folder, the size, the SHA-256 digest, the media type and every PRONOM
   identifier matched with how it was found, and for a table its fields, with the summary values
   that passed disclosure control where the data live ([Personal data and disclosure
   control](personal-data.md), #611). An absolute path is refused, since it would say where the
   data live. Enforced by the `FileInventory` schema and
   `inventory/tests/test_inventory.py` (no content, no absolute path).
2. **The log is append-only, and the harness is its only writer.** No event is changed or
   removed, including versions and decisions. The app reads the log and never writes it.
   Appends to one project's log are serialised and each event goes in whole and is durable before
   the call returns; a read of the log never sees part of an append. A checked change runs in an
   exclusive section for its project, so a change in one project never waits on another
   ([Storage](storage.md), invariants 10 and 11). Enforced in part by
   `harness/tests/test_projects.py` and the storage conformance kit. In the file backend the
   section holds within one harness process only (`FileProjectLog.section`); in the PostgreSQL
   backend it holds across processes and hosts (`PostgresProjectLog.section`,
   `harness/tests/test_postgres.py`).
3. **What the store refuses leaves no trace.** An inventory that fails the `FileInventory` class
   schema, or a call on an unknown project, records nothing and keeps no blob
   (`harness/tests/test_projects.py`).
4. **Every event names the principal it acted for and what caused it.** An event caused by a run
   names the run's `invocation_id`, as a draft's `document_version_added` does
   (`harness/tests/test_project_runs.py`); others name the command a person ran or the request.
5. **The latest counts.** The project's inventory is the one added last, whether it was made of one
   folder or of several (`inventory_parts`); its repository is the one
   chosen last; its metadata record is the version of a `metadata_record` document a person
   approved last, and a version proposed or rejected since does not displace it. Earlier ones stay
   in the log (`harness/tests/test_projects.py`, `dd_harness.testing.storage`).
6. **An agent is given project facts and never fetches them.** The conductor puts into an agent's
   input the parts of the project the agent's input class asks for: inventory entries, the text of
   documentation or of a document version with its digest, and the merged requirements. The input
   hash therefore covers what the agent was shown. An agent has no file tool, no access to the
   project store, and refers to a data file by path and digest. An inventory's stored digest is
   already its `dd-input-json-v1` input hash. Today the conductor fills three core classes
   (`dd_harness.project_facts`, `harness/tests/test_project_runs.py`). In a project, a
   `DraftRequest`'s `inventory`, `requirements`, `metadata_record`, `draft_answers` and
   `researchers` are the project's, replacing what the caller sent, and a slot the project has no
   value for is removed. The
   metadata record is given with the version it is, its media type, its schema and its text, so a
   drafter can treat it as supplied ([Drafting documents](drafting.md), invariant 2). Its
   `draft_answers` are the latest answer a person recorded to each question of the project's
   documents of the kind asked for ([Drafting documents](drafting.md), invariant 6). A plain `FileInventory` input is the
   project's inventory when it holds one, so an orchestrator sends an empty one. A `Message`'s
   `project_inventory` says what the project's inventory is (its digest, file count, tool and
   date, its limitations, its files grouped by media type with their PRONOM identifiers, how
   many are tables, when it was added and how many files the one it replaced listed) without its
   files' paths, so an orchestrator knows the researcher has given one and what kinds of files it
   lists, and asks the researcher to confirm them rather than to name them (#1287), and that a
   revision such as files left out in Edit inventory has taken effect; outside a project, or in one
   with no inventory, it is removed, so a caller can
   never claim one. Its `project_entry` and `project_progress` say which entry point the
   researcher chose and which steps of the process flow the log shows started, done or skipped,
   derived on every turn and removed outside a project ([Orchestration](orchestration.md),
   invariant 18). A `DraftRequest`'s `current_version` is the latest version of the project's
   document of that kind drafted or revised last, with its state and the reason for any
   decision on it, so a drafter that names it in `revises` makes that document's next version
   rather than a new document. A caller may name the document with `redraft_document` where the
   project holds more than one of the kind; one that is not the project's, or is of another kind,
   fails the run with problem `revision-refused` before the agent is called, and outside a
   project it is removed (`ProjectStore.current_version`). A `Message`'s `project_researchers` and
   a `DraftRequest`'s `researchers` are the researcher facts the project holds (invariant 27); a
   `Message`'s are removed outside a project, so a caller can never claim them. A `Message`'s and
   a `DraftRequest`'s `project_decisions` are the facts people in the project decided
   (invariant 28), the last decision on each kind and subject, without anyone's words about why;
   what an agent only proposed is never given, and a `Message`'s are removed outside a project.
   A `Message`'s `project_repository` is the repository a researcher chose last, by its name and
   identifier (`chosen_repository_id`: re3data's, or DataCite's for one re3data does not list,
   with `chosen_re3data_id` where it has one), and is removed outside a project and until one is chosen, so a caller can
   never claim one ([Orchestration](orchestration.md), invariant 21). A `Message`'s
   `project_drafts` give the latest version of each drafted document, its state and whether it
   was drafted after the inventory was last added, by the order of the log's events, never its
   text; they are no class of project content, and are removed outside a project and while
   nothing is drafted (`dd_harness.project_drafts`; [Orchestration](orchestration.md), invariant
   22; #1280). A `Message`'s `project_intake` gives the researcher's current answers to the
   intake's questions beside the entry question, with their prompts and the labels chosen, only
   for questions asked from the project's entry point; it is removed outside a project and while
   none is answered (`dd_harness.project_facts.intake_answers`; [Orchestration](orchestration.md),
   invariant 20; #1374). A `DraftRequest`'s `project_documents` are the documents a researcher attached, each with its
   text, replacing what the caller sent. An agent's own input class asks for the same by mixing
   in `GivenProjectDocuments` (`project_documents`), `GivenProjectDecisions`
   (`project_decisions`), `GivenProjectRepository` (`project_repository`) or
   `GivenProjectMetadataRecord` (`project_metadata_draft`, the latest version of the project's
   metadata record whatever its state, and `project_metadata_approved`, the version a person
   approved last, as a `DraftRequest`'s `metadata_record` is; #432) or `GivenProjectPlan`
   (`project_plan_approved`, the version of the project's `dmp` document a person approved last,
   an `ApprovedPlan`) or `GivenProjectInventory` (`project_file_inventory`, the project's
   `FileInventory`, as a `DraftRequest`'s `inventory` is); an agent that reads
   the documents it is given also says so in its card's `reads_attached` ([Agents](agents.md),
   invariant 12): where the accepted schema on the agent's card declares the slot, the
   conductor fills it as it fills a `DraftRequest`'s, by slot name and never by the class's name,
   and outside a project what the caller sent is kept, as for a `DraftRequest`
   (`dd_harness.project_facts.agent_slots`, `harness/tests/test_project_agent_inputs.py`,
   `harness/tests/test_project_repository_given.py`). `advisor.dmp` reads decided facts this way;
   `advisor.repository` mandates each decided required repository and describes the chosen one
   when asked nothing else, `advisor.rights` takes a decided licence as the mandated licence and a
   decision to withhold or generalise as saying the data are sensitive, and `advisor.policy` looks
   up each decided funder's policy. Each takes a person's decision over what its caller wrote
   (each agent's `given.py`). `advisor.dmp` reviews the plan written in the project this way when no
   attached document is marked as the plan (invariant 32). `advisor.ethics` checks the names in the inventory and carries over
   what its personal data detector found, and `advisor.standards`, `advisor.repository` and
   `advisor.storage` take formats, kinds of data and size from it where their caller left them
   out (#1540). `advisor.fairness` gives feedback on the metadata record this way,
   at any point in the work and for no step of its own
   (`harness/tests/test_project_metadata_record_given.py`).
   Filling any other class is not built yet.
7. **The conductor fills `project_id`.** The request and the envelope carry an optional
   `project_id`, which the conductor takes from the conversation and a caller cannot set. A
   conversation started from a project is a `conversation_started` event of its log, so the
   harness can say which project a conversation is in after a restart (`ProjectStore.project_of`,
   `harness/tests/test_projects.py`). A delegated child takes its parent's project from the
   grant. The app may also run an agent in a project it names, in no conversation, as it does to
   revise a document a person asked to change ([Drafting documents](drafting.md), invariant 12):
   it passes the project to the conductor beside the request, never in it, and the conductor
   checks that whom the run acts for may read the project, as for a conversation's. The agent is
   never sent `project_id` (`harness/tests/test_project_runs.py`).
8. **Only `inventory` and `decisions` go to a hosted model by default.** Project content is of
   four classes: `inventory`, `documentation` (uploaded text, and any document version given
   back to an agent), `researcher` (the facts researchers kept from their ORCID records,
   invariant 27) and `decisions` (the facts people decided, invariant 28, which hold structured
   values and never anyone's words). The profile lists the classes that may be given to an agent
   whose card declares a `hosted` model; where it does not say, `inventory` and `decisions` may. The conductor refuses anything
   else before it is sent, with a Problem Details response, and records the refusal. The key is
   `hosted_models` (`dd_harness.policy`). A `DraftRequest`'s inventory, a plain `FileInventory`,
   a `Message`'s `project_inventory` and an agent's own class's `project_file_inventory` are
   `inventory`; a metadata record, the version a
   drafter regenerates, a person's answers, the `project_documents` of a `DraftRequest` or an agent's own class and the `project_metadata_draft`, `project_metadata_approved` and `project_plan_approved` of an agent's own class are
   `documentation`; a `Message`'s `project_researchers` and a `DraftRequest`'s `researchers` are
   `researcher`; the `project_decisions` of any of these, and the `project_repository` of a
   `Message` or an agent's own class, a researcher's choice, are `decisions`; a repository's
   requirements are none of these (`dd_harness.project_facts.given`). The conductor checks after the input
   check: a run it refuses fails with problem `project-content-withheld` and is stored, and the
   agent is not called (`harness/tests/test_project_runs.py`). Researcher facts are the
   exception: they add to what an agent is given and no agent needs them, so where the profile
   keeps `researcher` from an agent the conductor leaves them out of its input, before it is
   hashed, and the run goes ahead, so a conversation with a hosted orchestrator does not stop
   because someone kept facts (`dd_harness.project_facts.leave_out`). A `Message`'s decided facts
   and chosen repository are left out the same way, since an orchestrator drafts nothing, and so are a
   `DraftRequest`'s or an agent's own class's attached documents, from which a drafter only
   suggests answers and a checker only proposes facts, so a run does not stop because someone
   attached notes. What remains is classed again, so a metadata
   record withheld still refuses the run. A `DraftRequest`'s decided facts are not left out: a
   drafter given none would draft as if nothing had been decided, listing a file a person
   excluded, so a profile that keeps `decisions` from a drafter refuses its runs once the project
   holds any. What a caller sends outside a project is not the project's, and the key does not
   apply to it.
9. **Only a `Document` payload of a succeeded run becomes a project document.** When a run that
   belongs to a project succeeds with a `Document` payload, the conductor records it as a new
   version. A run that does not succeed adds no version, whatever it returned. Another payload
   class never becomes a document. The store refuses anything else
   (`ProjectStore.record_draft`, `harness/tests/test_project_documents.py`), and the conductor
   calls it for each such run before storing the run (`harness/tests/test_project_runs.py`).
10. **A document has its own identity; a version is `{document_id, version}`.** The conductor
    mints a `document_id` (UUIDv7) for a `Document` with no `revises`; versions are numbered from
    1 within the document, and every version of a document is of the same `document_kind`. A
    `revises` that names no version of the run's project, or a version of another kind, is
    refused: the run is stored as `failed`, with problem `revision-refused` and no payload, and
    that failed run is the record (`harness/tests/test_project_runs.py`).
11. **A version's state is its own and final once decided.** Every version begins `proposed`; one
    later event may make it `approved` or `rejected`, and then it never changes. A newer version
    leaves an earlier one's state as it was, so the version a person approved stays identifiable.
    A document's current version is its latest; the deposit package takes its latest approved
    version. Enforced by `ProjectStore.decide` (`harness/tests/test_project_documents.py`).
12. **A decision or an edit names exactly what its sender saw.** A decision names the version and
    the SHA-256 of the text shown, and is refused if the version is not the document's latest,
    is already decided, has another digest, or is not in the request's project (409, or 404 for
    a document not in it). An edit names the version it was edited from and the digest of its
    text, and is refused (409) if that is not the latest. So does a request for changes
    (`document_revision_requested`, [Drafting documents](drafting.md), invariant 12), which is
    also refused for a version that only asks questions. A turn names the turn it follows and is
    refused (409) if that is not the conversation's latest turn, or while another turn of it is
    running. Nothing is merged. Each refusal of a decision, an edit or a request for changes is a
    `document_change_refused` event; a request malformed in itself, such as a rejection without
    a reason, records nothing. Recording a refused turn is not built yet, TODO(#390).
13. **A departure from the draft carries a reason.** Rejecting needs a reason; editing and
    approving in one step needs a reason; a plain approval may carry one. A reason is non-empty
    free text of at most 2,000 characters. The harness refuses a decision without a reason it
    requires, and publishes the rule (`review_rules`) so that the app states it rather than
    holding its own.
14. **Edit-then-approve is one request and two events, written together or not at all**: the
    person's version, then the approval of it, appended in one write. The version edited from
    keeps its own state.
15. **No request names who made it.** The decider, the editor, the person who changes membership
    and the principal of each turn are the principal the authentication boundary names
    ([Policy and identity](policy-and-identity.md)), never a field of the request body.
16. **A project always has at least one owner, and only owners decide or manage members.** The
    `project_created` event makes its creator an owner. The harness refuses to remove or demote the
    last owner (`MembershipRefusedError`, `last-owner`). A deployment role never makes anyone a
    member. Membership is events of the log: `member_added` and `member_role_changed` name the
    member (`member_id`, their principal identifier) and the role, and `member_removed` the member;
    `membership.member_roles` is the one fold of them (`Membership.add_member`, `change_role`,
    `remove_member`, `members`; `harness/tests/test_project_membership.py`). The project's support
    team (`support_team_chosen`) and its escalations to a data steward (`escalation_opened`, the
    moves after it, among them `escalation_reassigned` and `escalation_transferred`, and
    `escalation_rerouted` when nobody took one in time) are events of the log
    too, which give no one a role
    ([Data stewards](stewardship.md), invariant 4), as are what a steward does in the project:
    `steward_viewed`, `steward_message`, `project_paused`, `project_resumed`, `gate_cleared`,
    `gate_refused`, and a proposed version marked `acting_as: steward` (invariants 3 and 6).
17. **Access follows the project.** Whatever carries a `project_id` (conversations, runs,
    inventories, documents, decisions) is visible to the project's members and to no one else
    except a data steward whose visibility allows it ([Data stewards](stewardship.md), invariants 2
    and 3; `dd_harness.steward_access`). A non-member is refused with status 404,
    so that a refusal does not reveal whether the project exists; a member attempting an owner's
    action with 403. Enforced by `dd_harness.project_access` (`harness/tests/test_project_access.py`,
    `harness/tests/test_project_runs.py`) and the app's `in_project` route guard
    (`app/tests/test_app.py`, `app/tests/test_projects_routes.py`), over the roles the membership
    events give (invariant 16).
18. **No principal's identifier or name enters an agent's input**, except the researcher facts a
    person chose to keep for the record (invariant 27). A conversation's history marks each
    turn's speaker with a label pseudonymous within the project, such as "Member 1", stable
    across its conversations. Not built yet, TODO(#390). The researcher facts are not a speaker's
    identity: they are what a researcher supplies for the record, as they would type their name
    into a draft, and an agent is not told which of them, if any, it acts for.
19. **Leaving or removal takes effect from that event.** Earlier turns, runs, versions and
    decisions keep their attribution, and a run already going finishes. A removed
    member's earlier events still name them, and the access check reads only the roles that
    stand (`harness/tests/test_project_membership.py`).
20. **The intake's answers are events of the log, and a skip derived from one is the weakest
    word.** The harness writes them through two methods ([Orchestration](orchestration.md),
    invariant 20):
    - `ProjectStore.answer_intake` checks an answer against its question by the rules `answer_problem` applies
      to a turn's answer, with no turn involved.
      An answer to `intake.entry` is an `entry_chosen` event, the same as the phase tracker's. Any
      other answer is an `intake_answered` event, `{question_id, answer_values}`.
    - `ProjectStore.dismiss_intake` writes `intake_dismissed`.

    A third kind of event holds what an orchestrator's model read in the researcher's words: the
    conductor writes each of a succeeded `Reply`'s `intake_suggestions` as an `intake_suggested`
    event, `{question_id, answer_values, because}`, caused by the run, checked against its
    question as an answer is ([Orchestration](orchestration.md), invariant 8): a question beside
    the entry question asked from the project's entry point, one fixed option, never "Not sure".
    It records nothing for an answer equal to the current one, and the latest suggestion for a
    question counts (`ProjectStore.suggest_intake`). A suggestion is not an answer: it marks no
    step and leaves its question unanswered. For a question with no answer, `ProjectStore.intake`
    reads it beside the current answer (`suggested_values`) only so that the card can show it
    chosen. Whether the entry point is the researcher's or a model's is read from the
    `entry_chosen` event's `entry_source`; a model's leaves the entry question to be confirmed
    (TODO(#908)).

    An answer may since have been contradicted (#1698): a suggestion recorded after it with
    other values, or a fact recorded after an answer of "No" whose kind points to "Yes"
    (`dd_sdk.intake.FACT_CONTRADICTS`): a `sensitivity` fact, proposed or decided and not
    rejected, for "No" to sensitive data, and a `required_repository` fact for "No" to a mandated
    repository. The Research Ethics Adviser proposes a sensitivity fact for each field or file it
    flags, so its findings contradict a "No" too. A contradiction is derived on read, never
    stored, and the latest counts (`dd_harness.progress.contradictions`). It marks nothing and
    leaves the skips as they are: the decision points carry it (`contradicted_by`, with what it
    points to, whether from the `conversation` or a `finding`, and the words or reason it rests
    on), so that the journey offers to revisit the answer, and the orchestrator is told
    (`IntakeAnswer.contradicted_by`). The researcher's new answer, the same or another, clears it;
    another answer replaces the skips, as any answer does.

    An answer that fails the check records nothing (rule 3). For each question the latest answer
    counts (rule 5), and an answer recorded after a dismissal opens the intake again. A step's state
    is derived from the log (`dd_harness.progress`), with the strongest source first:
    1. work the log shows;
    2. the researcher's own `step_marked`;
    3. a skip implied by an intake answer.

    So answering again replaces the skips the earlier answer implied. Marking a step open from the tracker
    overrides the intake without changing the answer. A skip also lapses once the log shows the
    answer's premise no longer holds: after "No" to `intake.dmp`, an approved version of a plan
    written in the project (a `dmp` document) leaves `setup.dmp-review` open, so that the plan is
    offered for review; a draft alone does not, and the researcher's own mark still outranks it
    (`dd_harness.progress.REOPENED_BY_DOCUMENT`). `dd_harness.intake.next_question` derives
    which question comes next in the same way, and none is stored; `ProjectStore.intake` reads the
    questions with their current answers for the app's card. Any entry point recorded,
    the researcher's or one a model worked out, places the project and decides which questions
    are asked; only the researcher's answers the entry question, so a model's is asked again for
    them to confirm (TODO(#908); today a model's answers it too). An answer marks
    steps skipped only while the entry point is one its question is asked from. The project
    summary says whether the intake is `pending`, `complete` or `dismissed`.
    (`harness/tests/test_project_intake.py`; `harness/tests/test_progress.py`)
21. **A person's name for a project outranks a model's.** A project's title is the latest given,
    at creation or by a `project_renamed` event, which says whether a person (`researcher`) or an
    orchestrator's model (`model`) gave it; a title given at creation is a person's. A member
    renames a project from its page (`PUT /api/projects/{project_id}/title`, `CONTRIBUTE`). While
    no person has named it, an orchestrator's model may: the conductor tells a `Message` the
    project's title and whether a person gave it (`project_title`,
    `project_title_by_researcher`), and records a succeeded `Reply`'s `new_project_title` as a
    rename caused by the run. Once a person has named the project, the store refuses a model's
    title and records nothing, so the model is no longer offered the tool. A title is one line of
    at most 200 characters, and a blank one is refused (`ProjectStore.rename`,
    `dd_harness.testing.storage`, `harness/tests/test_project_runs.py`,
    `app/tests/test_project_title.py`). The title is neither `inventory` nor `documentation`
    (invariant 8): it is what the researcher typed, or what a model wrote from the conversation it
    was already sent.
22. **Deleting a project is an event, not a removal.** An owner deletes a project by appending
    `project_deleted` and restores it by appending `project_restored`. Each names the principal and
    the cause (invariant 4). No event is changed or removed (invariant 2), and a project is deleted
    when the last of these two events in its log is a deletion (`ProjectStore.delete`, `restore`,
    `dd_harness.projects.deletion`; `dd-harness project delete` and `restore`;
    `DELETE /api/projects/{project_id}`, `POST /api/projects/{project_id}/restore`, both `MANAGE`;
    `dd_harness.testing.storage`, `app/tests/test_project_deletion.py`).
23. **A deleted project is hidden from everyone but its owners.** It leaves every list, and so do
    its conversations, runs, inventories, documents and decisions, which follow the project
    (invariant 17). A non-member, and a member who is not an owner, are refused with status 404,
    so that a refusal does not reveal that the project exists. An owner finds it only under
    "recently deleted", with the date, the person who deleted it and the time left to restore it
    (`project_access.role_of`, `readable_projects`, `deleted_projects`;
    `GET /api/projects/deleted`; `harness/tests/test_project_access.py`,
    `app/tests/test_project_deletion.py`).
24. **A deleted project takes no new work.** Starting or continuing a conversation, adding an
    inventory or documentation, deciding or editing a version, building a package and renaming are
    refused with status 409 until the project is restored. A run already going finishes and is
    recorded, as invariant 19 says of a member who leaves: the store refuses every change to a
    deleted project with `ProjectDeletedError` except recording a run's draft, the conductor
    refuses a new run in one, and the app answers `409` with a `project-deleted` problem
    (`harness/tests/test_project_runs.py`, `app/tests/test_project_deletion.py`).
25. **An owner can restore a project for a period the deployment sets.** The period runs from the
    deletion and is 30 days unless the deployment says otherwise; zero makes a deletion final to
    the app (`DD_PROJECT_RESTORE_DAYS`, whole days; a project's summary gives it as
    `restore_days`). Within it, restoring appends one event and changes nothing else, so the
    project is as it was. After it, the app does not restore the project and does not remove it
    either: nothing in the app removes a project's content, TODO(#156).
26. **Deleting hides and does not erase.** A deleted project's log, blobs and runs stay in the
    record, so deleting one does not meet a person's request for their data to be erased. Nor does
    it recall a package already built or downloaded, or a deposit already made; each holds its own
    copy of the log ([Deposit](deposit.md)). What erasure removes, and what it leaves of the
    provenance that P5 requires, is TODO(#156).
27. **Researcher facts are what a person chose from their own public ORCID record, in ORCID's
    words.** A person signed in with ORCID may read their public record from ORCID's public API
    and keep, in a project, the sections and items they tick: name, other names, biography,
    keywords, country, web pages, other identifiers, and affiliations, works and fundings item by
    item (`dd_harness.orcid`). Nothing is read until they ask, only their own iD is read, and an
    email address is never taken, even a public one (C2). The app sends a choice, never the
    facts: the server reads the record again and keeps only what it holds, so a project never
    holds a fact a person or a model wrote in ORCID's name. At most 50 works, the most recent, are
    offered. The store keeps the chosen `ResearcherRecord` as a `researcher_added` event naming
    the iD, when the record was read and the record's digest, with the record as a blob; a person
    keeps only their own record, keeping again replaces it, and a `researcher_withdrawn` event
    stops it being given to agents (`ProjectStore.add_researcher`, `withdraw_researcher`,
    `researchers`). Like every event, what was kept stays in the log (invariant 2). Every run in
    the project is given the records that stand, whoever it acts for (invariant 6). A member
    keeps and withdraws their own from the project's page (`GET /api/researcher/orcid`,
    `PUT` and `DELETE /api/projects/{project_id}/researchers/me`, `CONTRIBUTE`;
    `GET /api/projects/{project_id}/researchers`, `READ`) (`harness/tests/test_orcid.py`,
    `dd_harness.testing.storage`, `harness/tests/test_project_runs.py`,
    `app/tests/test_researcher_facts.py`).
28. **A fact about a project is what a person decided, never what an agent proposed.** A check
    agent may propose facts in its payload (`ProjectFact`, [Contract](contract.md), invariant
    25): a funder, a repository a funder, journal or institution requires, whether a file is
    deposited (`include`, `exclude`, or `undecided`, which a person must decide before deposit),
    whether a sensitive field or file may be published (`publish` or `generalise`, at a
    precision, `withhold`, or `undecided`), the licence, or a sharing commitment a data
    management plan makes (`sharing_commitment`: the output, where, how openly and under what
    licence, one repository to a commitment, so that a plan naming several for one output gives
    a commitment for each, its subject carrying the repository, with the plan's own words in `commitment_quote` and the digest of the attached
    document's text that holds them in `commitment_document`, both required), or a standard,
    vocabulary, ontology or format chosen for the dataset or one field of its tables (`standard`:
    its name, required, its identifier, its kind and what it is for, #1391), or which attached
    document is the project's Data Management Plan (`data_management_plan`, invariant 32), or
    what data the project collects, produces or reuses (`data_description`: what, required, and
    how, which existing data, in which formats and in what volume, each in the researcher's own
    words; its subject is always `project`, so the last decision is the project's one
    description, #160). An orchestrator proposes a data description from what the researcher said
    in a conversation ([Orchestration](orchestration.md), invariant 8), so that once a person
    confirms it every agent in the project is given it, whichever conversation it runs in, and
    what the researcher said of their data is not lost with the conversation. Also about the
    project as a whole, under the same one subject, are what it is for (`project_summary`), its
    field of study (`field_of_study`) and when it starts and ends (`project_period`, each a year,
    a month or a day). A succeeded run's proposals are
    `fact_proposed` events, one each, caused by the run and naming its agent, from a payload of
    any class (`dd_harness.project_effects`); they are checked before anything is written and
    recorded only once the run's draft is kept, so a run that fails leaves none. A person decides each as a `fact_decided` event:
    `confirmed` takes the proposal as it is, `changed` takes the person's own value for its kind
    and subject, and `rejected` removes it; a person may also state a fact nobody proposed. A
    decision on a proposal the project does not hold (`proposal-not-found`), on one that a later
    proposal or decision on its kind and subject has followed (`proposal-superseded`), so that
    nobody overwrites what someone decided since they looked, or a changed fact of another kind or
    subject (`fact-not-proposed`), is refused and the refusal recorded
    (invariant 12). The fact that stands is the last decision on its kind and subject
    (`ProjectStore.propose_facts`, `decide_fact`, `decisions`, `proposals`), and the conductor
    gives it to every drafter and orchestrator in the project (invariant 6). A member decides
    funders, required repositories and which files go in; whether sensitive data may be
    published, and the licence, have legal consequences, so only an owner decides them. A person
    decides on the project page's **Project facts** panel (`FactsPanel.tsx`), which shows each
    proposal with why it was proposed and lets them confirm, change or reject it, change or remove
    a fact that stands, or state one nobody proposed
    (`GET /api/projects/{project_id}/facts`, `READ`; `POST …/facts/decisions`, `CONTRIBUTE`, or
    `DECIDE` for `sensitivity` and `licence`). A sharing commitment is shown with the plan's words
    and is only proposed, never stated, since it quotes the plan; the Data Management Planner compares only
    those a person decided ([Agents](agents.md)). The Policy Adviser proposes each funder it
    identifies in ROR, with its ROR identifier and its Crossref Funder ID from the same record,
    and never one whose name ROR gives to more than one organisation, which the researcher is
    asked about instead. At "Describe your project" (`setup.project`) the Data Management Planner
    proposes what the project is for, its field and period from what the researcher said, and
    those and a data description from a proposal or award letter they attached, each read from a
    document quoting its passage in `proposed_because`; the step is started once a summary is
    proposed and done once a person decides one (`dd_harness.progress`), and the README that plans
    the documentation and the Data Management Plan place what was decided
    ([Drafting documents](drafting.md)). The Standards Librarian proposes each standard it
    recommends; a person confirms the ones they will use and rejects the others, and only those
    confirmed, or stated by a person, reach the Metadata Librarian, which names the vocabularies
    chosen for the dataset in its question about subjects, and the Documentation Editor, which
    lists every standard chosen in the README's Variables section. The Standards Librarian is
    itself given the decided field of study, description of the data and summary of the project,
    and fills from them only what its input leaves empty, saying which values came from the
    record (#1529) (`dd_harness.testing.storage`,
    `harness/tests/test_project_decisions.py`, `app/tests/test_project_facts.py`,
    `app/web/src/components/project/FactsPanel.test.tsx`).
29. **Deleting a conversation is an event in its project's log, not a removal.** A conversation
    started in a project is deleted by appending `conversation_deleted` and restored by appending
    `conversation_restored`, each naming the conversation, the principal and the cause
    (invariant 4); it is deleted when the last of these two for it is a deletion. A deleted
    conversation leaves every list, its runs with it, and its project's conversation count; it is
    answered as missing (status 404) and takes no new turn. Deleting one already deleted is
    refused with status 409, and a conversation in a deleted project is not changed (invariant
    24). Its turns and runs stay in the run store, which is written once ([Storage](storage.md),
    invariant 2), so deleting does not meet a request for erasure, TODO(#156)
    (`dd_harness.projects.conversations`, `ProjectStore.delete_conversation`,
    `restore_conversation`, `deleted_conversations`; `dd_harness.listing.Readable`,
    `hidden_conversations`; `DELETE /api/conversations/{id}`,
    `POST /api/conversations/{id}/restore`, `GET /api/conversations/deleted`;
    `harness/tests/test_project_conversations.py`, `dd_harness.testing.storage`,
    `app/tests/test_conversation_deletion.py`).
30. **Whoever started a conversation may delete it, and so may an owner.** The person who started
    it may delete and restore it while they may contribute to the project, and an owner may
    delete or restore any of the project's conversations (`MANAGE`). Someone who may read it but
    neither is refused with status 403; someone who may not read it, or may not restore a deleted
    one, with 404, so that a refusal does not reveal it (`project_access.may_delete_conversation`).
31. **A conversation can be restored for the period a project can.** The period is the
    deployment's restore period (invariant 25), from the conversation's deletion. Within it,
    restoring appends one event and changes nothing else, so the conversation is as it was; after
    it, the app neither restores nor removes it, TODO(#156).
32. **A project has at most one Data Management Plan, and which document it is is a person's
    decision.** A plan is a document with its own class, not one more attachment: the plan the
    rest of the process answers to (R8, `governance.dmp`; the repository shortlist; the
    documentation drafts). It is identified as a project fact (invariant 28) of kind
    `data_management_plan`, which names the attached document by the digest of its text
    (`plan_document`). Its subject is always `project`, so the last decision on it is the
    project's one current plan; an earlier plan stays in the log (invariant 2). A person marks a
    document as the plan by stating the fact, on the project's Documents page (**Mark as the Data
    Management Plan**, `PlanMark.tsx`), and removes the mark by rejecting it (**Not the
    plan**); a member may do either (`CONTRIBUTE`). An agent may only propose which document is
    the plan: the Data Management Planner, given no marked plan, proposes the document it read the plan's
    commitments from, for a person to confirm on the **Project facts** panel. A decision naming a
    document the project does not hold is refused and the refusal recorded
    (`documentation-not-found`), and a proposal naming one is left out
    (`dd_harness.projects.facts`). Attached documents have no versions of their own: a revised
    plan is a new attachment, marked as the plan in place of the earlier one. The conductor marks
    the plan where it gives the documents: the project's `DocumentationSummary` of it, and so a
    `Message`'s `project_documentation` and the `project_documents` of a `DraftRequest` or an
    agent's own class, carries `documentation_is_plan`, filled only from the project's decisions
    and never from what a caller sent, and no agent class is named for it
    ([Contract](contract.md), invariant 36; `dd_harness.projects.holdings`). Which agents read the
    plan's text is which read attached documents (invariant 6, an agent card's `reads_attached`),
    under the same `hosted_models` and `attached_documents` rules (invariant 8), so a profile that
    refuses attached documents has no plan to mark. The Data Management Planner reads the marked plan alone,
    and, while none is marked, the plan written in the project as a person approved it last
    (`GivenProjectPlan`, `project_plan_approved`, invariant 6), and every document while there is
    neither. An attached plan does not change the phase tracker: no step is marked by it, and
    `setup.dmp-review` and `post.dmp-update` are not marked by it. A plan written in the project and
    approved shows `setup.dmp-create` done and lifts a "No" answer's skip of `setup.dmp-review`
    (rule 20); it marks the review neither started nor done. When the
    researcher answered "Yes" to `intake.dmp` and no plan is marked, the orchestrator invites them
    to attach their plan, or to mark which attached document it is ([Orchestration](orchestration.md),
    invariant 20). A plan given by its DMP ID, a link or a machine-actionable plan (RDA DMP Common
    Standard) is to become the same fact, TODO(#960); reading a machine-actionable plan is
    TODO(#701). (`dd_harness.testing.plan_storage`, `harness/tests/test_project_agent_inputs.py`,
    `sdk/tests/test_fact_kinds.py`, `agents/advisor-dmp/tests/test_reads_plan.py`,
    `app/web/src/components/project/PlanMark.test.tsx`.)
33. **A step or intake question id, once released, is never deleted or reused.** The log stores
    them (`step_marked`'s `step_id`, `intake_answered`'s `question_id`) and outlives the release
    that wrote it. A step or question taken out of the flow is retired, in
    `dd_sdk.flow_phases.RETIRED_STEPS` or `dd_sdk.intake.RETIRED_QUESTIONS`, with the one that
    replaces it or none; the harness reads every stored id through
    `dd_sdk.process_flow.current_step` and `dd_sdk.intake.current_question`, so a mark or answer
    of a retired id counts for its successor, or not at all, and an id it does not know (written
    by a later release) is left out. `sdk/tests/released_ids.toml` lists every id a release has
    had and only grows. (`sdk/tests/test_released_ids.py`,
    `harness/tests/test_progress_stored_ids.py`.)

## Boundaries and contracts

**The core contract** ([Contract](contract.md)) holds `FileInventory` (with `InventoryPart`), `InventorySummary`, `Document`, `DocumentKind`, `DraftRequest`,
`ResearcherRecord` and the version reference, because the conductor, the app and the package builder must read them
from any agent without knowing the agent. A document's content is always text with a media type;
a metadata record is serialised, and `conforms_to` names the schema it follows. Checking a record
against that schema is validation's work ([Deposit](deposit.md)), not the contract's. What an agent
writes in a document, and which schema it targets, are the agent's. The `project_id` on request and
envelope is in the contract from 0.9.5; the speaker label on a conversation turn is an additive
contract change still to be made, TODO(#390). The events of the project log are the harness's format, not the
contract's.

**The harness** decides and records: it keeps the log, applies the access check, records
versions, decisions, refusals and membership. One check in `dd_harness` answers whether a principal
may take an action in a project; the conductor makes it before an invocation that belongs to a
project, using the invocation's `acting_for`, and the app's server makes it for every read.

**The app** ([The app](app.md)) renders the project and passes a person's request to the harness
with the principal from its authenticator. It shows the state it reads back from the log, never a
state it inferred, and holds no policy. The phase tracker shows where the project is in the
process flow, which the harness derives from the log: the researcher's entry point
(`entry_chosen`, or the one an orchestrator's model worked out from what they said until they
choose one, `entry_source` `model`), their marks on steps (`step_marked`: done, skipped, or open again) and their
intake answers (`intake_answered`, `intake_dismissed`, rule 20) are events of the log, written
through the app's server like a decision ([Orchestration](orchestration.md),
invariant 18). The right panel and status bar are drawn for a project but have no record behind
them yet, TODO(#160). The app works in one project at a
time: each conversation it starts is started in the active project, or in a new one when none is
active ([The app](app.md)). A turn may attach the file `dd-inventory` writes, which the app's server
adds to the conversation's project before the turn runs, acting for the person signed in and
caused by the turn's request; an inventory the store refuses refuses the turn, and nothing runs.
Before it is attached, the researcher sees all of it and may leave out files, folders and
columns; what is left out never reaches the store, and the inventory's limitations count it
without naming it, so the store needs no rule of its own for it.
The researcher may also state, beside the facts the command found, what the command cannot know:
what a file or a column is (`file_description`, `field_description`), what part a file plays
(`file_role`: data, documentation, code or other), and which format a file is where the command
matched several formats, guessed from the name, or matched none (`file_identified_by`
`researcher`). What the command observed (a file's path, size, digest and PRONOM matches, a
column's name and type) is never edited, so a digest always describes the bytes it was made from.
What the researcher states is shown to agents and hosted models as the rest of the inventory is.
Editing is one model in `@data-director/inventory` (`edit`, `applyEdits`), the same before an
inventory is attached and when a project's inventory is revised.

A revision is a whole new `inventory_added` event: the project's latest inventory is the one it
holds, and the earlier ones stay in the log. When the project already holds one, the store
records the digest it replaces as `revises`, which no caller can give. A researcher may revise
the inventory the project holds, or update it with a new scan, onto which what they stated is
carried by path (`carryOver`); a format they chose carries over only to a file whose digest is
unchanged. What was left out of the earlier inventory cannot carry over, since it was never kept:
a new scan lists it again, the editor marks every file new in the scan, and the researcher
leaves it out again.

**An inventory of several folders.** A dataset is not always under one folder on one machine:
part may be on a lab server, part on an instrument's computer, part with a colleague. The
project still holds one inventory, made of **parts** (`inventory_parts`): each part is one scan
of one folder, mounted at a folder name (`part_folder`), with its own tool, version, time and
limitations. Every file's path begins with its part's folder, no folder is another's or lies
inside another's, and the store refuses an inventory that breaks either rule
(`inventory_part_problems`), recording nothing. An inventory without parts is one scan of one
folder, as every inventory was before parts. The top-level `inventory_made_at`, `inventory_tool`
and `inventory_tool_version` are the latest part's, and `inventory_limitations` holds those that
concern no one part (such as how much a folder left out whole held), then every part's, each
after `In <folder>: `, so a reader that knows nothing of parts reads the inventory as before.
What a researcher leaves out of a part is counted with that part, so the count stays when another
folder is updated.

A researcher **updates** a folder by scanning it again, which replaces that part whole and keeps
the others as they were, or **adds** a folder with a scan of a folder the inventory does not
have. Either is a whole new inventory, with `revises`, carried over as above; only the scanned
part's files can be new, changed or gone. A part is never merged file by file. The first time a
folder is added to an inventory without parts, the researcher names the folder it already has,
and its paths, and what they stated about them, move under that name. `dd-inventory` given
several folders makes an inventory of one part per folder. Replacing the whole inventory with
another remains possible.
A project's members, and the facts each kept from ORCID, are on its People tab (`GET`, `POST`, `PATCH` and `DELETE
/api/projects/{project_id}/members`, `app/tests/test_project_members.py`), which offers only what
the server says the person may do ([The app](app.md), rule 32). A turn refused as stale keeps what
the person typed and reads the conversation again, whether refused before its stream opens or in
it (`RUN_ERROR` with `code: turn-conflict`). Keeping what a person typed when a document edit is
refused as stale is not built yet: the reader shows the new version and the edit is lost.

**The inventory command** `dd-inventory` is a workspace member of its own that depends on no other
member, not even the contract ([System and boundaries](system.md)); its tests check its output
against the `FileInventory` schema. It runs where the data live. An app installed on the
researcher's own machine may run the same code on a folder, read only and only under folders the
deployment lists; the shared deployment lists none. The list is `DD_INVENTORY_FOLDERS`, absolute
paths separated by the system's path separator, and an app given it that listens beyond loopback
does not start (`dd_app.folder_scan`). The researcher opens a listed folder and steps into its
subfolders, which are named and never their files; a path that resolves outside the folder, through
`..` or a link, is refused, and the command follows no link within it. Describing records nothing:
the inventory goes through the researcher's check, as every route to one does
(`app/tests/test_folder_scan.py`). The app's **Describe a folder…** is a
scanner in the browser that sends only the inventory ([The app](app.md)): it is the same code run
under Pyodide, and its inventory's `inventory_tool_version` carries a local version label naming
the runtime, such as `0.1.0a4+pyodide.314.0.8`, while the command's has none. It is offered where
the deployment serves its bundle, as the release image and the VM deploy do.

**Documentation** may be added as text, within a size limit and from a list of media types. A
person may add one outside a conversation too, with `POST /api/projects/{id}/documentation`
([The app](app.md)): it is checked, held and kept as a turn's is, by the same code, and refused
under a profile that refuses attached documents. A
turn of the app may attach one document, plain text or Markdown of at most 256 KB under a file
name with no folder, which the store keeps as a `documentation_added` event naming its name,
media type, size and the SHA-256 of its UTF-8 text, under which the text is kept as a blob
(`ProjectStore.add_documentation`). A turn may instead attach a Word document (`.docx`) or a
PDF with a text layer, of at most 1 MB (`SOURCE_MAX_BYTES`, what a request through the
deployment's proxy carries once encoded): the store reads its text inside the deployment
(`dd_harness.projects.extract`, with `pypdf` and `python-docx`) and keeps it as a document under
the same limits, with the file as a blob beside it. A Word document's text is Markdown, which keeps
its title, headings, bulleted and numbered lists and tables in the document's own words, with no
emphasis added, so that a quotation from it is found in it; a PDF's is plain text
(`extracted_media_type`). The event names the file's
media type, size and SHA-256 too, the document's `DocumentationSummary` gives
`documentation_source_media_type`, and `ProjectStore.documentation_source` returns the file
(`ProjectStore.add_document_file`, `harness/tests/test_document_files.py`). A document's stored
text, and so its digest, never changes: one kept before Word documents were read as Markdown stays
plain text, and `GET /api/projects/{id}/documentation/{digest}?preview` reads its file again as
Markdown for a person to read, keeping nothing. The project page's **Documents** tab lists the
documents attached to the project beside those agents drafted, and opens each in a reader with
that preview, the stored text agents read, and the original file to download
(`AttachedReader.tsx`). An encrypted or
damaged file, a scanned PDF with no text layer (no text is recognised in images) and one whose
text is blank or too long are refused. The text read from a file is `documentation`, so
`hosted_models` decides whether it reaches a hosted model, as for one attached as text. The
Policy Adviser cites an attached policy or award letter it reads as evidence of its own, by its
SHA-256 (`agents/advisor-policy/`, `attached.py`); citing one in the other agents is TODO(#1181), and recording its reading as an agent
action TODO(#1182). A document the store refuses leaves no trace, and a turn
that attaches an inventory too adds neither when either is refused. A `Message`'s
`project_documentation` lists each document the project holds by name, digest, media type, size
and when it was added, without its text, so that an orchestrator knows it is there; outside a
project, or in one that holds none, it is removed, so a caller can never claim one. The
document a person marked as the project's Data Management Plan carries `documentation_is_plan`
there and wherever documents are given (invariant 32). The list
holds no text, so it is neither `inventory` nor `documentation`, and a hosted orchestrator is
given it under the default `hosted_models`. A `DraftRequest`'s `project_documents` give each
document with its text, so that a drafter's model may suggest answers to the draft's questions
from it ([Drafting documents](drafting.md)). The text is `documentation`; where the profile
keeps that class from a drafter's hosted model, the documents are left out and the draft still
runs, as researcher facts are, while a metadata record, version or answers withheld still refuse
it (`harness/tests/test_project_runs.py`, `dd_harness.testing.storage`). The app cannot tell
documentation from data, so the attach form and the user guide state the rule, and the app
checks the text for possible personal data and secrets first, holding a document until the
researcher confirms what was found ([Personal data and disclosure control](personal-data.md),
#473). A profile may refuse attached documents altogether with `attached_documents: refused` (the
default is `allowed`; [Policy and identity](policy-and-identity.md)). Then a way in refuses a
request that attaches one before keeping anything (`dd_harness.policy.check_attached_document`),
the app's agent directory says so and the shell takes only an inventory, and the conductor gives no
agent any document the project already holds: neither a `Message`'s `project_documentation` nor a
`DraftRequest`'s `project_documents` (`harness/tests/test_project_runs.py`,
`app/tests/test_project_materials.py`).

**Agents** propose; they do not write. The only proposed change is a document version, returned as
a `Document` payload; a check agent's proposed facts (invariant 28) are about the project, not a
change to anything, and become facts only when a person decides them. No agent writes anywhere or holds credentials to. A general proposed action
for a change outside the project waits for the first agent that needs one, TODO(#72). A drafted
version may also carry questions to the researcher, which the log keeps with the version. A
person's answers are project log events that the conductor puts into the next `DraftRequest`
([Drafting documents](drafting.md)).

**Runs and decisions are separate.** A drafting run ends `succeeded` with a proposed version, so no
run waits for a person. A decision acts on the project, is not an invocation of an agent and
resumes nothing. Regenerating a rejected document is a new run, given the version and the
decision on it, reason included, and naming that version in `revises`. The input is the core
`DraftRequest`, whose `current_version` holds the version, its state and the reason. The policy gate's
`referred(policy_requires_approval)` is unchanged: approving such a run and resuming it is
TODO(#16, #72).

**Roles.** A project has two roles, separate from deployment roles ([Data stewards](stewardship.md)):

| A person may | member | owner |
|---|---|---|
| read the project, start a conversation in it, add a turn to any of its conversations | yes | yes |
| add an inventory or documentation; edit a document as a new proposed version | yes | yes |
| leave the project | yes | unless the last owner |
| approve or reject a document version | no | yes |
| add or remove a member, or change a role | no | yes |
| delete the project, or restore a deleted one | no | yes |

A member is added by the principal identifier they sign in with (an ORCID iD for ORCID sign-in);
they need not have signed in before. No name is kept for a member, only the identifier. The
People tab names a member by the name they kept from their ORCID record (invariant 27), or else
by the name on their public ORCID record, read from ORCID's public API for the page and held in
the app's memory for at most an hour (`dd_harness.orcid_names`); it is never written to the log
and never given to an agent (invariant 18). A member whose name is private, or whom ORCID does
not answer for in time, is shown by their identifier. Records kept by people no longer members
are listed apart, since agents are still given them. Whether removing a member should withdraw
their record is TODO(#1405). Any
member may leave, by removing themselves (`project_access.may_remove_member`). Whether an added person must accept first, and how they are
told, are TODO(#388, #378). Each turn of a shared conversation acts for the member who sent it,
and a delegated child for that turn's principal. A run outside any project belongs to the
principal it acted for alone ([App](app.md), rule 24).

**Deletion and retention.** Deleting and restoring are the `MANAGE` action, an owner's alone
(`dd_harness.project_access`). The app asks the owner to type the project's name before it deletes,
and says what stays behind: the record is kept, a package already built is not recalled, and the
project can be restored until a date it names. The confirmation is there because the loss of access
is immediate (C13 blocks an irreversible action without one; this one is reversible for the period,
and the confirmation guards the owner's own mistakes and not only the agents'). A deployment sets
the restore period; it does not set how long the record itself is kept. That decision is the
hosting institution's, and needs the advice of its data protection officer, TODO(#156).

A member may withdraw documentation they added, before any version of it is decided; a decided
version is final (invariant 11). Withdrawing is an event, as deleting is. Not built yet,
TODO(#156).

**Audit.** The project log is the audit trail of the project: versions name the run that drafted
them (whose grounding, evidence and trace are in the run store) or the person who edited them;
decisions name the decider, the digest and the reason; membership events are the record of who
could see the project. Reading by a member is not recorded separately; reading by a steward is, as
`steward_viewed` ([Data stewards](stewardship.md), invariant 3). The grounding linter checks agent-drafted versions only; a person's edit carries no
grounding, and the record names the person instead ([Evidence and grounding](grounding.md)). The
disclosure of generative AI in a project's approved documents is read from this log and the run
store, and writes to neither ([Disclosure](disclosure.md)).

## Rationale

- **Data stay where they are.** The loop needs facts about the files (names, sizes, formats,
  fields), not their bytes. A copy on a shared service would be one more place to govern, retain
  and delete under sovereignty and privacy duties (C4, P10, C2). The inventory's digests let the
  files deposited later be shown to be the files described.
- **Facts go into the input**, so the input hash covers what the agent saw, the A2A message stays a
  single data part, and the profile can decide what leaves the deployment (C12).
- **State per version, not per document**, so a newer draft never hides which text a person
  approved.
- **Only the latest version can be decided or edited**, so a stale screen cannot approve or
  overwrite text a newer version has replaced.
- **A reason only where the person departs from the draft.** A reason demanded on every routine
  approval becomes a reflex, the approval fatigue `docs/ui/best-practices.md` warns about. Whether
  some approvals need one by risk is TODO(#72); a list of reasons to choose from is TODO(#73).
- **Human oversight of drafts** (P4, C13, C15): agents draft and suggest; a person decides what
  goes into the package, and every document in it names who approved it and when.
- **Shared projects**, because research data are rarely managed by one person, and colleagues must
  see the same inventory, documents, decisions and conversations.
- **One inventory per project, made of parts.** A project builds one deposit package, so it needs
  one account of its files: one set of paths for agents, one input hash for what they saw, and
  one list to check the package's limits against. The data, though, are often in more than one
  place and the inventory command runs only where they are, so a scan of each folder is a part
  of the one inventory, updated on its own by whoever holds that folder.
- **Deleting as an event.** The log stays the audit trail and invariant 2 stays true. A mistaken
  deletion is recoverable, and no second store holds what a deletion hid. Hiding is what the app
  can promise today; erasing is a different promise that waits on the rules for provenance and
  personal data (TODO(#156)).
- **A conversation deleted in its project's log** (invariants 29 to 31), because a conversation
  has no store of its own and its runs are written once: the project's log is where a change
  about a conversation can be recorded, and in a deployment that keeps projects every
  conversation is in one. Its starter may delete it, since it is their work, and an owner may,
  since an owner may already hide the whole project; it is restorable for the same period, so
  the dialog asks only for a confirmation, not for its name to be typed.
- **Researcher facts from ORCID, chosen item by item** (invariant 27), because creators,
  affiliations, subjects and funding are what a researcher is asked for most and has often
  recorded already (`docs/ui/best-practices.md`: reduce metadata burden visibly). A person
  ticks what to keep, rather than everything being taken at sign-in, so that what agents and any
  hosted model see is their decision, and keeping ORCID's own words means a draft's creator is
  the one ORCID vouches for. They are kept in the project, not with the person, because a
  project's record is already kept, audited and shared, and holding personal data about users
  beyond a project waits for a retention policy, TODO(#156).

## Rejected alternatives

- **Uploading the research data**, or reading a folder in place on the shared deployment. Either
  makes the deployment a store of research data, bound by every duty for that data, or mounts
  researchers' storage on a machine others use.
- **A project that is a conversation, or derived from the run store.** What a researcher said would
  be lost when they started a new conversation (TODO(#160)), and every change, such as adding an
  inventory, would have to be an agent invocation for nothing gained.
- **A mixin that each agent's payload class includes.** The harness would have to know every
  agent's class to find the text.
- **Several independent inventories in a project.** Every agent, check and package would have to
  ask which one, or combine them, and none would be the project's account of its files. Data in
  more than one place are parts of one inventory instead.
- **Merging a new scan into the inventory file by file.** A scan of part of the data cannot tell
  a file that is gone from one that was not scanned. A part is replaced whole, so a file missing
  from its folder's new scan is gone.
- **One document of each kind per project.** It cannot hold a README for each folder, and the kind
  would stand in for an identity.
- **A metadata record as a JSON object in the payload.** One class would have two shapes of
  content, and the schema would still be checked by validation.
- **A person adding a draft to the project by hand**, or the app recording decisions or
  membership. The record would miss drafts a person was shown and did not add, and the app would
  hold policy.
- **Editing a document in place, or deciding without naming the text.** A decision must stay tied
  to the text the person saw.
- **A drafting run that suspends until a person decides.** Runs would stay open for days, and the
  run's outcome would duplicate the version's state.
- **A general proposed-action class now.** It adds a core class with one use that `Document`
  already covers. `ProjectFact` is not one: it proposes no action outside the project, only what
  a person may confirm about it.
- **Passing one agent's result to the next as it came.** A model, or an orchestrator's code, would
  carry what a check found into the next agent's input, so the funder, an exclusion or a location
  to withhold would reach a drafter only when that turn remembered it, and without a person
  having confirmed it. A decided fact is in the log, and every later run is given it.
- **Merging concurrent edits.** A merged text is a version nobody wrote or saw.
- **Conversations only their starter may continue, or private conversations with a shared record.**
  A team's work would split into private threads, and what was said would be lost to colleagues.
- **Ownership derived from the runs' `acting_for`.** It cannot name a member who has not run
  anything yet, or remove one.
- **Names or identifiers in the conversation history.** An agent would be told whom it acts for,
  and names would go to hosted models with every turn.
- **Keeping a member's name in `member_added`.** It would be personal data in the log that goes
  stale when the person changes it at ORCID, and erasing it waits for TODO(#156). A name read for
  the page and held briefly in memory shows the current one and keeps nothing.
- **Reading the ORCID record at sign-in, or asking for a wider scope.** Every agent would be given
  facts nobody chose to share, and the sign-in would ask for more than it needs. The public API
  needs no scope and returns only what the holder made public.
- **Letting the app send the facts to keep.** A person, or a page, could then keep facts in
  ORCID's name that ORCID does not hold.
- **Membership set in the deployment's profile.** Who works on a research project is the
  researchers' choice, and a profile changes by review. Whether a profile may limit sharing is
  TODO(#388).
- **Removing a project's rows when it is deleted.** The log would no longer show who could see the
  project or who decided what, and P5 and the audit trail above would fail before the rules for
  erasure exist.
- **An "archived" state beside deleted.** It would hide a project in the same way and differ only
  in the word. Revisit it if researchers want to retire a project without a restore deadline.
- **A model's intake suggestion as an `intake_answered` event with a source**, as `entry_chosen`
  carries one. Every reader of `intake_answered` would have to remember that one source marks
  no step; an event of its own cannot be mistaken for an answer.

## Non-functional requirements

- **Privacy.** File and field names, a project's title, uploaded documentation and a person's
  edits may identify people. Limiting what goes to a hosted model limits what leaves; it does not show that nothing
  personal did. Detecting personal data where the inventory is made, and disclosure control for
  any summary value it carries, are [Personal data and disclosure control](personal-data.md);
  personal data in conversation text is TODO(#40). The tool never anonymises (C2).
  No email address is asked for or held for a member. Showing members' names sends each member's
  iD to ORCID's public API. Researcher facts are public, but
  personal: they go to a hosted model only where the profile lists `researcher` (invariant 8),
  and withdrawing them stops them being given but does not erase them from the log, TODO(#156). Members see each other's words and work,
  each turn with its sender's name, and the People tab and the user guide
  ([Working on a project with others](../guide/user-guide/members.md)) say so where a member is
  added.
- **Disclosure.** A refusal to a non-member does not reveal whether a project exists, and a
  deleted project is refused to anyone but an owner in the same way (invariant 23).
- **Durability.** An event is flushed to disk before the call returns, and a blob is written aside
  and moved into place, so a reader never sees half of one.
- **Sovereignty.** The project store lives under a directory the operator names and has no default
  ([System and boundaries](system.md)).

## Open questions

- How long a project and its conversations are kept once nobody can restore them, TODO(#156).
- What erasing a project, a conversation or a version removes, and how provenance survives it,
  TODO(#156).
- What a former member may have erased from a project, TODO(#156).
