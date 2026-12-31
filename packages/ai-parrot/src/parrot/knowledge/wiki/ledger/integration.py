"""Canonical integration of sealed ledger batches into origin/dev (FEAT-758 Module 2)."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from parrot.knowledge.wiki.ledger.events import LedgerEvent, canonical_json_dumps
from parrot.knowledge.wiki.ledger.index import (
    _apply_transition,
    _guard_matches,
    _is_guarded,
    _operation_applied,
    _read_guard,
)
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing
from parrot.knowledge.wiki.ledger.outbox import (
    LedgerBatch,
    LedgerDeliveryConflict,
    LedgerDeliveryReport,
    LedgerOutbox,
    StrictLedgerReadError,
    read_strict_events,
)
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.shared_log import ARCHIVE_REL_DIR, SHARED_LOG_REL_PATH, shared_log_files
from parrot.knowledge.wiki.store import WikiStoreBusy
from parrot.sdd.config import load_sdd_config, worktree_root
from parrot.sdd.jira_auto import _enabled, _intent_path, _primary_checkout, _write_intent, dispatch
from parrot.sdd.jira_auto import _git as _jira_git

logger = logging.getLogger(__name__)

TERMINAL = frozenset({"closed", "superseded"})
_TASK_ORIGIN_RE = re.compile(r"^(?:task|review):(TASK-\d+)$")
# Deliberately outside the intent prefix: a deferred group is not yet an intent.
_DEFERRED_DIR = "sdd/state/jira-auto-deferred"
_SNAPSHOT_REL_PATH = "sdd/ledger/issues.jsonl"


class MergePlan(BaseModel):
    """Events to append to the destination log, in captured order."""

    new_lines: list[bytes] = Field(default_factory=list)
    new_events: list[LedgerEvent] = Field(default_factory=list)
    duplicates: int = 0
    redundant_closes: list[str] = Field(default_factory=list)
    redundant_unclaims: list[str] = Field(default_factory=list)

    @property
    def skipped_event_ids(self) -> list[str]:
        """Return every event deliberately set aside: redundant closes, then redundant unclaims."""
        return [*self.redundant_closes, *self.redundant_unclaims]


def _canonical(event: LedgerEvent) -> str:
    """Return the canonical serialized representation of an event."""
    return canonical_json_dumps(event.model_dump())


def read_logical_log(repo_root: Path) -> list[tuple[bytes, LedgerEvent]]:
    """Strictly read archives and current log in ``shared_log_files`` order."""
    result: list[tuple[bytes, LedgerEvent]] = []
    known: dict[str, str] = {}
    for path in shared_log_files(repo_root):
        strict_read = read_strict_events(path)
        if strict_read.truncated_tail:
            raise StrictLedgerReadError(f"{path}: committed log has a truncated tail")
        for raw_line, event in zip(strict_read.raw_lines, strict_read.events, strict=True):
            canonical = _canonical(event)
            previous = known.get(event.event_id)
            if previous is None:
                known[event.event_id] = canonical
                result.append((raw_line, event))
            elif previous != canonical:
                raise StrictLedgerReadError(f"event {event.event_id!r} has conflicting canonical content")
    return result


def merge_batch(remote: Sequence[tuple[bytes, LedgerEvent]], batch: Sequence[tuple[bytes, LedgerEvent]]) -> MergePlan:
    """Return batch events absent from ``remote``; reject equal ids with different content."""
    remote_by_id = {event.event_id: _canonical(event) for _, event in remote}
    plan = MergePlan()
    for raw_line, event in batch:
        remote_content = remote_by_id.get(event.event_id)
        if remote_content is None:
            plan.new_lines.append(raw_line)
            plan.new_events.append(event)
        elif remote_content == _canonical(event):
            plan.duplicates += 1
        else:
            raise StrictLedgerReadError(f"event {event.event_id!r} has conflicting canonical content")
    return plan


def find_transition_conflicts(
    remote: Sequence[LedgerEvent], new: Sequence[LedgerEvent]
) -> list[LedgerDeliveryConflict]:
    """Replay ``remote`` then check each ``new`` issue event against its preceding state."""
    state: dict[str, dict[str, Any]] = {}
    conflicts: list[LedgerDeliveryConflict] = []
    for event in remote:
        _apply(state, event)

    for event in new:
        if event.kind.startswith("issue."):
            current = state.get(event.subject)
            reason: str | None = None
            if event.kind != "issue.opened" and current is None:
                reason = "missing-predecessor"
            elif _is_guarded(event):
                reason = _guard_conflict(current, event)
            elif event.kind == "issue.claimed" and current["status"] == "claimed":
                if current["claimed_by"] != event.payload.get("claimed_by"):
                    reason = "competing-claim"
            elif event.kind == "issue.closed" and current["status"] in TERMINAL:
                evidence = (
                    event.payload.get("closed_by"),
                    event.payload.get("reason"),
                    event.payload.get("resolved_by"),
                )
                previous = (current.get("closed_by"), current.get("closed_reason"), current.get("resolved_by"))
                if previous != evidence:
                    reason = "conflicting-close"
            elif event.kind == "issue.unclaimed" and current["status"] in TERMINAL:
                reason = "unclaim-terminal"

            if reason is not None:
                conflicts.append(LedgerDeliveryConflict(event_id=event.event_id, subject=event.subject, reason=reason))
        _apply(state, event)
    return conflicts


def _guard_conflict(state: dict[str, Any], event: LedgerEvent) -> str | None:
    """Return why a guarded close/unclaim cannot be delivered onto ``state``, if it cannot."""
    try:
        _, expected = _read_guard(event)
    except ValueError:
        return "invalid-guard"
    if _operation_applied(state, event) or _guard_matches(state, expected):
        return None
    return "stale-expectation"


def drop_redundant_closes(remote: Sequence[LedgerEvent], plan: MergePlan) -> MergePlan:
    """Set aside ``issue.closed`` and ``issue.unclaimed`` events whose issue is already terminal.

    The first close on the destination wins: closing a closed (or superseded)
    issue changes no state, and appending it would let the reducer overwrite
    the recorded resolution. Such events are listed in ``redundant_closes``
    instead of being appended, so they never reach the conflict check. A
    second close of the same issue within ``plan`` is redundant too.

    An unclaim of a terminal issue is equally a no-op — the reducer ignores it —
    and it is routine: a session working from a stale local ledger claims an
    issue another session already closed, then releases it. Left in the plan it
    is an ``unclaim-terminal`` conflict that blocks the whole batch, so it is
    listed in ``redundant_unclaims`` instead. The matching claim is kept, as
    before: it is not a conflict and the reducer ignores it too.

    A guarded event (FEAT-1031) is set aside only when this exact operation is
    already applied on the destination; otherwise it is kept, even on a
    terminal issue, so that :func:`find_transition_conflicts` reports it.

    Args:
        remote: Events already on the destination log, in log order.
        plan: The merge plan produced by :func:`merge_batch`.

    Returns:
        A new plan holding only the events to append, with the set-aside ids.
    """
    state: dict[str, dict[str, Any]] = {}
    for event in remote:
        _apply(state, event)
    kept = MergePlan(duplicates=plan.duplicates)
    for raw_line, event in zip(plan.new_lines, plan.new_events, strict=True):
        current = state.get(event.subject)
        if current is not None and (
            _operation_applied(current, event) if _is_guarded(event) else current["status"] in TERMINAL
        ):
            if event.kind == "issue.closed":
                kept.redundant_closes.append(event.event_id)
                continue
            if event.kind == "issue.unclaimed":
                kept.redundant_unclaims.append(event.event_id)
                continue
        kept.new_lines.append(raw_line)
        kept.new_events.append(event)
        _apply(state, event)
    return kept


def _apply(state: dict[str, dict[str, Any]], event: LedgerEvent) -> None:
    """Mirror the live reducer through the same transition function."""
    if not event.kind.startswith("issue."):
        return
    current = state.get(event.subject)
    if event.kind == "issue.opened":
        if current is None:
            state[event.subject] = {"status": "open", "claimed_by": None, "lifecycle_event_id": event.event_id}
    elif current is not None:
        _apply_transition(current, event)


async def build_scratch_snapshot(merged: Sequence[bytes], *, scratch_dir: Path, dest: Path) -> bool:
    """Replay ``merged`` raw lines in an isolated ledger and export ``dest``."""
    await asyncio.to_thread(scratch_dir.mkdir, parents=True, exist_ok=True)
    data = b"".join(line + b"\n" for line in merged)
    await asyncio.to_thread((scratch_dir / "events.jsonl").write_bytes, data)
    try:
        service = LedgerService.from_dir(scratch_dir)
        await service.index.sync()
        changed = await service.export_snapshot(dest, reconcile=True)
    finally:
        # The index opens a connection per transaction, so nothing holds the scratch store open.
        await asyncio.to_thread(shutil.rmtree, scratch_dir, ignore_errors=True)
    logger.debug("Scratch ledger snapshot %s (changed=%s) from %d events", dest, changed, len(merged))
    return changed


class GitResult(BaseModel):
    """The decoded result of one bounded git subprocess."""

    returncode: int
    stdout: str
    stderr: str


async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:
    """Run one git command without blocking the loop; a timeout yields returncode -1."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = await asyncio.create_subprocess_exec(
        "git",
        "-C",
        str(cwd),
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return GitResult(returncode=-1, stdout="", stderr=f"git {' '.join(args)} timed out")
    return GitResult(returncode=proc.returncode or 0, stdout=out.decode(), stderr=err.decode())


class IntegrationError(RuntimeError):
    """The local repository cannot safely perform a ledger delivery."""


ALLOWLIST: tuple[str, ...] = (str(SHARED_LOG_REL_PATH), _SNAPSHOT_REL_PATH)
_NON_FF_MARKERS: tuple[str, ...] = ("non-fast-forward", "fetch first", "[rejected]")
# The FEAT-813 sandbox push guard value (``parrot.sdd.scripts.worktree_push_protection.NO_PUSH``).
_GUARD_PUSHURL = "no_push"


def _sandboxed() -> bool:
    """Return whether this process runs in an SDD worker sandbox, where a ledger push must never start."""
    # Imported here: worktree_sync pulls in the worktree tooling, which every other ``wikitoolkit`` command skips.
    from parrot.sdd.scripts.worktree_sync import in_sandbox

    return in_sandbox()


def _index_task_ids(root: Path) -> dict[str, set[str]]:
    """Return the task IDs listed by the readable per-spec indexes of each feature in ``root``."""
    features: dict[str, set[str]] = {}
    for path in sorted((root / "sdd" / "tasks" / "index").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            ids = {str(task["id"]) for task in data["tasks"]}
            features.setdefault(str(data["feature_id"]), set()).update(ids)
        except (OSError, ValueError, RecursionError, KeyError, TypeError):
            # A feature without a readable index counts as incomplete history, never as complete.
            logger.warning("Unreadable task index %s ignored for Jira group eligibility.", path.name)
    return features


def _ownership_blocks(feature_id: str, unresolved: set[str], indexed: dict[str, set[str]]) -> bool:
    """Return whether an earlier opening of unknown owner could belong to ``feature_id``."""
    # The feature's own index is what rules an unknown task out.
    return bool(unresolved) and (feature_id not in indexed or bool(unresolved & indexed[feature_id]))


def _write_group_intent(root: Path, feature_id: str, event_id: str, config: Any) -> list[Path]:
    """Create the group Bug intent unless it exists; return the created path, if any."""
    path = _intent_path(root, "group", feature_id)
    if path.exists():
        return []
    _write_intent(
        path,
        {
            "event_id": event_id,
            "identity": feature_id,
            "issue_type": config.jira.bug_issue_type,
            "namespace": "group",
            "project": config.jira.project,
        },
    )
    return [path]


def _snapshot_openings(root: Path) -> list[dict[str, Any]]:
    """Return the pre-delivery snapshot rows, which may predate the event log; raise ``ValueError`` if unreadable."""
    rows: list[dict[str, Any]] = []
    for line in _jira_git(root, "show", f"HEAD:{_SNAPSHOT_REL_PATH}", check=False).split("\n"):
        if line.strip():
            row = json.loads(line)
            if not isinstance(row, dict) or not isinstance(row.get("issue_id"), str):
                raise ValueError("invalid ledger snapshot row")
            rows.append({"issue_id": row["issue_id"], "discovered_from": row.get("discovered_from")})
    return rows


class LedgerIntegrator:
    """Deliver immutable batches to the configured ledger branch without touching active checkouts."""

    def __init__(self, repo_root: Path, outbox: LedgerOutbox, *, remote: str = "origin") -> None:
        """Bind repository identity and local outbox; destination is the outbox's ledger branch."""
        self.repo_root = Path(repo_root).resolve()
        self.outbox = outbox
        self.remote = remote
        self.branch = outbox.branch
        self.logger = logging.getLogger(__name__)
        self._published = False

    async def _primary_root(self) -> Path:
        """Return the primary checkout that owns this repository's common git dir."""
        result = await _git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=self.repo_root)
        if result.returncode != 0:
            raise IntegrationError("not-a-git-repo")
        return Path(result.stdout.strip()).parent

    async def remote_event_ids(self) -> set[str]:
        """Fetch origin/dev and return every event id in its archives and current log."""
        fetched = await _git("fetch", self.remote, self.branch, cwd=self.repo_root)
        if fetched.returncode != 0:
            raise IntegrationError("fetch-failed")
        ref = f"{self.remote}/{self.branch}"
        listed = await _git("ls-tree", "-r", "--name-only", ref, "--", "sdd/ledger", cwd=self.repo_root)
        if listed.returncode != 0:
            raise IntegrationError("remote-log-unavailable")
        paths = [
            path
            for path in listed.stdout.splitlines()
            if path == str(SHARED_LOG_REL_PATH)
            or (path.startswith(f"{ARCHIVE_REL_DIR}/") and Path(path).name.startswith("events-"))
        ]
        result: set[str] = set()
        for path in sorted(paths, key=lambda value: (value == str(SHARED_LOG_REL_PATH), value)):
            shown = await _git("show", f"{ref}:{path}", cwd=self.repo_root)
            if shown.returncode != 0:
                raise IntegrationError("remote-log-unavailable")
            for line in shown.stdout.splitlines():
                if line.strip():
                    try:
                        event_id = json.loads(line)["event_id"]
                    except (KeyError, TypeError, json.JSONDecodeError) as exc:
                        raise IntegrationError("remote-log-invalid") from exc
                    if not isinstance(event_id, str):
                        raise IntegrationError("remote-log-invalid")
                    result.add(event_id)
        return result

    async def integrate(self, batch: LedgerBatch, *, max_attempts: int = 3) -> LedgerDeliveryReport:
        """Recompute after rejected pushes; acknowledge only matching remote event content."""
        if _sandboxed():
            # Delivery pushes to the remote: a host-only act. The batch stays sealed for the host to deliver.
            return LedgerDeliveryReport(
                status="pending",
                batch_id=batch.batch_id,
                attempts=0,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="sandbox-host-only",
            )
        if batch.remote != self.remote or batch.branch != self.branch:
            return LedgerDeliveryReport(
                status="unsupported",
                batch_id=batch.batch_id,
                attempts=0,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="destination-mismatch",
            )
        self.outbox.root.mkdir(parents=True, exist_ok=True)
        lock_path = self.outbox.root / f"integrate-{self.remote}-{self.branch}.lock"
        with lock_path.open("a+b") as lock_handle:
            try:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, OSError):
                return LedgerDeliveryReport(
                    status="pending",
                    batch_id=batch.batch_id,
                    attempts=0,
                    remote_head=None,
                    commit_sha=None,
                    added=0,
                    remaining=len(batch.event_ids),
                    error_code="integration-locked",
                )
            self._published = False
            try:
                for attempt in range(1, max_attempts + 1):
                    try:
                        report = await self._attempt(batch, attempt)
                    except Exception:  # noqa: BLE001 — any failure keeps the batch pending (exit 2)
                        self.logger.exception("ledger delivery attempt %d of %s failed", attempt, batch.batch_id)
                        return LedgerDeliveryReport(
                            status="pending",
                            batch_id=batch.batch_id,
                            attempts=attempt,
                            remote_head=None,
                            commit_sha=None,
                            added=0,
                            remaining=len(batch.event_ids),
                            error_code="unexpected-error",
                        )
                    if report is not None:
                        return report
                return LedgerDeliveryReport(
                    status="pending",
                    batch_id=batch.batch_id,
                    attempts=max_attempts,
                    remote_head=None,
                    commit_sha=None,
                    added=0,
                    remaining=len(batch.event_ids),
                    error_code="retry-exhausted",
                )
            finally:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
                # Outside the lock, and whether or not the acknowledgement succeeded.
                if self._published:
                    await self._dispatch_published()

    async def _dispatch_published(self) -> None:
        """Send pending Jira intents of the shared ref; a Jira failure never changes the delivery result."""
        if self.remote != "origin":
            return
        try:
            # From the primary checkout: a feature worktree may carry the push guard.
            if await dispatch(await self._primary_root(), self.branch):
                self.logger.warning("Jira publication is pending; retry with `parrot sdd jira dispatch`")
        except Exception as exc:  # noqa: BLE001 — the ledger is delivered; intents stay recoverable
            self.logger.warning("Jira dispatch failed, intents stay pending: %s", type(exc).__name__)

    def _stage_group_intents(
        self, root: Path, prior: Sequence[LedgerEvent], added: Sequence[LedgerEvent]
    ) -> list[Path]:
        """Stage eligible first group intents beside the shared log in the destination checkout.

        Args:
            root: Fresh destination checkout, at the base the batch is being applied to.
            prior: Complete destination history before this batch.
            added: Events this delivery appends, in delivery order.

        Returns:
            The intent and deferral files this attempt created or removed.
        """
        openings = [event for event in added if event.kind == "issue.opened"]
        deferred = sorted((root / _DEFERRED_DIR).glob("*.json"))
        if not deferred and not any(event.payload.get("jira_auto_eligible") is True for event in openings):
            return []
        try:
            primary = _primary_checkout(root)
            if not _enabled(primary):
                return []
            config = load_sdd_config(primary)
        except Exception as exc:  # noqa: BLE001 — a Jira setting must never block ledger delivery
            self.logger.warning("Jira group intents suppressed by a configuration error: %s", exc)
            return []
        if config.issue_tracker != "jira" or config.jira is None:
            return []

        try:
            history = _snapshot_openings(root)
        except ValueError:
            self.logger.warning("Jira group eligibility deferred: the destination ledger snapshot is unreadable")
            return []
        history += [
            {"issue_id": event.subject, "discovered_from": event.payload.get("discovered_from")}
            for event in prior
            if event.kind == "issue.opened"
        ]
        new_rows = [
            {"issue_id": event.subject, "discovered_from": event.payload.get("discovered_from")} for event in openings
        ]
        origins = [_TASK_ORIGIN_RE.fullmatch(str(row["discovered_from"])) for row in history + new_rows]
        resolver = LedgerService(None, None, None, root)  # type: ignore[arg-type]  # only shared_root is read
        task_features = resolver._task_feature_ids_sync({match.group(1) for match in origins if match})
        rows = enrich_issue_listing(history + new_rows, task_features=task_features)
        indexed = _index_task_ids(root)

        seen: set[str] = set()
        members: set[str] = set()
        unresolved: set[str] = set()
        intents = self._retry_deferred(root, deferred, prior, rows, indexed, config)
        for position, row in enumerate(rows):
            if row["issue_id"] in seen:
                continue
            seen.add(row["issue_id"])
            feature_id = row["feature_id"]
            if feature_id is None:
                if origin := _TASK_ORIGIN_RE.fullmatch(str(row["discovered_from"])):
                    unresolved.add(origin.group(1))
                    if position >= len(history):
                        self.logger.warning("No Jira group for %s: owner of %s is unknown", row["issue_id"], origin[1])
                continue
            if feature_id in members:
                continue
            members.add(feature_id)
            if position < len(history):
                continue
            event = openings[position - len(history)]
            if event.payload.get("jira_auto_eligible") is not True:
                continue
            if _ownership_blocks(feature_id, unresolved, indexed):
                self.logger.warning("Jira group %s deferred: earlier issue ownership is unresolved", feature_id)
                marker = root / _DEFERRED_DIR / f"{feature_id}.json"
                if _intent_path(root, "group", feature_id).exists() or marker.exists():
                    continue
                _write_intent(marker, {"event_id": event.event_id, "identity": feature_id, "issue_id": event.subject})
                intents.append(marker)
                continue
            intents += _write_group_intent(root, feature_id, event.event_id, config)
        return intents

    def _retry_deferred(
        self,
        root: Path,
        markers: Sequence[Path],
        prior: Sequence[LedgerEvent],
        rows: Sequence[dict[str, Any]],
        indexed: dict[str, set[str]],
        config: Any,
    ) -> list[Path]:
        """Re-evaluate deferred groups against what is now known about the openings before each one.

        Args:
            root: Fresh destination checkout.
            markers: Deferral files present in it.
            prior: Complete destination history before this batch.
            rows: Enriched opening rows of the snapshot, the history and this batch.
            indexed: Task IDs listed by each feature's per-spec index.
            config: Loaded SDD configuration with Jira settings.

        Returns:
            The intent files created and the deferral files removed.
        """
        opened = [event for event in prior if event.kind == "issue.opened"]
        positions = {event.event_id: position for position, event in enumerate(opened)}
        logged = {event.subject for event in opened}
        by_issue: dict[str, dict[str, Any]] = {}
        for row in rows:
            by_issue.setdefault(row["issue_id"], row)
        changed: list[Path] = []
        for marker in markers:
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
                feature_id, issue_id, event_id = data["identity"], data["issue_id"], data["event_id"]
                position = positions[event_id]
            except (OSError, ValueError, KeyError, TypeError):
                self.logger.warning("Deferred Jira group %s cannot be re-evaluated", marker.name)
                continue
            # Snapshot-only rows predate the event log; logged ones count only when opened earlier.
            earlier = {subject for subject in by_issue if subject not in logged}
            earlier |= {event.subject for event in opened[:position]}
            earlier.discard(issue_id)
            if not any(by_issue[subject]["feature_id"] == feature_id for subject in earlier):
                unresolved = {
                    origin.group(1)
                    for subject in earlier
                    if by_issue[subject]["feature_id"] is None
                    and (origin := _TASK_ORIGIN_RE.fullmatch(str(by_issue[subject]["discovered_from"])))
                }
                if _ownership_blocks(feature_id, unresolved, indexed):
                    continue
                changed += _write_group_intent(root, feature_id, event_id, config)
            # Either the intent now exists or an earlier member proved the group is not new.
            marker.unlink()
            changed.append(marker)
        return changed

    async def _remove_if_clean(self, path: Path) -> str | None:
        """Remove one owned worktree only after proving it has no uncommitted changes."""
        status = await _git("status", "--porcelain", cwd=path)
        if status.returncode != 0 or status.stdout.strip():
            return str(path)
        removed = await _git("worktree", "remove", str(path), cwd=self.repo_root)
        return None if removed.returncode == 0 else str(path)

    async def _attempt(self, batch: LedgerBatch, attempt: int) -> LedgerDeliveryReport | None:
        """Perform one fresh-base attempt; ``None`` denotes a non-fast-forward retry."""
        fetched = await _git("fetch", self.remote, self.branch, cwd=self.repo_root)
        if fetched.returncode != 0:
            return LedgerDeliveryReport(
                status="pending",
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="push-failed",
            )
        remote_ref = f"refs/remotes/{self.remote}/{self.branch}"
        base = await _git("rev-parse", remote_ref, cwd=self.repo_root)
        if base.returncode != 0:
            return LedgerDeliveryReport(
                status="pending",
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="push-failed",
            )
        base_sha = base.stdout.strip()
        primary = await self._primary_root()
        tmp = worktree_root(primary) / f"_ledger-outbox-{uuid.uuid4()}"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        # Created from the primary checkout, never from ``repo_root``: ``git worktree add`` copies the calling
        # worktree's ``config.worktree``, so a feature worktree a sandboxed worker used would hand its
        # ``remote.origin.pushurl=no_push`` guard to this host-only push checkout.
        added = await _git("worktree", "add", "--detach", str(tmp), base_sha, cwd=primary)
        if added.returncode != 0:
            return LedgerDeliveryReport(
                status="pending",
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="push-failed",
            )
        push_urls = await _git("config", "--get-all", f"remote.{self.remote}.pushurl", cwd=tmp)
        if _GUARD_PUSHURL in push_urls.stdout.split():
            # Still guarded: the guard sits in the shared config or the primary checkout's config.worktree.
            recovery = await self._remove_if_clean(tmp)
            return LedgerDeliveryReport(
                status="pending",
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="push-guarded",
                recovery_path=recovery,
            )
        try:
            try:
                remote_log = await asyncio.to_thread(read_logical_log, tmp)
                sealed = await self.outbox.batch_events(batch)
                plan = merge_batch(remote_log, list(zip(sealed.raw_lines, sealed.events, strict=True)))
            except StrictLedgerReadError:
                recovery = await self._remove_if_clean(tmp)
                return LedgerDeliveryReport(
                    status="conflict",
                    batch_id=batch.batch_id,
                    attempts=attempt,
                    remote_head=None,
                    commit_sha=None,
                    added=0,
                    remaining=len(batch.event_ids),
                    error_code="invalid-content",
                    recovery_path=recovery,
                )
            remote_events = [event for _, event in remote_log]
            plan = drop_redundant_closes(remote_events, plan)
            for event_id in plan.redundant_closes:
                self.logger.info("ledger delivery skipped redundant close %s (issue already terminal)", event_id)
            for event_id in plan.redundant_unclaims:
                self.logger.info("ledger delivery skipped redundant unclaim %s (issue already terminal)", event_id)
            conflicts = find_transition_conflicts(remote_events, plan.new_events)
            if conflicts:
                recovery = await self._remove_if_clean(tmp)
                return LedgerDeliveryReport(
                    status="conflict",
                    batch_id=batch.batch_id,
                    attempts=attempt,
                    remote_head=None,
                    commit_sha=None,
                    added=0,
                    remaining=len(batch.event_ids),
                    conflicts=conflicts,
                    recovery_path=recovery,
                )
            commit_sha: str | None = None
            delivery_status = "already_delivered" if not plan.new_lines else "delivered"
            if plan.new_lines:
                events_path = tmp / SHARED_LOG_REL_PATH
                events_path.parent.mkdir(parents=True, exist_ok=True)
                separator = b""
                if events_path.exists() and events_path.stat().st_size and not events_path.read_bytes().endswith(b"\n"):
                    separator = b"\n"
                with events_path.open("ab") as handle:
                    handle.write(separator + b"".join(line + b"\n" for line in plan.new_lines))
                try:
                    await build_scratch_snapshot(
                        [raw for raw, _ in remote_log] + plan.new_lines,
                        scratch_dir=self.outbox.root / "scratch" / str(uuid.uuid4()),
                        dest=tmp / "sdd" / "ledger" / "issues.jsonl",
                    )
                except WikiStoreBusy:
                    recovery = await self._remove_if_clean(tmp)
                    return LedgerDeliveryReport(
                        status="pending",
                        batch_id=batch.batch_id,
                        attempts=attempt,
                        remote_head=None,
                        commit_sha=None,
                        added=0,
                        remaining=len(batch.event_ids),
                        error_code="index-busy",
                        recovery_path=recovery,
                    )
                intents = await asyncio.to_thread(self._stage_group_intents, tmp, remote_events, plan.new_events)
                staged = (*ALLOWLIST, *(path.relative_to(tmp).as_posix() for path in intents))
                committed = await _git("add", "--", *staged, cwd=tmp)
                if committed.returncode != 0:
                    recovery = await self._remove_if_clean(tmp)
                    return LedgerDeliveryReport(
                        status="pending",
                        batch_id=batch.batch_id,
                        attempts=attempt,
                        remote_head=None,
                        commit_sha=None,
                        added=0,
                        remaining=len(batch.event_ids),
                        error_code="push-failed",
                        recovery_path=recovery,
                    )
                committed = await _git("commit", "-m", f"sdd: ledger delivery {batch.batch_id}", cwd=tmp)
                if committed.returncode != 0:
                    recovery = await self._remove_if_clean(tmp)
                    return LedgerDeliveryReport(
                        status="pending",
                        batch_id=batch.batch_id,
                        attempts=attempt,
                        remote_head=None,
                        commit_sha=None,
                        added=0,
                        remaining=len(batch.event_ids),
                        error_code="push-failed",
                        recovery_path=recovery,
                    )
                head = await _git("rev-parse", "HEAD", cwd=tmp)
                parent = await _git("rev-parse", "HEAD^", cwd=tmp)
                changed = await _git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD", cwd=tmp)
                status = await _git("status", "--porcelain", cwd=tmp)
                hashes_match = True
                for path in staged:
                    tree_hash = await _git("rev-parse", f"HEAD:{path}", cwd=tmp)
                    if not (tmp / path).exists():  # a settled deferral: it must be gone from the commit too
                        hashes_match = hashes_match and tree_hash.returncode != 0
                        continue
                    disk_hash = await _git("hash-object", str(tmp / path), cwd=tmp)
                    hashes_match = (
                        hashes_match
                        and tree_hash.returncode == 0
                        and disk_hash.returncode == 0
                        and tree_hash.stdout.strip() == disk_hash.stdout.strip()
                    )
                changed_paths = {path for path in changed.stdout.splitlines() if path}
                if (
                    head.returncode != 0
                    or parent.returncode != 0
                    or parent.stdout.strip() != base_sha
                    or not changed_paths.issubset(staged)
                    or status.stdout.strip()
                    or not hashes_match
                ):
                    return LedgerDeliveryReport(
                        status="pending",
                        batch_id=batch.batch_id,
                        attempts=attempt,
                        remote_head=None,
                        commit_sha=head.stdout.strip() if head.returncode == 0 else None,
                        added=0,
                        remaining=len(batch.event_ids),
                        error_code="hook-mutated-commit",
                        recovery_path=str(tmp),
                    )
                commit_sha = head.stdout.strip()
                pushed = await _git("push", self.remote, "HEAD:refs/heads/dev", cwd=tmp)
                if pushed.returncode != 0:
                    if any(marker in pushed.stderr.lower() for marker in _NON_FF_MARKERS):
                        await self._remove_if_clean(tmp)
                        return None
                    return LedgerDeliveryReport(
                        status="pending",
                        batch_id=batch.batch_id,
                        attempts=attempt,
                        remote_head=None,
                        commit_sha=commit_sha,
                        added=len(plan.new_lines),
                        remaining=len(batch.event_ids),
                        error_code="push-failed",
                        recovery_path=str(tmp),
                    )
            refreshed = await _git("fetch", self.remote, self.branch, cwd=tmp)
            checked_out = await _git("checkout", "--detach", f"{self.remote}/{self.branch}", cwd=tmp)
            if refreshed.returncode != 0 or checked_out.returncode != 0:
                return LedgerDeliveryReport(
                    status="pending",
                    batch_id=batch.batch_id,
                    attempts=attempt,
                    remote_head=None,
                    commit_sha=commit_sha,
                    added=len(plan.new_lines),
                    remaining=len(batch.event_ids),
                    error_code="push-failed",
                    recovery_path=str(tmp),
                )
            try:
                verified_log = await asyncio.to_thread(read_logical_log, tmp)
            except StrictLedgerReadError:
                return LedgerDeliveryReport(
                    status="pending",
                    batch_id=batch.batch_id,
                    attempts=attempt,
                    remote_head=None,
                    commit_sha=commit_sha,
                    added=len(plan.new_lines),
                    remaining=len(batch.event_ids),
                    error_code="verify-failed",
                    recovery_path=str(tmp),
                )
            verified_by_id = {event.event_id: _canonical(event) for _, event in verified_log}
            # Redundant closes and unclaims were deliberately not appended; verify only the rest.
            skipped = set(plan.skipped_event_ids)
            delivered_events = [event for event in sealed.events if event.event_id not in skipped]
            expected = {event.event_id: _canonical(event) for event in delivered_events}
            if any(verified_by_id.get(event_id) != canonical for event_id, canonical in expected.items()):
                return LedgerDeliveryReport(
                    status="pending",
                    batch_id=batch.batch_id,
                    attempts=attempt,
                    remote_head=None,
                    commit_sha=commit_sha,
                    added=len(plan.new_lines),
                    remaining=len(batch.event_ids),
                    error_code="push-failed",
                    recovery_path=str(tmp),
                )
            self._published = True
            remote_head_result = await _git("rev-parse", "HEAD", cwd=tmp)
            remote_head = remote_head_result.stdout.strip()
            verified_digest = hashlib.sha256(
                "".join(f"{event.event_id}\0{_canonical(event)}\n" for event in delivered_events).encode("utf-8")
            ).hexdigest()
            await self.outbox.acknowledge(
                batch,
                remote_head=remote_head,
                verified_digest=verified_digest,
                skipped_event_ids=plan.skipped_event_ids,
            )
            remaining_status = await self.outbox.status(known_ids=set(verified_by_id))
            # The receipt above already removed this batch from ``pending_events``.
            remaining = int(remaining_status["pending_events"]) + int(remaining_status["unsealed_events"])
            self.logger.info("ledger delivery attempt=%d base=%s added=%d", attempt, base_sha, len(plan.new_lines))
            recovery = await self._remove_if_clean(tmp)
            return LedgerDeliveryReport(
                status=delivery_status,
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=remote_head,
                commit_sha=commit_sha,
                added=len(plan.new_lines),
                remaining=remaining,
                skipped=plan.skipped_event_ids,
                recovery_path=recovery,
            )
        except StrictLedgerReadError:
            return LedgerDeliveryReport(
                status="conflict",
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="invalid-content",
                recovery_path=str(tmp),
            )
        except Exception:  # noqa: BLE001 — never leak the owned worktree; the batch stays pending
            self.logger.exception("ledger delivery attempt %d of %s failed", attempt, batch.batch_id)
            try:
                recovery = await self._remove_if_clean(tmp)
            except Exception:  # noqa: BLE001 — best effort; keep the tree as the recovery path
                recovery = str(tmp)
            return LedgerDeliveryReport(
                status="pending",
                batch_id=batch.batch_id,
                attempts=attempt,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=len(batch.event_ids),
                error_code="unexpected-error",
                recovery_path=recovery,
            )

    async def check_feature_diff(self, feature_ref: str) -> list[str]:
        """List canonical ledger paths changed since merge-base with origin/dev; never edit them."""
        base = await _git("merge-base", f"{self.remote}/{self.branch}", feature_ref, cwd=self.repo_root)
        if base.returncode != 0:
            raise IntegrationError("merge-base-failed")
        changed = await _git(
            "diff", "--name-only", base.stdout.strip(), feature_ref, "--", *ALLOWLIST, cwd=self.repo_root
        )
        if changed.returncode != 0:
            raise IntegrationError("feature-diff-failed")
        return sorted(path for path in changed.stdout.splitlines() if path)
