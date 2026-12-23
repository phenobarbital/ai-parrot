"""Execution pool runtime with private state, reservations and suspensions (FEAT-559 M2).

Each execution owns its effective seats, assigner, generation counter, cached
plan, active attempt reservations and local suspensions. Server startup must
not perform a model probe before the execution's ledger exclusions are known.
"""

from __future__ import annotations

import hashlib
import logging
from asyncio import Condition
from datetime import datetime, timezone
from typing import AbstractSet, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
from uuid import UUID, uuid4

from parrot.flows.dev_loop.sdd_coder.models import (
    ExecutionPoolView,
    ExecutionSnapshot,
    ExecutionStatus,
    ModelKey,
    PoolSeatView,
    RosterConfig,
    RosterSeat,
    SeatKind,
)
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment, ComplexityPolicy
from parrot.flows.dev_loop.sdd_coder.roster import (
    ChunkAssigner,
    advance_reservation_ring,
    reservation_order,
    eligible_seats,
    is_cheap_seat,
    is_strong_seat,
)
from parrot.knowledge.wiki.ledger.coder_suspensions import (
    CoderSuspensionStore,
    SuspensionReceipt,
    SuspensionRecord,
    render_suspension_history,
)

logger = logging.getLogger(__name__)


class SeatBusyError(RuntimeError):
    """`admit(wait=False)` found `key` reserved by another live attempt.

    Deliberately NOT a `ValueError`: the engine maps `admit()`'s `ValueError`s
    (excluded / closed / unknown seat) to "not dispatched"; a busy seat is a
    transient scheduling condition the caller must surface as `seat_busy`.
    """

    def __init__(self, key: ModelKey, *, task_id: str, held_by_task_id: str) -> None:
        super().__init__(
            f"model {key.backend}/{key.model} is busy with {held_by_task_id}; cannot admit {task_id} without waiting"
        )
        self.key = key
        self.task_id = task_id
        self.held_by_task_id = held_by_task_id


def effective_key(seat: RosterSeat) -> Optional[ModelKey]:
    """Compute the exact `ModelKey` for a roster seat.

    Mirrors `RosterProbe._is_excluded`'s native-default normalization
    (`roster.py`): a native seat's identity is always `("native", model or
    "haiku")`. Returns `None` for an mcp seat with no configured model --
    that seat can never be admitted and is excluded from the pool's seat
    views rather than raising (the empty-model exclusion itself is the
    probe's job, spec: `model_identity_required`).
    """
    if seat.kind == "native":
        return ModelKey(backend="native", model=seat.model or "haiku")
    if not seat.model:
        return None
    return ModelKey(backend=seat.backend or "", model=seat.model)


#: Backwards-compatible alias (FEAT-599 made the helper public; tests import the old name).
_effective_key = effective_key


def roster_fingerprint(roster: RosterConfig) -> str:
    """Deterministic, stable fingerprint of a roster's configuration.

    Used to detect `execution_config_mismatch` on resume (a caller reusing an
    `execution_id` with a roster that has since changed) -- computed once at
    pool construction, never recomputed from mutable runtime state. Public
    (not `_`-prefixed): the engine's `begin_execution` resume path needs the
    CURRENT roster's fingerprint to compare against an existing pool's, without
    constructing a throwaway `ExecutionPool` just to read the property.
    """
    # A default weight is left out so executions journaled before `weight` existed still reopen.
    defaults = {index: {"weight"} for index, seat in enumerate(roster.seats) if seat.weight == 1}
    canonical = roster.model_dump_json(exclude={"seats": defaults} if defaults else None)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class ExecutionPool:
    """Per-execution runtime, condition, reservations and views.

    Bound immutably to `(execution_id, feature_id, worktree_path)` for its
    whole lifetime. Owns one `asyncio.Condition` for admission coordination;
    never shares mutable state (seats, rotation, exclusions, cached plan)
    with any other pool instance.
    """

    def __init__(
        self,
        *,
        execution_id: str,
        feature_id: str,
        worktree_path: str,
        roster: RosterConfig,
        seats: List[RosterSeat],
        suspension_store: CoderSuspensionStore,
        initial_exclusions: List[ModelKey],
        inherited_records: Sequence[SuspensionRecord] = (),
        rotation_anchors: Sequence[str] = (),
        rotation_phase: Optional[Mapping[str, int]] = None,
    ) -> None:
        """Initialize one execution's private pool.

        Args:
            execution_id: Caller-generated UUID identifying this execution.
            feature_id: Feature this execution operates on.
            worktree_path: Absolute path to the canonical feature worktree.
            roster: Original roster configuration (read-only; never mutated).
            seats: Effective seats after probing -- this pool copies the list,
                it never mutates the caller's.
            suspension_store: Durable suspension history store.
            initial_exclusions: Models already suspended (from durable
                history) before this execution began; immutable for this
                execution's lifetime -- only `suspend()` adds further,
                execution-local exclusions on top of these.
            rotation_anchors: Saved cursor labels when reopening this execution.
            rotation_phase: Saved consumed weighted turns; ``None`` for a label-only snapshot.
            inherited_records: The durable `SuspensionRecord`s behind
                `initial_exclusions` (FEAT-599 / FEAT-559 AC-12). Display and
                attribution only: a key listed here but absent from
                `initial_exclusions` is NOT excluded.
        """
        execution_uuid = UUID(execution_id)

        self._execution_id = execution_id
        self._feature_id = feature_id
        self._worktree_path = worktree_path
        self._roster_fingerprint = roster_fingerprint(roster)
        self._complexity = roster.complexity.model_copy(deep=True)
        self._seats: List[RosterSeat] = list(seats)
        self._suspension_store = suspension_store
        self._initial_exclusions: Set[ModelKey] = set(initial_exclusions)

        self._condition = Condition()
        self._status: ExecutionStatus = "active"
        self._generation = 0
        self._local_exclusions: Set[ModelKey] = set()
        # attempt_uid -> (task_id, ModelKey): the exact reservation `release()`
        # must free -- an attempt_uid alone does not identify which seat it holds.
        self._admitted: Dict[str, Tuple[str, ModelKey]] = {}
        self._busy_seats: Set[ModelKey] = set()
        # Separate rings keep standard reservations from consuming strong turns.
        self._rings = [
            [seat for seat in seats if is_strong_seat(seat, self._complexity) == strong] for strong in (False, True)
        ]
        # Spread first strong reservations across executions. Saved anchors take precedence on resume.
        # label -> turns consumed in the current weighted cycle; stays empty for all-one rings.
        self._used: Dict[str, int] = {}
        self._seed_strong_ring(execution_uuid, set(initial_exclusions))
        if rotation_anchors or rotation_phase is not None:
            self._used.clear()
        for label in rotation_anchors:
            advance_reservation_ring(self._rings, label)
        weights = {seat.label: seat.weight for seat in seats}
        for label, turns in (rotation_phase or {}).items():
            # Labels that left the roster are dropped; a lowered weight caps the saved turns.
            capped = min(turns, 2 * weights.get(label, 0))
            if capped > 0:
                self._used[label] = capped
        self._fallback_required = False
        self._fallback_reason = ""
        self._persistence_degraded = False

        self._seat_views: Dict[ModelKey, PoolSeatView] = {}
        for seat in self._seats:
            key = effective_key(seat)
            if key is None:
                logger.warning("Seat %r has no configured model; excluded from this pool's admission set", seat.label)
                continue
            suspended = key in self._initial_exclusions
            self._seat_views[key] = PoolSeatView(
                label=seat.label,
                kind=seat.kind,
                backend=seat.backend,
                configured_model=seat.model,
                resolved_key=key,
                weight=seat.weight,
                available=True,
                suspended=suspended,
                reason="inherited_suspension" if suspended else "",
            )

        # FEAT-599: every suspension this pool knows about (inherited + own), for
        # AC-12 attribution on seat views and the rendered `suspension_summary`.
        self._suspension_records: List[SuspensionRecord] = list(inherited_records)
        for record in self._suspension_records:
            self._attribute_seats(record, inherited=True)

    def _seed_strong_ring(self, execution_uuid: UUID, excluded: Set[ModelKey]) -> None:
        """Offset the first strong turn by the execution UUID, proportionally to seat weights.

        Args:
            execution_uuid: This execution's identity.
            excluded: Models that cannot take a turn in this execution.
        """
        ring = self._rings[1]
        if not ring:
            return
        live = [seat for seat in ring if effective_key(seat) not in excluded]
        total = sum(seat.weight for seat in live)
        if all(seat.weight == 1 for seat in ring) or not total:
            start = execution_uuid.int % len(ring)
        else:
            offset = execution_uuid.int % total
            for chosen in live:
                if offset < chosen.weight:
                    break
                offset -= chosen.weight
                if chosen.weight:
                    self._used[chosen.label] = chosen.weight
            if offset:
                self._used[chosen.label] = offset
            start = next(index for index, seat in enumerate(ring) if seat.label == chosen.label)
        ring[:] = ring[start:] + ring[:start]

    def _attribute_seats(self, record: SuspensionRecord, *, inherited: bool) -> None:
        """Copy *record*'s attribution onto every seat view it blocks (FEAT-599 / FEAT-559 AC-12).

        Args:
            record: The suspension incident.
            inherited: True for durable-history records seen at construction --
                those seat views were built with `reason="inherited_suspension"`
                and no incident id, so the id and expiry are filled in here;
                `suspend()` already sets them for the pool's own records.
        """
        origin = record.task_id or record.probe_uid or ""
        for key in record.blocked_keys:
            seat_view = self._seat_views.get(key)
            if seat_view is None:
                continue
            seat_view.suspension_source = record.source
            seat_view.source_task_id = origin
            seat_view.source_execution_id = record.execution_id
            if inherited:
                seat_view.suspension_id = record.suspension_id
                seat_view.suspended_until = record.expires_at.isoformat()

    @property
    def execution_id(self) -> str:
        """The execution UUID this pool is bound to."""
        return self._execution_id

    @property
    def feature_id(self) -> str:
        """The feature ID this pool operates on."""
        return self._feature_id

    @property
    def worktree_path(self) -> str:
        """Absolute path to the canonical feature worktree."""
        return self._worktree_path

    @property
    def roster_fingerprint(self) -> str:
        """Fingerprint of the roster this pool was constructed with (resume validation)."""
        return self._roster_fingerprint

    @property
    def generation(self) -> int:
        """Current generation counter; increments on every suspension, invalidating cached plans."""
        return self._generation

    @property
    def status(self) -> ExecutionStatus:
        """Current lifecycle state (``active`` / ``exhausted`` / ``recovery_required`` / ``closed``)."""
        return self._status

    @property
    def seats(self) -> List[RosterSeat]:
        """A copy of this pool's effective seats (probed, before any exclusion)."""
        return list(self._seats)

    @property
    def complexity(self) -> ComplexityPolicy:
        """A copy of the complexity policy snapshotted for this execution."""
        return self._complexity.model_copy(deep=True)

    @property
    def persistence_degraded(self) -> bool:
        """True once a durable write (snapshot or suspension) failed and has not been retried successfully."""
        return self._persistence_degraded

    def resolve_admission(self, attempt_uid: str) -> Optional[Tuple[str, ModelKey]]:
        """Return the ``(task_id, key)`` reservation behind *attempt_uid*, or ``None`` when not admitted here.

        Args:
            attempt_uid: The reservation id issued by `admit()`.

        Returns:
            The task and model key the reservation holds, or ``None``.
        """
        return self._admitted.get(attempt_uid)

    def restore_local_exclusions(self, keys: Iterable[ModelKey]) -> None:
        """Replay this execution's own exclusions from a durable snapshot (restart path).

        Only the admission-time exclusion set is restored: seat views are not
        re-marked because the probe that built this pool already ran with these
        keys excluded (FEAT-559 spec: "replay own suspensions regardless of expiry").

        Args:
            keys: The snapshot's ``local_exclusions``.
        """
        self._local_exclusions = set(keys)

    def require_fallback(self, reason: str) -> None:
        """Flag that the worker must fall back (no eligible seat, or history unreadable).

        Args:
            reason: Short machine-readable reason exposed as ``fallback_reason``.
        """
        self._fallback_required = True
        self._fallback_reason = reason

    def set_persistence_degraded(self, degraded: bool) -> None:
        """Record the outcome of the latest durable write attempt.

        Args:
            degraded: ``True`` after a failed snapshot/settlement write, ``False``
                once a retry succeeded.
        """
        self._persistence_degraded = degraded

    def view(self) -> ExecutionPoolView:
        """Return a read-only snapshot of the current pool state."""
        return ExecutionPoolView(
            execution_id=self._execution_id,
            feature_id=self._feature_id,
            worktree_path=self._worktree_path,
            status=self._status,
            generation=self._generation,
            seats=[view.model_copy() for view in self._seat_views.values()],
            fallback_required=self._fallback_required,
            fallback_reason=self._fallback_reason,
            persisted=not self._persistence_degraded,
            persistence_degraded=self._persistence_degraded,
            roster_warnings=self._roster_warnings(),
            suspension_summary=render_suspension_history(self._suspension_records, datetime.now(timezone.utc)),
        )

    def _roster_warnings(self) -> List[str]:
        """Return advisory notes about unavailable complex-task retry capacity.

        Returns:
            Zero or more human-readable warnings; never raises.
        """
        warnings: List[str] = []

        # Cheap diagnostics look at seats this pool could actually admit: a suspended or
        # probe-failed cheap seat is as unavailable as a missing one. Reads only, no reservation.
        available: List[RosterSeat] = []
        for seat in self._seats:
            key = effective_key(seat)
            view = self._seat_views.get(key) if key is not None else None
            if view is not None and view.available and not view.suspended and not view.probe_unavailable:
                available.append(seat)

        if self._complexity.cheap_models:
            pairs = {("native" if s.kind == "native" else (s.backend or ""), s.model or "") for s in available}
            for cm in self._complexity.cheap_models:
                if (cm.backend, cm.model) not in pairs:
                    warnings.append(
                        f"Configured cheap identity {cm.canonical_model} ({cm.backend}/{cm.model}) "
                        "has no available roster seat."
                    )

        non_strong = [seat for seat in available if not is_strong_seat(seat, self._complexity)]
        if non_strong and all(is_cheap_seat(seat, self._complexity) for seat in non_strong):
            warnings.append(
                "Roster has only cheap non-strong seats; standard tasks above the cheap ceiling "
                "have no plain seat and will block at admission."
            )

        # Existing strong warnings - do not return early, accumulate with cheap warnings
        if not self._complexity.strong_models:
            warnings.append("Roster has no strong models; every complex/unknown task will block at admission.")
            return warnings

        restricted_assessment = ComplexityAssessment.model_construct(classification="complex")
        restricted_seats = eligible_seats(restricted_assessment, self._seats, self._complexity)
        retry_capable_seats = [seat for seat in restricted_seats if seat.kind != "native"]
        if len(retry_capable_seats) < 2:
            warnings.append(
                "Roster has fewer than two MCP retry-capable strong seats; a failed complex/unknown "
                "attempt has no MCP seat to retry on."
            )
        if not any(not is_strong_seat(seat, self._complexity) for seat in self._seats):
            warnings.append("Roster has only strong seats; every standard task will block at admission.")
        return warnings

    def snapshot(self) -> ExecutionSnapshot:
        """Return a durable snapshot for journaling/restoration (TASK-3282 owns the filesystem side).

        `native_reservations`/`outstanding_job_ids` are intentionally empty
        here: this pool tracks MCP admission reservations only -- the engine
        (out of this task's scope) enriches those two fields from its own
        native-prep/job bookkeeping before journaling to disk.
        """
        return ExecutionSnapshot(
            execution_id=self._execution_id,
            feature_id=self._feature_id,
            worktree_path=self._worktree_path,
            roster_fingerprint=self._roster_fingerprint,
            rotation_anchors=[ring[-1].label for ring in self._rings if ring],
            rotation_phase=dict(self._used),
            admitted_attempts={uid: task_id for uid, (task_id, _key) in self._admitted.items()},
            native_reservations={},
            outstanding_job_ids=[],
            local_exclusions=list(self._local_exclusions),
            inherited_exclusions=list(self._initial_exclusions),
            status=self._status,
            generation=self._generation,
        )

    async def admit(self, task_id: str, key: ModelKey, *, wait: bool = True) -> str:
        """Reserve `key` for one attempt of `task_id`, returning its reservation UID.

        With `wait=True` (the default) this blocks (releasing the condition)
        while `key` is busy with a healthy, non-excluded seat. Every wake-up
        re-checks status/exclusion from scratch -- a key suspended while
        something waits on it raises `ValueError` instead of looping or
        hanging forever.

        With `wait=False` a busy key raises `SeatBusyError` immediately. Use
        this from request handlers that cannot afford an open-ended wait --
        e.g. `coder_prepare_native`, whose reservation is only ever released by
        a LATER `coder_merge` call: parking there would wait on a request that
        has not been issued yet (the 2026-09-24 sdd-worker wedge).

        Raises:
            ValueError: the pool is closed/recovering, `key` is excluded
                (initial or local), unknown to this pool, or probe-failed.
            SeatBusyError: `wait=False` and `key` is currently reserved.
        """
        async with self._condition:
            while True:
                if self._status in ("closed", "recovery_required"):
                    raise ValueError(f"cannot admit to a {self._status!r} execution pool")
                if key in self._initial_exclusions or key in self._local_exclusions:
                    raise ValueError(f"model {key.backend}/{key.model} is excluded from this execution")
                seat_view = self._seat_views.get(key)
                if seat_view is None:
                    raise ValueError(f"model {key.backend}/{key.model} is not a seat of this pool")
                if seat_view.probe_unavailable:
                    raise ValueError(f"model {key.backend}/{key.model} failed its probe and is unavailable")
                if key not in self._busy_seats:
                    break
                if not wait:
                    holder = next((tid for tid, held in self._admitted.values() if held == key), "<unknown>")
                    raise SeatBusyError(key, task_id=task_id, held_by_task_id=holder)
                await self._condition.wait()

            attempt_uid = uuid4().hex
            self._admitted[attempt_uid] = (task_id, key)
            self._busy_seats.add(key)
            live = {seat.label for seat in self._seats if self.is_dispatchable(seat)}
            advance_reservation_ring(self._rings, seat_view.label, self._used, live)
            seat_view.busy = True
            return attempt_uid

    async def release(self, attempt_uid: str) -> None:
        """Release a settled attempt's reservation and wake every waiter.

        Unknown `attempt_uid` is a no-op (logged): a duplicate/late release
        must never raise into an already-finished caller.
        """
        async with self._condition:
            entry = self._admitted.pop(attempt_uid, None)
            if entry is None:
                logger.warning("release(): unknown attempt_uid=%s (already released or never admitted)", attempt_uid)
                return
            _task_id, key = entry
            self._busy_seats.discard(key)
            seat_view = self._seat_views.get(key)
            if seat_view is not None:
                seat_view.busy = False
            self._condition.notify_all()

    async def suspend(self, record: SuspensionRecord) -> SuspensionReceipt:
        """Exclude every alias in `record.blocked_keys` for the rest of this execution, then persist.

        Local state changes (and the `generation` bump that invalidates any
        cached plan) happen under the condition, BEFORE the durable append --
        no later admission can select a just-suspended model even if the
        ledger write is slow. Disk I/O never holds the condition. Does not
        release a live reservation: a suspended-but-busy seat keeps running
        until its own `release()`.
        """
        async with self._condition:
            for key in record.blocked_keys:
                self._local_exclusions.add(key)
                seat_view = self._seat_views.get(key)
                if seat_view is not None:
                    seat_view.available = False
                    seat_view.suspended = True
                    seat_view.reason = record.reason
                    seat_view.suspension_id = record.suspension_id
                    seat_view.suspended_until = record.expires_at.isoformat()
            self._suspension_records.append(record)
            self._attribute_seats(record, inherited=False)
            self._generation += 1
            # Spec §2: state is active|exhausted|recovery_required|closed --
            # this suspension may have been the last eligible seat. Only ever
            # transition FROM "active": never downgrade a "closed" or already
            # "recovery_required" pool back to "exhausted".
            if self._status == "active" and self.is_exhausted():
                self._status = "exhausted"
            # Wake every admit() waiter now: eligibility already changed under
            # this lock, so a waiter for a just-suspended key raises instead
            # of looping forever waiting for a `release()` that would not help.
            self._condition.notify_all()

        persisted = True
        try:
            receipt = await self._suspension_store.record(record)
        except Exception as exc:  # noqa: BLE001 -- persistence failure must be explicit, never silently OK
            logger.error("Failed to persist suspension %s: %s", record.suspension_id, exc, exc_info=True)
            persisted = False
            receipt = SuspensionReceipt(
                suspension_id=record.suspension_id,
                execution_id=record.execution_id,
                blocked_keys=record.blocked_keys,
                persisted=False,
                expires_at=record.expires_at,
            )

        async with self._condition:
            receipt.pool_generation = self._generation
            if not persisted:
                self._persistence_degraded = True
        return receipt

    def assigner(self) -> Optional[ChunkAssigner]:
        """Project the reservation rings onto a snapshot of currently free seats."""
        live = [seat for ring in self._rings for seat in ring if self.is_dispatchable(seat)]
        free = [seat for seat in live if not self.is_busy(seat)]
        if not free:
            return None
        return ChunkAssigner(
            free,
            reservation_rings=[list(ring) for ring in self._rings],
            reservation_used=self._used,
            live_labels={seat.label for seat in live},
        )

    def is_exhausted(self) -> bool:
        """True when no seat remains that could ever be selected right now.

        A busy-but-healthy seat is NOT exhausted -- it becomes eligible again
        once its holder releases; only suspended/unavailable/probe-failed
        seats count against eligibility here.
        """
        return not any(
            view.available and not view.suspended and not view.probe_unavailable for view in self._seat_views.values()
        )

    async def close(self) -> None:
        """Mark the pool closed: no new admissions; wakes every waiter to fail fast instead of hanging."""
        async with self._condition:
            self._status = "closed"
            self._condition.notify_all()

    async def mark_recovery_required(self) -> None:
        """Mark the pool as requiring reconciliation after a restart; wakes waiters to fail fast."""
        async with self._condition:
            self._status = "recovery_required"
            self._condition.notify_all()

    async def mark_exhausted(self) -> None:
        """Mark the pool exhausted (no eligible seat can ever be selected); wakes waiters to fail fast."""
        async with self._condition:
            self._status = "exhausted"
            self._condition.notify_all()

    def is_busy(self, seat: RosterSeat) -> bool:
        """Whether *seat*'s model is currently reserved by an admitted attempt."""
        key = effective_key(seat)
        return key is not None and key in self._busy_seats

    def is_dispatchable(self, seat: RosterSeat) -> bool:
        """Whether *seat* could be admitted now or once it is free (FEAT-1055).

        True when the seat has a model identity, its seat view exists and is available, not suspended and not
        probe-failed, and its key is in neither the initial nor the local exclusions. A busy seat is dispatchable:
        busy is transient, the other conditions last for the rest of the execution. Sync and lock-free (read-only).
        """
        key = effective_key(seat)
        if key is None:
            return False
        view = self._seat_views.get(key)
        if view is None or not view.available or view.suspended or view.probe_unavailable:
            return False
        return key not in self._initial_exclusions and key not in self._local_exclusions

    async def select_free_seat(
        self,
        *,
        kind: SeatKind,
        tried_seats: Set[str],
        eligible_labels: Optional[Set[str]] = None,
        wait: bool = False,
        busy_labels: AbstractSet[str] = frozenset(),
        any_kind_positive: bool = False,
    ) -> Optional[RosterSeat]:
        """Pick a healthy, free, not-yet-tried seat of *kind* for a retry (FEAT-559 / FEAT-561).

        A candidate must be of *kind*, not in *tried_seats*, inside
        *eligible_labels* when given (complexity routing: "a failed strong-model
        attempt cannot retry through a weak seat"), and pass the health checks
        of `is_dispatchable` (model identity, available, not suspended, not
        probe-failed, key not excluded -- initial or local).

        A candidate that is merely *busy* is worth waiting for: with ``wait=True``
        this parks on the pool condition until a `release()` or `suspend()` and
        re-evaluates from scratch. With ``wait=False`` a busy-only situation
        returns ``None`` immediately -- the native retry rule: a native seat is
        released only by the orchestrator's `merge()`, which may be sequenced
        after this job's `coder_wait`, so waiting inside the job could park it
        until the wait timeout.

        A zero-weight seat is returned only when no healthy, eligible, untried seat
        of positive weight exists. This is decided before busy seats are left out,
        so busy positive seats are waited for (or yield ``None``), never replaced
        by a zero-weight one.

        Args:
            kind: ``"mcp"`` or ``"native"``.
            tried_seats: Labels already attempted for this task.
            eligible_labels: Optional restriction to the task's eligible label set.
            wait: Whether to wait for a busy-but-healthy candidate.
            busy_labels: Seats to treat as busy although not reserved in this pool.
            any_kind_positive: Count positive seats of every kind before allowing a
                zero-weight one (placement of planned work, not a retry).

        Returns:
            A free, healthy `RosterSeat`, or ``None`` when the pool is closed /
            recovering, exhausted for this request, or (``wait=False``) only busy
            candidates remain.
        """
        async with self._condition:
            while True:
                if self._status in ("closed", "recovery_required"):
                    return None
                healthy = [
                    seat
                    for ring in self._rings
                    for seat in reservation_order(ring, self._used)
                    if seat.label not in tried_seats
                    and (eligible_labels is None or seat.label in eligible_labels)
                    and self.is_dispatchable(seat)
                ]
                candidates = [seat for seat in healthy if seat.kind == kind]
                if any(seat.weight for seat in (healthy if any_kind_positive else candidates)):
                    candidates = [seat for seat in candidates if seat.weight]
                for seat in candidates:
                    if seat.label not in busy_labels and not self.is_busy(seat):
                        return seat
                if not wait or not candidates:
                    return None
                await self._condition.wait()
