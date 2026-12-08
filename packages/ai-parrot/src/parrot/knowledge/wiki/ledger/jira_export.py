"""Ledger -> Jira sync (FEAT-986): one Epic per feature group, one Task per ledger issue."""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol

from pydantic import BaseModel, Field

from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload

if TYPE_CHECKING:
    from parrot.knowledge.wiki.ledger.service import LedgerService
    from parrot.sdd.config import JiraSyncSettings

logger = logging.getLogger(__name__)

UNASSIGNED_GROUP: Final[str] = "unassigned"
_OPEN_STATUSES: Final[frozenset[str]] = frozenset({"open", "claimed"})
_CLOSED_STATUSES: Final[frozenset[str]] = frozenset({"closed", "superseded"})
_DESCRIPTION_LIMIT: Final[int] = 32000  # Jira rejects descriptions over 32,767 characters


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
        """Try each status in order; comment once one is reached. Return that status, or ``None``."""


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


_ALL_STATUSES: Final[tuple[str, ...]] = ("open", "claimed", "closed", "superseded")


def _task_summary(row: Mapping[str, Any]) -> str:
    """Return ``[<12 hex>] <title>`` on one line, cut to 255 characters (Jira rejects multi-line summaries)."""
    short_id = str(row["issue_id"]).removeprefix("issue:")
    title = " ".join(str(row.get("title") or "").split())
    return f"[{short_id}] {title}"[:255]


def _task_description(row: Mapping[str, Any], body: str) -> str:
    """Return the Task description: the issue body, then kind, severity, discovered_from, about and the issue id."""
    about = ", ".join(str(item) for item in (row.get("about") or ()))
    meta = "\n".join(
        [
            f"Kind: {row.get('kind') or ''}",
            f"Severity: {row.get('severity') or ''}",
            f"Discovered from: {row.get('discovered_from') or ''}",
            f"About: {about}",
            f"Issue ID: {row['issue_id']}",
        ]
    )
    stripped_body = body.strip()
    if stripped_body and len(stripped_body) + len(meta) + 2 > _DESCRIPTION_LIMIT:
        marker = "\n[… truncated; the full text is in the ledger issue]"
        stripped_body = stripped_body[: _DESCRIPTION_LIMIT - len(meta) - 2 - len(marker)] + marker
    return f"{stripped_body}\n\n{meta}" if stripped_body else meta


def _finish_comment(row: Mapping[str, Any]) -> str:
    """Return the closing comment: ledger status, ``closed_reason``, ``resolved_by`` and ``closed_by`` when set."""
    lines = [f"Closed in the work ledger ({row.get('status')})."]
    if row.get("closed_reason") is not None:
        lines.append(f"Reason: {row['closed_reason']}")
    if row.get("resolved_by") is not None:
        lines.append(f"Resolved by: {row['resolved_by']}")
    if row.get("closed_by") is not None:
        lines.append(f"Closed by: {row['closed_by']}")
    return "\n".join(lines)


async def _resolve_epic(group: str, known: dict[str, str], writer: JiraWriter, settings: JiraSyncSettings) -> str:
    """Return the Epic key of ``group``, creating the Epic when Jira has none; cache it in ``known``.

    Raises:
        RuntimeError: More than one Jira issue carries the group label (ambiguous — nothing is created).
    """
    if group in known:
        return known[group]
    label = group_label(settings.label_prefix, group)
    matches = await writer.find_by_label(label)
    if len(matches) > 1:
        raise RuntimeError(f"ambiguous epic for label {label}: {', '.join(matches)}")
    if len(matches) == 1:
        epic_key = matches[0]
    else:
        # shortcut: no feature title, upgrade when the board is triaged by people who do not know the ids
        summary = settings.unassigned_epic_title if group == UNASSIGNED_GROUP else f"[{group}] Ledger issues"
        description = (
            "Work ledger issues without a feature group."
            if group == UNASSIGNED_GROUP
            else f"Work ledger issues for {group}."
        )
        epic_key = await writer.create(
            issue_type=settings.epic_issue_type,
            summary=summary,
            description=description,
            labels=[label],
            parent_key=None,
        )
    known[group] = epic_key
    return epic_key


async def push(
    service: LedgerService,
    writer: JiraWriter | None,
    settings: JiraSyncSettings,
    *,
    features: Collection[str] = (),
    issue_ids: Collection[str] = (),
    close_only: bool = False,
    dry_run: bool = False,
    actor: str = "agent:ledger-jira",
) -> PushReport:
    """Create missing Epics/Tasks and finish the Tasks of closed issues; never raises for a Jira or ledger error.

    Args:
        service: The ledger to read issues from and record links in.
        writer: The Jira writer; may be ``None`` only when ``dry_run`` is true.
        settings: The ``jira`` block of ``sdd/config.json``.
        features: Limit the run to these groups.
        issue_ids: Limit the run to these canonical issue ids.
        close_only: Only finish Tasks; create nothing.
        dry_run: Report ``would-create`` / ``would-finish`` and call neither Jira nor the ledger writer.
        actor: Ledger actor recorded on the link events.

    Returns:
        The per-issue report. Issues that need no action are not listed.
    """
    if not dry_run and writer is None:
        raise ValueError("writer is required when dry_run is False")
    rows = await service.list_issues(_ALL_STATUSES)
    by_id = {row["issue_id"]: row for row in rows}
    report = PushReport(project=settings.project, dry_run=dry_run)
    # Epic keys already known from link events of ANY issue (not only the filtered ones).
    known: dict[str, str] = {}
    for row in rows:
        link = row.get("jira") or {}
        if link.get("parent_key"):
            known.setdefault(link.get("group") or UNASSIGNED_GROUP, link["parent_key"])
    failed_groups: dict[str, str] = {}
    aborted: str | None = None
    # shortcut: sequential, upgrade when pushes of ~450 creates become routine
    for action in plan_sync(rows, features=features, issue_ids=issue_ids, close_only=close_only):
        if action.action == "none":
            continue
        if aborted is not None:
            report.outcomes.append(
                PushOutcome(
                    issue_id=action.issue_id,
                    group=action.group,
                    outcome="skipped",
                    jira_key=action.jira_key,
                    detail=aborted,
                )
            )
            continue
        if dry_run:
            report.outcomes.append(
                PushOutcome(
                    issue_id=action.issue_id,
                    group=action.group,
                    outcome="would-create" if action.action == "create" else "would-finish",
                    jira_key=action.jira_key,
                )
            )
            continue
        if writer is None:
            raise ValueError("writer is required when dry_run is False")
        row = by_id[action.issue_id]
        task_key: str | None = None
        try:
            if action.action == "create":
                if action.group in failed_groups:
                    report.outcomes.append(
                        PushOutcome(
                            issue_id=action.issue_id,
                            group=action.group,
                            outcome="error",
                            detail=failed_groups[action.group],
                        )
                    )
                    continue
                try:
                    epic_key = await _resolve_epic(action.group, known, writer, settings)
                except JiraSyncUnavailable:
                    raise
                except Exception as exc:  # noqa: BLE001
                    detail = str(exc)[:200]
                    failed_groups[action.group] = detail
                    logger.warning("Failed to resolve Epic for group %s: %s", action.group, detail)
                    report.outcomes.append(
                        PushOutcome(
                            issue_id=action.issue_id,
                            group=action.group,
                            outcome="error",
                            detail=detail,
                        )
                    )
                    continue

                t_label = issue_label(settings.label_prefix, action.issue_id)
                matches = await writer.find_by_label(t_label)
                if len(matches) > 1:
                    report.outcomes.append(
                        PushOutcome(
                            issue_id=action.issue_id,
                            group=action.group,
                            outcome="error",
                            detail=f"ambiguous: {', '.join(matches)}"[:200],
                        )
                    )
                    continue
                if len(matches) == 1:
                    task_key = matches[0]
                    outcome_kind: Literal["created", "linked-existing"] = "linked-existing"
                else:
                    body = (await service.get_issue(action.issue_id) or {}).get("body", "")
                    task_key = await writer.create(
                        issue_type=settings.task_issue_type,
                        summary=_task_summary(row),
                        description=_task_description(row, body),
                        labels=[t_label],
                        parent_key=epic_key,
                    )
                    outcome_kind = "created"
                linked = await service.link_issue(
                    action.issue_id,
                    IssueLinkedPayload(key=task_key, parent_key=epic_key, group=action.group),
                    actor,
                )
                if not linked:
                    report.outcomes.append(
                        PushOutcome(
                            issue_id=action.issue_id,
                            group=action.group,
                            outcome="error",
                            jira_key=task_key,
                            detail=(
                                f"{task_key} exists in Jira but the link could not be recorded: "
                                "unknown ledger issue"
                            )[:200],
                        )
                    )
                    continue
                report.epics[action.group] = epic_key
                report.outcomes.append(
                    PushOutcome(
                        issue_id=action.issue_id,
                        group=action.group,
                        outcome=outcome_kind,
                        jira_key=task_key,
                    )
                )
            elif action.action == "finish" and action.jira_key is not None:
                statuses = (
                    (settings.superseded_statuses or settings.done_statuses)
                    if action.status == "superseded"
                    else settings.done_statuses
                )
                reached = await writer.finish(action.jira_key, statuses, _finish_comment(row))
                if reached is None:
                    report.outcomes.append(
                        PushOutcome(
                            issue_id=action.issue_id,
                            group=action.group,
                            outcome="error",
                            jira_key=action.jira_key,
                            detail=f"no matching transition (tried: {', '.join(statuses)})"[:200],
                        )
                    )
                else:
                    link_group = (row.get("jira") or {}).get("group") or action.group
                    linked = await service.link_issue(
                        action.issue_id,
                        IssueLinkedPayload(
                            key=action.jira_key,
                            parent_key=action.parent_key,
                            group=link_group,
                            done=True,
                        ),
                        actor,
                    )
                    if not linked:
                        report.outcomes.append(
                            PushOutcome(
                                issue_id=action.issue_id,
                                group=action.group,
                                outcome="error",
                                jira_key=action.jira_key,
                                detail=(
                                    f"{action.jira_key} reached {reached} but the link could not be recorded: "
                                    "unknown ledger issue"
                                )[:200],
                            )
                        )
                        continue
                    report.outcomes.append(
                        PushOutcome(
                            issue_id=action.issue_id,
                            group=action.group,
                            outcome="finished",
                            jira_key=action.jira_key,
                            detail=reached,
                        )
                    )
        except JiraSyncUnavailable as exc:
            detail = str(exc)[:200]
            aborted = detail
            logger.warning("Jira sync unavailable while processing %s: %s", action.issue_id, detail)
            report.outcomes.append(
                PushOutcome(
                    issue_id=action.issue_id,
                    group=action.group,
                    outcome="error",
                    jira_key=action.jira_key,
                    detail=detail,
                )
            )
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)[:200]
            logger.warning("Jira sync failed for %s: %s", action.issue_id, detail)
            report.outcomes.append(
                PushOutcome(
                    issue_id=action.issue_id,
                    group=action.group,
                    outcome="error",
                    jira_key=action.jira_key or task_key,
                    detail=detail,
                )
            )
    return report


def _auth_errors() -> tuple[type[BaseException], ...]:
    """Return JiraToolkit's authentication error type, or an empty tuple when ai-parrot-tools is absent."""
    try:
        from parrot_tools.jiratoolkit import JiraAuthenticationError
    except ImportError:
        return ()
    return (JiraAuthenticationError,)


def _is_auth_failure(exc: BaseException) -> bool:
    """True for a rejected credential: the toolkit's error, or a raw client error carrying HTTP 401."""
    return isinstance(exc, _auth_errors()) or getattr(exc, "status_code", None) == 401


class JiraToolkitWriter:
    """``JiraWriter`` backed by ``parrot_tools.jiratoolkit.JiraToolkit`` (service-account JIRA_* settings)."""

    def __init__(self, toolkit: Any, settings: JiraSyncSettings) -> None:
        self._toolkit = toolkit
        self._settings = settings

    async def find_by_label(self, label: str) -> list[str]:
        """Return the keys of the project's issues carrying ``label``.

        Raises:
            JiraSyncUnavailable: Jira rejected the credentials.
            RuntimeError: The search itself failed (never treated as "no match").
        """
        jql = f'project = "{self._settings.project}" AND labels = "{label}"'
        try:
            envelope = await self._toolkit.jira_search_issues(jql=jql, fields="key", max_results=5)
        except Exception as exc:
            if _is_auth_failure(exc):
                raise JiraSyncUnavailable(str(exc)) from exc
            raise
        if envelope.get("status") == "error":
            message = envelope.get("message") or "Jira issue search failed"
            # The search envelope keeps only the text of the client error, so the status is read from it.
            if "HTTP 401" in message:
                raise JiraSyncUnavailable(message)
            raise RuntimeError(message)
        return [item["key"] for item in (envelope.get("data") or {}).get("issues", [])]

    async def create(
        self, *, issue_type: str, summary: str, description: str, labels: list[str], parent_key: str | None
    ) -> str:
        """Create an issue and return its key; the parent goes in ``parent`` or in ``settings.parent_field``."""
        kwargs: dict[str, Any] = {
            "project": self._settings.project,
            "summary": summary,
            "issuetype": issue_type,
            "description": description,
            "labels": labels,
        }
        if issue_type == self._settings.epic_issue_type:
            # The toolkit applies JIRA_DEFAULT_COMPONENTS / _DUE_DATE_OFFSET / _ESTIMATE only to None arguments.
            kwargs.update(components=[], due_date="", original_estimate="")
        if parent_key is not None:
            if self._settings.parent_field == "parent":
                kwargs["parent"] = parent_key
            else:
                kwargs["fields"] = {self._settings.parent_field: parent_key}
        try:
            result = await self._toolkit.jira_create_issue(**kwargs)
        except Exception as exc:
            if _is_auth_failure(exc):
                raise JiraSyncUnavailable(str(exc)) from exc
            raise
        key = result.get("key")
        if not key:
            raise RuntimeError("Jira create_issue response did not include a key")
        return key

    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        """Try each status in order; comment the issue only once one is reached. Return that status, or ``None``.

        A ``ValueError`` (no path to the status) or a client error with HTTP 400 (e.g. the transition screen
        requires a field) moves on to the next status. Nothing is commented when no status is reached, so a Task
        that cannot be finished is not commented again on every push.

        Raises:
            JiraSyncUnavailable: Jira rejected the credentials.
        """
        try:
            for status in statuses:
                try:
                    await self._toolkit.jira_transition_to(key, status)
                except ValueError:
                    continue
                except Exception as exc:
                    if getattr(exc, "status_code", None) != 400:
                        raise
                    logger.info("Transition of %s to %r refused (HTTP 400): %s", key, status, exc)
                    continue
                await self._toolkit.jira_add_comment(key, comment)
                return status
        except Exception as exc:
            if _is_auth_failure(exc):
                raise JiraSyncUnavailable(str(exc)) from exc
            raise
        return None


def build_writer(settings: JiraSyncSettings) -> JiraWriter:
    """Import ``JiraToolkit`` lazily and build the writer for ``settings.project``.

    Raises:
        JiraSyncUnavailable: ai-parrot-tools or the ``jira`` package is missing, the JIRA_* credentials
            are missing or rejected, or the Jira client cannot be built. The message names the cause.
    """
    try:
        from parrot_tools.jiratoolkit import JiraAuthenticationError, JiraToolkit
    except ImportError as exc:
        raise JiraSyncUnavailable(
            f"Jira support is not installed ({exc}); run: pip install 'ai-parrot-tools[jira]'"
        ) from exc
    try:
        toolkit = JiraToolkit(default_project=settings.project)
    except JiraAuthenticationError as exc:
        raise JiraSyncUnavailable(f"Jira rejected the JIRA_* credentials: {exc}") from exc
    except Exception as exc:  # the client contacts the server while it is built
        raise JiraSyncUnavailable(f"Could not connect to Jira: {exc}") from exc
    if getattr(toolkit, "jira", None) is None:
        detail = getattr(toolkit, "_auth_error", None) or "JIRA_INSTANCE / JIRA_USERNAME / JIRA_API_TOKEN are not set"
        raise JiraSyncUnavailable(f"Jira credentials are not configured: {detail}")
    return JiraToolkitWriter(toolkit, settings)
