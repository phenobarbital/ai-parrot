"""Ledger -> Jira sync (FEAT-986): one Epic per feature group, one Task per ledger issue."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any, Final, Literal, Protocol

from pydantic import BaseModel, Field

UNASSIGNED_GROUP: Final[str] = "unassigned"
_OPEN_STATUSES: Final[frozenset[str]] = frozenset({"open", "claimed"})
_CLOSED_STATUSES: Final[frozenset[str]] = frozenset({"closed", "superseded"})


class JiraSyncUnavailable(RuntimeError):
    """ai-parrot-tools / the ``jira`` package is not installed, or the JIRA_* credentials are rejected."""


class JiraWriter(Protocol):
    """The Jira writes the exporter needs. Tests inject a fake; production uses ``JiraToolkitWriter``."""

    async def find_by_label(self, label: str) -> list[str]:
        """Return the keys of the project's issues carrying ``label`` (empty when none)."""

    async def create(
        self, *, issue_type: str, summary: str, description: str, labels: list[str], parent_key: str | None
    ) -> str:
        """Create an issue and return its key."""

    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        """Comment, then try each status in order. Return the status reached, or ``None`` when none applied."""


class SyncAction(BaseModel):
    """What one push would do with one ledger issue."""

    issue_id: str
    group: str
    action: Literal["create", "finish", "none"]
    status: str
    jira_key: str | None = None
    parent_key: str | None = None


class PushOutcome(BaseModel):
    """What happened to one ledger issue during a push."""

    issue_id: str
    group: str
    outcome: Literal["created", "linked-existing", "finished", "would-create", "would-finish", "skipped", "error"]
    jira_key: str | None = None
    detail: str = ""


class PushReport(BaseModel):
    """The result of one ``ledger jira push``."""

    project: str
    dry_run: bool
    epics: dict[str, str] = Field(default_factory=dict)
    outcomes: list[PushOutcome] = Field(default_factory=list)


def group_label(prefix: str, group: str) -> str:
    """Return ``<prefix>-feature-<FEAT-ID>``, or ``<prefix>-unassigned`` for the unassigned group."""
    return f"{prefix}-{UNASSIGNED_GROUP}" if group == UNASSIGNED_GROUP else f"{prefix}-feature-{group}"


def issue_label(prefix: str, issue_id: str) -> str:
    """Return ``<prefix>-issue-<12 hex>`` (the ``issue:`` prefix stripped)."""
    return f"{prefix}-issue-{issue_id.removeprefix('issue:')}"


def plan_sync(
    rows: Sequence[Mapping[str, Any]],
    *,
    features: Collection[str] = (),
    issue_ids: Collection[str] = (),
    close_only: bool = False,
) -> list[SyncAction]:
    """Decide, without any I/O, what a push would do with each issue row.

    Args:
        rows: Issue rows as returned by ``LedgerService.list_issues`` (any status).
        features: Keep only these groups (``FEAT-<NNN>`` or ``"unassigned"``); empty keeps all.
        issue_ids: Keep only these canonical issue ids; empty keeps all.
        close_only: Never plan a ``create``.

    Returns:
        One action per kept row, in input order: ``create`` for an open/claimed row with no ``jira``
        link, ``finish`` for a closed/superseded row that is linked and not ``done``, else ``none``.
    """
    feature_filter = set(features)
    issue_filter = set(issue_ids)
    actions: list[SyncAction] = []
    for row in rows:
        group = row.get("feature_id") or UNASSIGNED_GROUP
        issue_id = row["issue_id"]
        if feature_filter and group not in feature_filter:
            continue
        if issue_filter and issue_id not in issue_filter:
            continue
        status = row["status"]
        link = row.get("jira") or {}
        jira_key = link.get("key")
        parent_key = link.get("parent_key")
        action: Literal["create", "finish", "none"]
        if status in _OPEN_STATUSES and not jira_key:
            action = "none" if close_only else "create"
        elif status in _CLOSED_STATUSES and jira_key and not link.get("done"):
            action = "finish"
        else:
            action = "none"
        actions.append(
            SyncAction(
                issue_id=issue_id,
                group=group,
                action=action,
                status=status,
                jira_key=jira_key,
                parent_key=parent_key,
            )
        )
    return actions
