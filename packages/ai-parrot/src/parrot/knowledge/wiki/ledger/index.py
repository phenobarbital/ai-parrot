"""LedgerIndex — materialized query view over ``events.jsonl`` backed by ``LedgerStore``.

Reduces durable ledger events into ``WikiPageRecord`` rows and edges (spec §3
Module 5), persists a sync cursor so ``sync()`` resumes from the tail instead
of rescanning the whole log, and implements the one atomic writer-side
guarantee the ledger needs: "first claim in log order wins".

All SQLite transaction/busy-timeout handling is delegated to
:class:`~parrot.knowledge.wiki.ledger.store.LedgerStore` (FEAT-557 policy);
this module never issues ``BEGIN``/``COMMIT``/``ROLLBACK`` itself.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from parrot.knowledge.wiki.ledger.events import (
    IssueAcknowledgedPayload,
    IssueClaimedPayload,
    IssueClosedPayload,
    IssueLinkedPayload,
    IssueOpenedPayload,
    IssueUnclaimedPayload,
    LedgerEvent,
)
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
from parrot.knowledge.wiki.ledger.resolution_models import GuardedMutationResult, IssueExpectation
from parrot.knowledge.wiki.ledger.store import LedgerCursorInvalid
from parrot.knowledge.wiki.store import WikiPageRecord
from parrot.knowledge.wiki.timing import emit_timing, timing_outcome

if TYPE_CHECKING:  # pragma: no cover - typing only
    import aiosqlite

    from parrot.knowledge.wiki.ledger.store import LedgerStore

logger = logging.getLogger(__name__)


def _emit_timing(store: "LedgerStore", phase: str, started: float, outcome: str, **counts: int | bool) -> None:
    """Emit an opt-in ``ledger.sync`` timing record (see :mod:`parrot.knowledge.wiki.timing`)."""
    emit_timing("ledger.sync", phase, started, outcome, db_name=store.db_path.name, **counts)


class ClaimHeldByOther(Exception):
    """A close/unclaim was refused because another actor holds the issue's claim.

    Raised by :meth:`LedgerIndex.close_issue` and :meth:`LedgerIndex.unclaim_issue`
    when the issue is ``claimed`` by an actor other than the caller and ``force``
    was not passed — so one session can no longer close or release an issue a
    parallel session claimed (issue:5439a91953a4).

    Attributes:
        issue_id: The issue whose claim is held.
        claimed_by: The actor holding the claim.
        actor: The actor whose close/unclaim was refused.
    """

    def __init__(self, issue_id: str, claimed_by: str, actor: str) -> None:
        self.issue_id = issue_id
        self.claimed_by = claimed_by
        self.actor = actor
        super().__init__(f"{issue_id} is claimed by {claimed_by!r}, not {actor!r}; pass force to override")


def _check_claim_owner(issue_id: str, state: dict[str, Any], actor: str, force: bool) -> None:
    """Raise :class:`ClaimHeldByOther` when ``state`` is claimed by someone other than ``actor``.

    Args:
        issue_id: Issue being closed or unclaimed.
        state: The issue's current materialized state.
        actor: Actor attempting the write.
        force: When true, the check is skipped (an explicit, deliberate override).

    Raises:
        ClaimHeldByOther: The issue is ``claimed`` by a different actor and ``force`` is false.
    """
    claimed_by = state.get("claimed_by")
    if force or state.get("status") != "claimed" or not claimed_by or claimed_by == actor:
        return
    raise ClaimHeldByOther(issue_id, claimed_by, actor)


_TERMINAL_STATUSES = ("closed", "superseded")


def _is_guarded(event: LedgerEvent) -> bool:
    """Return whether a close/unclaim carries guard metadata (FEAT-1031)."""
    return event.kind in ("issue.closed", "issue.unclaimed") and (
        event.payload.get("operation_id") is not None or event.payload.get("expected") is not None
    )


def _read_guard(event: LedgerEvent) -> tuple[str, IssueExpectation]:
    """Return ``(operation_id, expected)`` of a guarded event.

    Raises:
        ValueError: The payload is invalid, e.g. a half-specified guard.
    """
    model = IssueClosedPayload if event.kind == "issue.closed" else IssueUnclaimedPayload
    payload = model(**event.payload)
    if payload.operation_id is None or payload.expected is None:
        raise ValueError("event carries no guard")
    return payload.operation_id, payload.expected


def _guard_matches(state: dict[str, Any], expected: IssueExpectation) -> bool:
    """Compare an issue state with an expectation; an unknown revision never matches."""
    return (
        state.get("status") == expected.status
        and state.get("lifecycle_event_id") == expected.lifecycle_event_id
        and state.get("claimed_by") == expected.claimed_by
    )


def _operation_applied(state: dict[str, Any], event: LedgerEvent) -> bool:
    """Return whether this exact guarded operation already changed ``state``."""
    applied = state.get("applied_operations", {}).get(event.payload.get("operation_id"))
    return bool(applied) and applied["kind"] == event.kind


def _apply_transition(state: dict[str, Any], event: LedgerEvent) -> bool:
    """Reduce one lifecycle event into ``state``; shared by live, derivation and delivery replay.

    ``lifecycle_event_id`` advances only when the status actually changes. A
    guarded event whose expectation does not match leaves ``state`` untouched.

    Args:
        state: Mutable issue state of an already opened issue.
        event: A claimed, unclaimed, closed or superseded event.

    Returns:
        ``True`` when the state must be written back.
    """
    status = state.get("status")
    operation_id: str | None = None
    if _is_guarded(event):
        try:
            operation_id, expected = _read_guard(event)
        except ValueError:
            logger.warning("Ignoring %s with an invalid guard for %s", event.kind, event.subject)
            return False
        if operation_id in state.get("applied_operations", {}) or status in _TERMINAL_STATUSES:
            return False
        if not _guard_matches(state, expected):
            return False

    if event.kind == "issue.claimed":
        if status != "open":
            return False
        state.update(status="claimed", claimed_by=event.payload.get("claimed_by"))
        changed = True
    elif event.kind == "issue.unclaimed":
        if status != "claimed":
            return False
        state.update(status="open", claimed_by=None)
        changed = True
    elif event.kind == "issue.closed":
        # A legacy unguarded re-close still overwrites the evidence, without a new revision.
        changed = status != "closed"
        state.update(
            status="closed",
            closed_by=event.payload.get("closed_by"),
            closed_reason=event.payload.get("reason"),
            resolved_by=event.payload.get("resolved_by"),
        )
    elif event.kind == "issue.superseded":
        changed = status != "superseded"
        state["status"] = "superseded"
    else:
        return False

    if changed:
        state["lifecycle_event_id"] = event.event_id
    if operation_id is not None:
        state.setdefault("applied_operations", {})[operation_id] = {"event_id": event.event_id, "kind": event.kind}
    return True


def _replay_issue(events: list[LedgerEvent], issue_id: str, before: str | None) -> dict[str, Any] | None:
    """Replay one issue's history up to (excluding) ``before``; ``None`` when it has no opening."""
    state: dict[str, Any] | None = None
    for event in events:
        if before is not None and event.event_id == before:
            break
        if event.subject != issue_id:
            continue
        if event.kind == "issue.opened":
            if state is None:
                state = {"status": "open", "claimed_by": None, "lifecycle_event_id": event.event_id}
        elif state is not None:
            _apply_transition(state, event)
    return state


# An issue page's ``body`` column carries a machine-readable state header —
# a single-line JSON object wrapped in an HTML comment — followed by a
# human-readable rendering. Reading and writing always go through the same
# encode/decode pair below so the two representations can never drift apart.
_STATE_PREFIX = "<!--ledger-state "
_STATE_SUFFIX = "-->"


def _encode_issue_body(state: dict[str, Any]) -> str:
    """Serialize issue ``state`` into the page ``body`` column.

    Args:
        state: Full issue state dict (title, status, kind, severity, …).

    Returns:
        A body string carrying the JSON state header plus a human-readable
        rendering of the title and free-text body.
    """
    header = f"{_STATE_PREFIX}{json.dumps(state, sort_keys=True)}{_STATE_SUFFIX}"
    human = f"# {state.get('title', '')}\n\n{state.get('body', '')}"
    return f"{header}\n\n{human}"


def _decode_issue_body(body: str | None) -> dict[str, Any] | None:
    """Parse the JSON state header out of a ``body`` column value.

    Args:
        body: Raw ``pages.body`` value, or ``None``.

    Returns:
        The decoded state dict, or ``None`` when ``body`` does not carry a
        recognizable ledger state header (missing page, corrupt row, …).
    """
    if not body or not body.startswith(_STATE_PREFIX):
        return None
    # The header is always the first line; search only there so that a
    # literal "-->" inside the JSON payload (e.g. Mermaid syntax "A-->B")
    # does not trick find() into truncating the header early.
    first_line, _, _ = body.partition("\n")
    end = first_line.rfind(_STATE_SUFFIX)
    if end == -1:
        return None
    raw = first_line[len(_STATE_PREFIX) : end].strip()
    try:
        decoded = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Malformed ledger issue state header, treating page as absent.")
        return None
    return decoded if isinstance(decoded, dict) else None


class LedgerIndex:
    """Materialized query view over the event log backed by ``LedgerStore``."""

    def __init__(self, store: "LedgerStore", log: LedgerLog) -> None:
        """Initialize the index with its underlying wiki store and event log.

        Args:
            store: ``LedgerStore`` instance opened against ``ledger.db``.
            log: ``LedgerLog`` instance opened against ``events.jsonl``.
        """
        self.store = store
        self.log = log

    # ------------------------------------------------------------------
    # Reducer
    # ------------------------------------------------------------------

    async def apply_event(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Apply one event's reduction rule inside an existing connection/transaction.

        Args:
            event: Event to reduce.
            conn: Connection inside an open ``LedgerStore`` write transaction.
        """
        if event.kind == "issue.opened":
            await self._apply_issue_opened(event, conn)
        elif event.kind == "issue.claimed":
            await self._apply_issue_claimed(event, conn)
        elif event.kind == "issue.acknowledged":
            await self._apply_issue_acknowledged(event, conn)
        elif event.kind == "issue.closed":
            await self._apply_issue_closed(event, conn)
        elif event.kind == "issue.superseded":
            await self._apply_issue_superseded(event, conn)
        elif event.kind == "issue.unclaimed":
            await self._apply_issue_unclaimed(event, conn)
        elif event.kind == "issue.linked":
            await self._apply_issue_linked(event, conn)
        # task.*, spec.*, insight.* reduction is out of this task's scope
        # (Modules 7/8/12); unknown kinds are ignored rather than raising so
        # replay never breaks on a future event kind it doesn't own yet.

    async def _read_issue(self, conn: "aiosqlite.Connection", issue_id: str) -> dict[str, Any] | None:
        """Read and decode an issue's current state, if the page exists."""
        async with conn.execute("SELECT body FROM pages WHERE concept_id = ?", (issue_id,)) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        return _decode_issue_body(row[0])

    async def _write_issue(
        self,
        conn: "aiosqlite.Connection",
        issue_id: str,
        state: dict[str, Any],
        actor: str,
        ts: str,
    ) -> None:
        """Upsert an issue page from its full state dict."""
        body_text = state.get("body", "") or ""
        summary = body_text[:200] + ("..." if len(body_text) > 200 else "")
        page = WikiPageRecord(
            concept_id=issue_id,
            title=state.get("title", ""),
            category="issue",
            summary=summary,
            body=_encode_issue_body(state),
            source_id=None,
            token_count=0,
            origin="ledger",
            asserted_by=actor,
            updated_at=ts,
        )
        await self.store.upsert_pages_in(conn, [page])

    async def _apply_issue_opened(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Create a new issue page, or fold a duplicate open into an edge only."""
        payload = IssueOpenedPayload(**event.payload)
        issue_id = event.subject

        existing = await self._read_issue(conn, issue_id)
        if existing is not None:
            # Dedup (compute_issue_id collision): no-op except the edge.
            await self.store.add_edges_in(conn, [(issue_id, payload.discovered_from, "discovered-from", "asserted")])
            return

        state: dict[str, Any] = {
            "title": payload.title,
            "body": payload.body,
            "kind": payload.kind,
            "severity": payload.severity,
            "status": "open",
            "acknowledged": False,
            "discovered_from": payload.discovered_from,
            "about": list(payload.about),
            "claimed_by": None,
            "closed_by": None,
            "closed_reason": None,
            "resolved_by": None,
            "lifecycle_event_id": event.event_id,
        }
        await self._write_issue(conn, issue_id, state, event.actor, event.ts)

        edges = [(issue_id, payload.discovered_from, "discovered-from", "asserted")]
        for target in payload.about:
            edges.append((issue_id, target, "about", "asserted"))
        await self.store.add_edges_in(conn, edges)

    async def _apply_issue_claimed(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Claim an open issue; a non-open issue makes this a no-op (first claim wins)."""
        payload = IssueClaimedPayload(**event.payload)
        state = await self._read_issue(conn, event.subject)
        if state is None or not _apply_transition(state, event):
            return
        await self._write_issue(conn, event.subject, state, event.actor, event.ts)
        await self.store.add_edges_in(conn, [(event.subject, payload.claimed_by, "claimed-by", "asserted")])

    async def _apply_issue_acknowledged(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Set ``acknowledged=True`` without changing status; ignored once closed/superseded."""
        payload = IssueAcknowledgedPayload(**event.payload)
        state = await self._read_issue(conn, event.subject)
        if state is None or state.get("status") in ("closed", "superseded"):
            return
        state["acknowledged"] = True
        await self._write_issue(conn, event.subject, state, event.actor, event.ts)
        await self.store.add_edges_in(conn, [(event.subject, payload.acknowledged_by, "acknowledged-by", "asserted")])

    async def _apply_issue_closed(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Close an issue, recording the resolver and reason."""
        if not _is_guarded(event):
            IssueClosedPayload(**event.payload)  # a malformed legacy payload still fails replay
        await self._apply_lifecycle(event, conn)

    async def _apply_issue_superseded(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Mark an issue superseded."""
        await self._apply_lifecycle(event, conn)

    async def _apply_issue_unclaimed(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Revert ``claimed -> open`` and clear ``claimed_by``; any other status is a no-op.

        Reverse of :meth:`_apply_issue_claimed` (FEAT-572 Module 2): a page that is
        ``open``, ``closed``, ``superseded`` or missing is left untouched.
        """
        if not _is_guarded(event):
            IssueUnclaimedPayload(**event.payload)
        if await self._apply_lifecycle(event, conn):
            actor = event.payload["unclaimed_by"]
            await self.store.add_edges_in(conn, [(event.subject, actor, "unclaimed-by", "asserted")])

    async def _apply_lifecycle(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> bool:
        """Apply :func:`_apply_transition` to the stored page; return whether it was written."""
        state = await self._read_issue(conn, event.subject)
        if state is None:
            return False
        if _is_guarded(event) and not state.get("lifecycle_event_id"):
            state["lifecycle_event_id"] = await self._derive_revision(event.subject, state, before=event.event_id)
        if not _apply_transition(state, event):
            return False
        await self._write_issue(conn, event.subject, state, event.actor, event.ts)
        return True

    async def _derive_revision(self, issue_id: str, state: dict[str, Any], before: str | None = None) -> str | None:
        """Derive a legacy row's lifecycle ID from a strict read of the local log.

        Args:
            issue_id: Issue whose history is replayed.
            state: Materialized state the replay must agree with.
            before: Stop before this event ID (used while that event is being applied).

        Returns:
            The last effective lifecycle event ID, or ``None`` when the history is
            unreadable, incomplete or disagrees with ``state``.
        """
        # Imported here: outbox -> shared_log -> coder_suspensions -> service imports this module.
        from parrot.knowledge.wiki.ledger.outbox import StrictLedgerReadError, read_strict_events

        try:
            history = await asyncio.to_thread(read_strict_events, Path(self.log.path))
        except (StrictLedgerReadError, OSError) as exc:
            logger.warning("Ledger history of %s is unavailable: %s", issue_id, exc)
            return None
        if history.truncated_tail:
            return None
        replayed = _replay_issue(history.events, issue_id, before)
        if replayed is None or any(replayed.get(key) != state.get(key) for key in ("status", "claimed_by")):
            return None
        return replayed["lifecycle_event_id"]

    async def _cached_revision(self, conn: "aiosqlite.Connection", issue_id: str, state: dict[str, Any]) -> str | None:
        """Return ``state``'s lifecycle ID, deriving and caching it for a pre-upgrade row."""
        if state.get("lifecycle_event_id"):
            return state["lifecycle_event_id"]
        revision = await self._derive_revision(issue_id, state)
        if revision is None:
            return None
        state["lifecycle_event_id"] = revision
        async with conn.execute("SELECT asserted_by, updated_at FROM pages WHERE concept_id = ?", (issue_id,)) as cur:
            actor, updated_at = await cur.fetchone()
        # Caching is not a transition: the page keeps its writer and age.
        await self._write_issue(conn, issue_id, state, actor, updated_at)
        return revision

    async def _apply_issue_linked(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Store the external-tracker link on the issue state under ``external`` (FEAT-986).

        Pure: no I/O besides the page write. The issue ``status`` never changes.
        A missing page is a no-op; the first link in log order wins; a later event
        with the same key only merges ``done`` and fills a null ``parent_key``.
        """
        payload = IssueLinkedPayload(**event.payload)
        state = await self._read_issue(conn, event.subject)
        if state is None:
            return
        current = state.get("external")
        if not current:
            state["external"] = payload.model_dump()
        elif current.get("key") == payload.key:
            merged = dict(current)
            merged["done"] = bool(merged.get("done")) or payload.done
            if merged.get("parent_key") is None and payload.parent_key is not None:
                merged["parent_key"] = payload.parent_key
            state["external"] = merged
        else:
            return  # R-d: a different key never replaces the first link
        await self._write_issue(conn, event.subject, state, event.actor, event.ts)

    # ------------------------------------------------------------------
    # Cursor / replay
    # ------------------------------------------------------------------

    @staticmethod
    async def _write_cursor(conn: "aiosqlite.Connection", line_start: int, event_id: str) -> None:
        """Persist ``(offset, last_event_id)`` — offset is the START of ``event_id``'s own line."""
        await conn.execute(
            "INSERT OR REPLACE INTO ledger_state (key, value) VALUES ('cursor_offset', ?)",
            (str(line_start),),
        )
        await conn.execute(
            "INSERT OR REPLACE INTO ledger_state (key, value) VALUES ('last_event_id', ?)",
            (event_id,),
        )

    async def sync(self, conn: "aiosqlite.Connection | None" = None) -> int:
        """Skip writer acquisition only for a validated standalone no-op.

        Args:
            conn: An already-open write connection (reused by ``claim_issue``);
                when ``None``, a dedicated ``ledger.sync`` transaction is opened.

        Returns:
            Number of events applied.
        """
        if conn is not None:
            applied, _offset, _event_id = await self._sync_locked(conn)
            return applied

        probe_started = time.perf_counter()
        try:
            try:
                first_cursor = await self.store.read_cursor()
            except LedgerCursorInvalid:
                pass
            else:
                probe_result = await asyncio.to_thread(self.log.probe_cursor, *first_cursor)
                if probe_result == "current":
                    try:
                        if first_cursor == await self.store.read_cursor():
                            _emit_timing(self.store, "sync_probe", probe_started, "success", fast_path=True)
                            return 0
                    except LedgerCursorInvalid:
                        pass
        except BaseException as exc:
            _emit_timing(self.store, "sync_probe", probe_started, timing_outcome(exc), fast_path=False)
            raise
        _emit_timing(self.store, "sync_probe", probe_started, "success", fast_path=False)

        async with self.store.ledger_transaction("ledger.sync") as new_conn:
            applied, _offset, _event_id = await self._sync_locked(new_conn)
            return applied

    async def _sync_locked(self, conn: "aiosqlite.Connection") -> tuple[int, int, str | None]:
        """Read this transaction's cursor and explicitly rebuild malformed state.

        The ``replay`` timing record is inclusive of this locked reduction only.
        Chained claim replay remains outside this method, so it is not counted twice.

        Returns:
            ``(applied_count, cursor_offset, cursor_event_id)`` reflecting
            where replay stopped — always the current tip, whether or not
            anything was actually applied (unchanged cursor when nothing
            new was found). The cursor is already persisted for this
            connection's transaction when ``applied_count > 0``.
        """
        replay_started = time.perf_counter()
        try:
            try:
                offset, last_event_id = await self.store.read_cursor_in(conn)
            except LedgerCursorInvalid:
                try:
                    logger.warning("Ledger cursor is invalid; rebuilding the materialized ledger projection.")
                except BaseException:
                    pass
                result = await self._rebuild_locked_with_cursor(conn)
            else:
                result = await self._apply_from(conn, offset, last_event_id)
        except BaseException as exc:
            _emit_timing(self.store, "replay", replay_started, timing_outcome(exc))
            raise
        _emit_timing(self.store, "replay", replay_started, "success", applied_events=result[0])
        return result

    async def _apply_from(
        self, conn: "aiosqlite.Connection", offset: int, last_event_id: str | None
    ) -> tuple[int, int, str | None]:
        """Validate ``(offset, last_event_id)`` against the log, then apply forward to the tip.

        Never re-reads the cursor from storage — callers (like
        :meth:`claim_issue`) that need to continue a scan from a position
        established earlier IN THE SAME transaction pass it in directly so
        the cursor remains visible within the caller's transaction.

        Returns:
            ``(applied_count, cursor_offset, cursor_event_id)``. The
            cursor is persisted (via ``_write_cursor``) only when
            ``applied_count > 0``; callers doing a second, chained pass
            (``claim_issue``) persist the final combined result themselves.
        """
        # `LedgerLog.iter_events` does blocking file I/O (plain `open()` +
        # `readline()`) — reading it off-thread keeps this coroutine from
        # blocking the event loop other concurrent agent sessions share
        # (e.g. via the MCP server). The whole tail is materialized in one
        # thread hop rather than per-line, since the loop below interleaves
        # each event with `await self.apply_event(...)` (async DB work) and
        # can't run inside the same thread-pool call.
        events_list: list[tuple[LedgerEvent, int]] = await asyncio.to_thread(
            lambda: list(self.log.iter_events(from_offset=offset))
        )
        events = iter(events_list)

        if last_event_id is not None:
            try:
                first_event, _first_line_start = next(events)
            except StopIteration:
                first_event = None
            if first_event is None or first_event.event_id != last_event_id:
                # The event the cursor points at is gone or changed — the log
                # is no longer contiguous with what we last saw. Full rebuild.
                # `_rebuild_locked` returns its own resulting cursor directly,
                # preserving this transaction's uncommitted state.
                return await self._rebuild_locked_with_cursor(conn)
            # first_event matches what we last applied; it is not reapplied.
        elif offset != 0:
            # A stored offset without a last_event_id is not a valid cursor.
            return await self._rebuild_locked_with_cursor(conn)

        applied = 0
        cursor_line_start = offset
        cursor_event_id = last_event_id
        for event, line_start in events:
            await self.apply_event(event, conn)
            applied += 1
            cursor_line_start = line_start
            cursor_event_id = event.event_id

        if applied:
            await self._write_cursor(conn, cursor_line_start, cursor_event_id)
        return applied, cursor_line_start, cursor_event_id

    async def rebuild(self) -> int:
        """Wipe pages/edges/ledger_state and replay the entire event log from offset 0.

        Returns:
            Number of events applied.
        """
        async with self.store.ledger_transaction("ledger.rebuild") as conn:
            return await self._rebuild_locked(conn)

    async def _rebuild_locked(self, conn: "aiosqlite.Connection") -> int:
        """Do the actual rebuild work inside an already-open write transaction."""
        applied, _offset, _event_id = await self._rebuild_locked_with_cursor(conn)
        return applied

    async def _rebuild_locked_with_cursor(self, conn: "aiosqlite.Connection") -> tuple[int, int, str | None]:
        """Do the rebuild work and return the resulting cursor directly.

        Used by :meth:`_apply_from` so a caller chaining a second pass in
        the same transaction (``claim_issue``) keeps its resulting cursor
        without a redundant read.
        """
        await conn.execute("DELETE FROM pages")
        await conn.execute("DELETE FROM edges")
        await conn.execute("DELETE FROM ledger_state")

        # See `_apply_from`'s comment: materialize off-thread, then apply
        # in-loop so each event can still `await` its DB write.
        events_list: list[tuple[LedgerEvent, int]] = await asyncio.to_thread(
            lambda: list(self.log.iter_events(from_offset=0))
        )

        applied = 0
        cursor_line_start = 0
        cursor_event_id: str | None = None
        for event, line_start in events_list:
            await self.apply_event(event, conn)
            applied += 1
            cursor_line_start = line_start
            cursor_event_id = event.event_id

        if applied:
            await self._write_cursor(conn, cursor_line_start, cursor_event_id)
        return applied, cursor_line_start, cursor_event_id

    async def _append_durably(self, event: LedgerEvent) -> tuple[str, int]:
        """Drain a dispatched append/fsync before propagating cancellation.

        Delegates to :func:`~parrot.knowledge.wiki.ledger.log.append_durably` (FEAT-919); kept as a
        method so claim, close and unclaim share one seam.

        Args:
            event: The event to durably append to the ledger log.

        Returns:
            The event id and informational byte offset returned by the log.

        Raises:
            asyncio.CancelledError: If the caller is cancelled after the append
                is dispatched. The append is still drained before cancellation
                is re-raised.
        """
        return await append_durably(self.log, event)

    # ------------------------------------------------------------------
    # Atomic claim
    # ------------------------------------------------------------------

    async def claim_issue(self, issue_id: str, claimed_by: str) -> bool:
        """Atomically claim an open issue.

        Runs entirely under one ``store.ledger_transaction("ledger.claim")``:

        1. ``sync(conn)`` — catch up with events other writers appended
           since our last read.
        2. Check ``status == "open"`` — otherwise return ``False`` without
           appending anything (first claim in log order wins).
        3. Append ``issue.claimed`` to the log.
        4. Apply forward from where step 1 stopped, all the way to
           whatever is now the log tip, and advance the cursor to that —
           never to just this event's own reported offset (see note below)
           — then commit.

        A ``WikiStoreBusy`` raised while acquiring the transaction propagates
        unchanged and unwinds before step 3 — a busy claim appends nothing.

        Step 4 deliberately does not trust ``LedgerLog.append()``'s own
        returned offset as the new cursor position. That offset is computed
        via a separate ``lseek`` then ``write``, which is not atomic across
        processes — a concurrent writer's own append can land in between,
        so this event's *reported* offset can be earlier than another
        event's *actual* file position. Setting the cursor from a single
        event's self-reported offset could then jump the cursor past that
        concurrent event without ever applying it. Re-scanning forward from
        step 1's stopping point to the tip instead means "the tip" is
        whatever is physically in the file when we look, including any
        such concurrent append — nothing is skipped.

        Args:
            issue_id: Issue to claim, e.g. ``issue:3f8a1c9e``.
            claimed_by: Claimant identifier, e.g. ``task:TASK-3205``.

        Returns:
            ``True`` if this call claimed the issue, ``False`` if it was
            already claimed or closed/superseded.
        """
        async with self.store.ledger_transaction("ledger.claim") as conn:
            _applied, offset, last_event_id = await self._sync_locked(conn)

            state = await self._read_issue(conn, issue_id)
            if state is None or state.get("status") != "open":
                return False

            event = LedgerEvent(
                kind="issue.claimed",
                subject=issue_id,
                actor=claimed_by,
                payload={"claimed_by": claimed_by},
            )
            # LedgerLog.append() is a blocking syscall sequence
            # (open/lseek/write/fsync) — off-thread so it never blocks the
            # event loop while this transaction is held open.
            await self._append_durably(event)
            await self._apply_from(conn, offset, last_event_id)
            return True

    async def close_issue(
        self, issue_id: str, actor: str, reason: str, resolved_by: str | None = None, force: bool = False
    ) -> bool:
        """Atomically close an open or claimed issue.

        Same atomic pattern as :meth:`claim_issue`: sync, check, append,
        re-apply — all under one ``ledger_transaction``, so a busy sync
        cannot leave the read stale. A ``claimed`` issue closes only for its
        claimant unless ``force`` is set; the check runs inside the same
        transaction, so it cannot race a concurrent claim.

        Args:
            issue_id: Issue to close, e.g. ``issue:3f8a1c9e``.
            actor: Actor closing the issue, e.g. ``agent:sdd-fix``.
            reason: Reason for closing.
            resolved_by: Evidence ref, e.g. ``commit:<sha>`` or ``task:TASK-<NNN>``.
            force: Close even when another actor holds the claim (deliberate hand-off,
                e.g. ``/sdd-done`` closing an issue a ``/sdd-fix`` session claimed).

        Returns:
            ``True`` if this call closed the issue, ``False`` if it was
            missing, already closed, or superseded.

        Raises:
            ClaimHeldByOther: The issue is claimed by another actor and ``force`` is false.
        """
        async with self.store.ledger_transaction("ledger.close") as conn:
            _applied, offset, last_event_id = await self._sync_locked(conn)

            state = await self._read_issue(conn, issue_id)
            if state is None or state.get("status") not in ("open", "claimed"):
                logger.warning(
                    "Refusing issue.closed for %s: missing or status=%r",
                    issue_id,
                    state and state.get("status"),
                )
                return False
            _check_claim_owner(issue_id, state, actor, force)

            payload: dict[str, Any] = {"reason": reason, "closed_by": actor}
            if resolved_by is not None:
                payload["resolved_by"] = resolved_by
            event = LedgerEvent(kind="issue.closed", subject=issue_id, actor=actor, payload=payload)
            await self._append_durably(event)
            await self._apply_from(conn, offset, last_event_id)
            return True

    async def unclaim_issue(self, issue_id: str, actor: str, reason: str, force: bool = False) -> bool:
        """Atomically unclaim a claimed issue, returning it to the ready pool.

        Same atomic pattern as :meth:`claim_issue`/:meth:`close_issue`. Only the
        claimant may release a claim unless ``force`` is set.

        Args:
            issue_id: Issue to unclaim, e.g. ``issue:3f8a1c9e``.
            actor: Actor releasing the claim.
            reason: Reason for unclaiming.
            force: Release even when another actor holds the claim (e.g. a stale claim).

        Returns:
            ``True`` if this call unclaimed the issue, ``False`` if it was
            not in ``claimed`` status.

        Raises:
            ClaimHeldByOther: The issue is claimed by another actor and ``force`` is false.
        """
        async with self.store.ledger_transaction("ledger.unclaim") as conn:
            _applied, offset, last_event_id = await self._sync_locked(conn)

            state = await self._read_issue(conn, issue_id)
            if state is None or state.get("status") != "claimed":
                return False
            _check_claim_owner(issue_id, state, actor, force)

            event = LedgerEvent(
                kind="issue.unclaimed",
                subject=issue_id,
                actor=actor,
                payload={"unclaimed_by": actor, "reason": reason},
            )
            await self._append_durably(event)
            await self._apply_from(conn, offset, last_event_id)
            return True

    # ------------------------------------------------------------------
    # Guarded resolution (FEAT-1031)
    # ------------------------------------------------------------------

    async def issue_expectation(self, issue_id: str) -> IssueExpectation:
        """Strictly sync and expose the last effective lifecycle revision.

        Args:
            issue_id: Open or claimed issue.

        Returns:
            The expectation to pass to :meth:`apply_guarded_resolution`.

        Raises:
            ValueError: The issue is unknown or terminal, or its history is unavailable.
            WikiStoreBusy: The writer lock is busy; a stale read is never returned.
        """
        async with self.store.ledger_transaction("ledger.expectation") as conn:
            await self._sync_locked(conn)
            state = await self._read_issue(conn, issue_id)
            if state is None or state.get("status") not in ("open", "claimed"):
                raise ValueError(f"{issue_id} is not an open or claimed issue")
            revision = await self._cached_revision(conn, issue_id, state)
            if revision is None:
                raise ValueError(f"lifecycle history of {issue_id} is unavailable")
            return IssueExpectation(
                status=state["status"], lifecycle_event_id=revision, claimed_by=state.get("claimed_by")
            )

    async def apply_guarded_resolution(
        self,
        issue_id: str,
        *,
        expected: IssueExpectation,
        operation_id: str,
        action: Literal["close", "unclaim"],
        actor: str,
        reason: str,
        resolved_by: str | None = None,
    ) -> GuardedMutationResult:
        """Compare and apply one close/unclaim under a single ledger transaction.

        No claimant check and no ``force``: the matching expectation is the authorization.

        Args:
            issue_id: Issue to close or release.
            expected: Status, claimant and lifecycle ID the caller observed.
            operation_id: SHA-256 identity of the operation; retries reuse it.
            action: ``"close"`` or ``"unclaim"``.
            actor: Actor applying the transition.
            reason: Reason recorded on the event.
            resolved_by: Evidence ref, only for ``"close"``.

        Returns:
            The outcome; only ``"applied"`` means this call changed the issue.

        Raises:
            ValueError: Invalid ``action``, ``operation_id`` or guard, or ``resolved_by`` on an unclaim.
        """
        model: IssueClosedPayload | IssueUnclaimedPayload
        if action == "close":
            kind = "issue.closed"
            model = IssueClosedPayload(
                reason=reason, closed_by=actor, resolved_by=resolved_by, operation_id=operation_id, expected=expected
            )
        elif action == "unclaim" and resolved_by is None:
            kind = "issue.unclaimed"
            model = IssueUnclaimedPayload(
                unclaimed_by=actor, reason=reason, operation_id=operation_id, expected=expected
            )
        else:
            raise ValueError(f"unsupported guarded action {action!r} (resolved_by is only valid for close)")
        payload = model.model_dump()
        if payload.get("resolved_by") is None:
            payload.pop("resolved_by", None)

        def result(outcome: str, event_id: str | None, detail: str) -> GuardedMutationResult:
            return GuardedMutationResult(outcome=outcome, event_id=event_id, detail=detail)

        async with self.store.ledger_transaction("ledger.guarded") as conn:
            _applied, offset, last_event_id = await self._sync_locked(conn)
            state = await self._read_issue(conn, issue_id)
            if state is None:
                return result("unknown_revision", None, f"{issue_id} has no known history")

            previous = state.get("applied_operations", {}).get(operation_id)
            if previous is not None:
                if previous["kind"] != kind:
                    return result("conflict", previous["event_id"], "operation was applied with another action")
                return result("already_applied", previous["event_id"], "operation already applied")

            revision = await self._cached_revision(conn, issue_id, state)
            status = state.get("status")
            if status in _TERMINAL_STATUSES:
                evidence = (
                    f"status={status} closed_by={state.get('closed_by')} "
                    f"reason={state.get('closed_reason')} resolved_by={state.get('resolved_by')}"
                )
                return result("already_terminal", revision, evidence)
            if revision is None:
                return result("unknown_revision", None, f"lifecycle history of {issue_id} is unavailable")
            if not _guard_matches(state, expected) or (action == "unclaim" and status != "claimed"):
                return result("conflict", None, f"expectation is stale: status={status} revision={revision}")

            event = LedgerEvent(kind=kind, subject=issue_id, actor=actor, payload=payload)
            await self._append_durably(event)
            await self._apply_from(conn, offset, last_event_id)
            current = await self._read_issue(conn, issue_id)
            if current is None or not _operation_applied(current, event):
                return result("conflict", event.event_id, "the appended event lost to an earlier log entry")
            return result("applied", event.event_id, f"{action} applied")

    # ------------------------------------------------------------------
    # Compaction (index-only; never rewrites events.jsonl)
    # ------------------------------------------------------------------

    async def compact(self, older_than_days: int = 30) -> int:
        """Fold closed/superseded issues older than ``older_than_days`` into summary pages.

        Never rewrites or truncates ``events.jsonl`` — compaction only
        shrinks the materialized index's ``body`` payload for old, resolved
        issues; the durable log remains the full source of truth.

        Args:
            older_than_days: Age threshold, compared against the issue
                page's ``updated_at``.

        Returns:
            Number of issue pages folded.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat()
        folded = 0
        async with self.store.ledger_transaction("ledger.compact") as conn:
            async with conn.execute("SELECT concept_id, body, updated_at FROM pages WHERE category = 'issue'") as cur:
                rows = await cur.fetchall()

            for concept_id, body, updated_at in rows:
                state = _decode_issue_body(body)
                if not state or state.get("status") not in ("closed", "superseded"):
                    continue
                if state.get("compacted"):
                    continue
                if not updated_at or updated_at >= cutoff:
                    continue

                compact_state = {
                    "title": state.get("title", ""),
                    "body": "",
                    "status": state.get("status"),
                    "kind": state.get("kind"),
                    "severity": state.get("severity"),
                    "acknowledged": state.get("acknowledged", False),
                    "discovered_from": state.get("discovered_from"),
                    "about": state.get("about", []),
                    "claimed_by": state.get("claimed_by"),
                    "closed_by": state.get("closed_by"),
                    "closed_reason": state.get("closed_reason"),
                    "resolved_by": state.get("resolved_by"),
                    "compacted": True,
                }
                for key in ("lifecycle_event_id", "applied_operations"):
                    if state.get(key):
                        compact_state[key] = state[key]
                await self._write_issue(conn, concept_id, compact_state, "agent:ledger-compact", updated_at)
                folded += 1

        return folded
