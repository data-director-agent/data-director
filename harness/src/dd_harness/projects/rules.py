"""What every area of the project rules shares: the log they are written over, how a change
enters a project's exclusive section, the event every change appends, and why a change is refused
(docs/specs/projects.md, docs/specs/storage.md).

There is one log and one fold (`dd_harness.projects.fold`). Each area of the rules
(`dd_harness.projects`) is a `ProjectRules` over the same log, so an area can be built alone over a
`ProjectLog`, and `Projects` is all of them together.

An event is never changed or removed. Each names whom it acted for and what caused it: the run
or request, or the command a person ran.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from dd_harness.progress import (
    ENTRY_CHOSEN,
    INTAKE_ANSWERED,
    INTAKE_DISMISSED,
    INTAKE_SUGGESTED,
    STEP_MARKED,
)
from dd_harness.project_errors import ChangeRefusedError as ChangeRefusedError
from dd_harness.project_errors import ConversationDeletedError as ConversationDeletedError
from dd_harness.project_errors import EscalationRefusal as EscalationRefusal
from dd_harness.project_errors import EscalationRefusedError as EscalationRefusedError
from dd_harness.project_errors import MembershipRefusal as MembershipRefusal
from dd_harness.project_errors import MembershipRefusedError as MembershipRefusedError
from dd_harness.project_errors import ProjectDeletedError as ProjectDeletedError
from dd_harness.project_errors import ProjectError as ProjectError
from dd_harness.project_errors import Refusal as Refusal
from dd_harness.project_errors import Refused as Refused
from dd_harness.project_errors import RestoreRefusedError as RestoreRefusedError
from dd_harness.project_errors import StewardRefusal as StewardRefusal
from dd_harness.project_errors import StewardRefusedError as StewardRefusedError
from dd_harness.project_errors import UnknownConversationError as UnknownConversationError
from dd_harness.project_errors import UnknownProjectError as UnknownProjectError
from dd_sdk.contract.models import UUID7_PATTERN, Principal, new_invocation_id, now

if TYPE_CHECKING:
    from dd_harness.storage import ProjectLog, ProjectSection

PROJECT_CREATED = "project_created"
PROJECT_RENAMED = "project_renamed"
PROJECT_DELETED = "project_deleted"
PROJECT_RESTORED = "project_restored"
CONVERSATION_STARTED = "conversation_started"
CONVERSATION_DELETED = "conversation_deleted"
CONVERSATION_RESTORED = "conversation_restored"
INVENTORY_ADDED = "inventory_added"
DOCUMENTATION_ADDED = "documentation_added"
RESEARCHER_ADDED = "researcher_added"
RESEARCHER_WITHDRAWN = "researcher_withdrawn"
MEMBER_ADDED = "member_added"
MEMBER_ROLE_CHANGED = "member_role_changed"
MEMBER_REMOVED = "member_removed"
REPOSITORY_CHOSEN = "repository_chosen"
DOCUMENT_VERSION_ADDED = "document_version_added"
DOCUMENT_VERSION_DECIDED = "document_version_decided"
DOCUMENT_CHANGE_REFUSED = "document_change_refused"
DOCUMENT_QUESTION_ANSWERED = "document_question_answered"
DOCUMENT_REVISION_REQUESTED = "document_revision_requested"
FACT_PROPOSED = "fact_proposed"
FACT_DECIDED = "fact_decided"
PROJECT_VALIDATED = "project_validated"
PACKAGE_BUILT = "package_built"
DEPOSIT_ITEM_DECIDED = "deposit_item_decided"
DEPOSIT_CHECKS_CONFIRMED = "deposit_checks_confirmed"
DEPOSIT_APPROVED = "deposit_approved"
DEPOSIT_RECORDED = "deposit_recorded"
DEPOSIT_FAILED = "deposit_failed"
# A project's support team, and its escalations to a data steward (docs/specs/stewardship.md,
# invariant 4; dd_harness.projects.escalations).
SUPPORT_TEAM_CHOSEN = "support_team_chosen"
ESCALATION_OPENED = "escalation_opened"
ESCALATION_TAKEN = "escalation_taken"
ESCALATION_RELEASED = "escalation_released"
ESCALATION_WAITING = "escalation_waiting"
ESCALATION_REPLIED = "escalation_replied"
ESCALATION_RESOLVED = "escalation_resolved"
ESCALATION_HANDED_BACK = "escalation_handed_back"
ESCALATION_WITHDRAWN = "escalation_withdrawn"
ESCALATION_REOPENED = "escalation_reopened"
# Sent to its team again because nobody took it in time (docs/specs/stewardship.md, invariant 13).
ESCALATION_REROUTED = "escalation_rerouted"
# Passed by a steward to a colleague in the same team, or to another team
# (docs/specs/stewardship.md, invariant 4; docs/ui/steward-escalation-flows.md, Flow G).
ESCALATION_REASSIGNED = "escalation_reassigned"
ESCALATION_TRANSFERRED = "escalation_transferred"
# What a data steward does in a project they reach as its steward (docs/specs/stewardship.md,
# invariants 3, 6 to 8; dd_harness.projects.stewarding).
STEWARD_VIEWED = "steward_viewed"
STEWARD_MESSAGE = "steward_message"
PROJECT_PAUSED = "project_paused"
PROJECT_RESUMED = "project_resumed"
GATE_CLEARED = "gate_cleared"
GATE_REFUSED = "gate_refused"
PROJECT_ID = re.compile(UUID7_PATTERN)
# Members every event has, which what an event carries never replaces.
ENVELOPE_KEYS = frozenset({"event", "event_id", "project_id", "at", "acted_for", "caused_by"})
DIGEST = re.compile(r"[0-9a-f]{64}")
# How long an owner may restore a deleted project, unless the deployment says otherwise
# (docs/specs/projects.md, invariant 25). Zero makes a deletion final to the app.
DEFAULT_RESTORE_PERIOD: Final = timedelta(days=30)


def deletion(events: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The `project_deleted` event that stands, or None if the project is not deleted: a project
    is deleted when the last of its deletions and restorations is a deletion
    (docs/specs/projects.md, invariant 22)."""
    found: Mapping[str, Any] | None = None
    for event in events:
        if event["event"] == PROJECT_DELETED:
            found = event
        elif event["event"] == PROJECT_RESTORED:
            found = None
    return found


class ProjectRules:
    """The base of every area of the project rules: a `ProjectLog` (`dd_harness.storage`,
    docs/specs/storage.md) that stores and reads, and how a change reads and appends to it. The
    log decides nothing; the areas built on this decide whether a change is allowed."""

    def __init__(
        self, log: ProjectLog, *, restore_period: timedelta = DEFAULT_RESTORE_PERIOD
    ) -> None:
        if restore_period < timedelta(0):
            raise ValueError("a restore period is not negative")
        self.log = log
        self.restore_period = restore_period
        # The agents the deployment enables, by their manifest entries, so that the step suggested
        # is one an agent serves (#1377); the app sets it from its conductor, and none by default.
        self.serving: Callable[[], Sequence[Mapping[str, Any]]] = tuple

    def exists(self, project_id: str) -> bool:
        return bool(PROJECT_ID.fullmatch(project_id)) and self.log.exists(project_id)

    def events(self, project_id: str) -> list[dict[str, Any]]:
        """Every event of the project, oldest first. Raises `UnknownProjectError` for an unknown
        one, as the log raises `KeyError` for it (`ProjectLog`, guarantee 5), so that a read is
        one query, with no `exists` before it."""
        try:
            return self.log.events(project_id)
        except KeyError:
            raise UnknownProjectError(f"no project {project_id!r}") from None

    def _latest(self, project_id: str, kind: str) -> dict[str, Any] | None:
        """The blob the last event of `kind` kept, or None if there is no such event."""
        found = [e for e in self.events(project_id) if e["event"] == kind]
        if not found:
            return None
        data: dict[str, Any] = json.loads(self._blob(project_id, found[-1]["digest"]))
        return data

    @contextmanager
    def _section(self, project_id: str, *, allow_deleted: bool = False) -> Iterator[ProjectSection]:
        """The project's exclusive section in the log. Raises `UnknownProjectError`, and
        `ProjectDeletedError` for a deleted project unless `allow_deleted`: a deleted project
        takes no new work (docs/specs/projects.md, invariant 24)."""
        self._require(project_id)
        with self.log.section(project_id) as section:
            if not allow_deleted and deletion(section.events()) is not None:
                raise ProjectDeletedError(f"project {project_id} is deleted")
            yield section

    def _deleted(self, events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
        """When the project was deleted, by whom, and until when it may be restored, or None."""
        event = deletion(events)
        return None if event is None else self._deletion_summary(event)

    def _deletion_summary(self, event: Mapping[str, Any]) -> dict[str, Any]:
        """When a deletion event was appended, by whom, and until when it may be undone."""
        until = datetime.fromisoformat(event["at"]) + self.restore_period
        return {
            "at": event["at"],
            "by": event["acted_for"],
            "restorable_until": until.isoformat(),
        }

    def _restorable(self, deleted: Mapping[str, Any]) -> bool:
        return self.restore_period > timedelta(0) and now() <= datetime.fromisoformat(
            deleted["restorable_until"]
        )

    def _checked[T](
        self,
        project_id: str,
        acted_for: Principal,
        caused_by: str,
        change: Callable[[ProjectSection], T | Refused],
    ) -> T:
        """Run `change` in the project's exclusive section (docs/specs/storage.md, invariant
        10). If it returns a refusal, its `document_change_refused` event is appended in the
        section, and `ChangeRefusedError` is raised once the section has ended, so the refusal
        is kept whether or not a backend undoes a section that raises (invariant 11). A
        `ProjectError` that `change` raises records nothing."""
        with self._section(project_id) as section:
            result = change(section)
            if isinstance(result, Refused):
                section.append(
                    [
                        self._event(
                            project_id,
                            DOCUMENT_CHANGE_REFUSED,
                            acted_for,
                            caused_by,
                            {**result.named, "refusal": result.refusal.value},
                        )
                    ]
                )
        if isinstance(result, Refused):
            raise ChangeRefusedError(result.refusal, result.detail)
        return result

    def _require(self, project_id: str) -> None:
        if not self.exists(project_id):
            raise UnknownProjectError(f"no project {project_id!r}")

    def _keep_blob(self, project_id: str, digest: str, content: bytes) -> None:
        self.log.keep_blob(project_id, digest, content)

    def _blob(self, project_id: str, digest: str) -> bytes:
        """Content an event of the project names. The log keeps it before the event is appended,
        so a missing blob is a damaged store, not a refusal."""
        content = self.log.blob(project_id, digest)
        if content is None:
            raise LookupError(f"project {project_id} keeps no content {digest}")
        return content

    def _append(
        self,
        project_id: str,
        kind: str,
        acted_for: Principal,
        caused_by: str,
        detail: dict[str, Any],
    ) -> None:
        """Append one event that no rule checks against the log, in its own section."""
        with self._section(project_id) as section:
            section.append([self._event(project_id, kind, acted_for, caused_by, detail)])

    @staticmethod
    def _event(
        project_id: str, kind: str, acted_for: Principal, caused_by: str, detail: dict[str, Any]
    ) -> dict[str, Any]:
        if kind not in EVENT_TYPES:
            raise ValueError(f"{kind!r} is not an event type of the project log (EVENT_TYPES)")
        return {
            "event": kind,
            "event_id": new_invocation_id(),
            "project_id": project_id,
            "at": now().isoformat(),
            "acted_for": acted_for.model_dump(mode="json", exclude_none=True),
            "caused_by": caused_by,
            **detail,
        }


# Every event type the project log can hold. A type written that is not here is a programmer's
# error, and a type here needs a mapping in the provenance graph (docs/specs/provenance.md,
# invariant 2; dd_harness.provenance_graph).
EVENT_TYPES: Final = frozenset(
    {
        PROJECT_CREATED,
        PROJECT_RENAMED,
        PROJECT_DELETED,
        PROJECT_RESTORED,
        CONVERSATION_STARTED,
        CONVERSATION_DELETED,
        CONVERSATION_RESTORED,
        INVENTORY_ADDED,
        DOCUMENTATION_ADDED,
        RESEARCHER_ADDED,
        RESEARCHER_WITHDRAWN,
        MEMBER_ADDED,
        MEMBER_ROLE_CHANGED,
        MEMBER_REMOVED,
        REPOSITORY_CHOSEN,
        DOCUMENT_VERSION_ADDED,
        DOCUMENT_VERSION_DECIDED,
        DOCUMENT_CHANGE_REFUSED,
        DOCUMENT_QUESTION_ANSWERED,
        DOCUMENT_REVISION_REQUESTED,
        FACT_PROPOSED,
        FACT_DECIDED,
        PROJECT_VALIDATED,
        PACKAGE_BUILT,
        DEPOSIT_ITEM_DECIDED,
        DEPOSIT_CHECKS_CONFIRMED,
        DEPOSIT_APPROVED,
        DEPOSIT_RECORDED,
        DEPOSIT_FAILED,
        SUPPORT_TEAM_CHOSEN,
        ESCALATION_OPENED,
        ESCALATION_TAKEN,
        ESCALATION_RELEASED,
        ESCALATION_WAITING,
        ESCALATION_REPLIED,
        ESCALATION_RESOLVED,
        ESCALATION_HANDED_BACK,
        ESCALATION_WITHDRAWN,
        ESCALATION_REOPENED,
        ESCALATION_REROUTED,
        ESCALATION_REASSIGNED,
        ESCALATION_TRANSFERRED,
        ENTRY_CHOSEN,
        STEP_MARKED,
        INTAKE_ANSWERED,
        INTAKE_DISMISSED,
        INTAKE_SUGGESTED,
        STEWARD_VIEWED,
        STEWARD_MESSAGE,
        PROJECT_PAUSED,
        PROJECT_RESUMED,
        GATE_CLEARED,
        GATE_REFUSED,
    }
)
