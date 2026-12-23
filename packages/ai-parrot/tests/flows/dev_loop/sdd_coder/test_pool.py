"""Tests for the ExecutionPool runtime (FEAT-559 M2)."""

import asyncio
import random
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import UUID

import pytest
from parrot.flows.dev_loop.sdd_coder.models import (
    RosterConfig,
    RosterSeat,
)
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy
from parrot.flows.dev_loop.sdd_coder.pool import ExecutionPool, SeatBusyError, roster_fingerprint
from parrot.flows.dev_loop.task_scheduler import TaskRef
from parrot.knowledge.wiki.ledger.coder_suspensions import (
    CoderSuspensionStore,
    ModelKey,
    SuspensionReceipt,
    SuspensionRecord,
)

EXEC_A = "11111111-1111-4111-8111-111111111111"
EXEC_B = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def mock_suspension_store() -> Mock:
    """A durable suspension store double -- auto-specced, so `.record` is already an AsyncMock."""
    return Mock(spec=CoderSuspensionStore)


@pytest.fixture
def sample_roster() -> RosterConfig:
    """One mcp seat + one native seat -- enough to exercise both identity branches."""
    return RosterConfig(
        seats=[
            RosterSeat(label="qwen", kind="mcp", backend="nova", model="qwen3"),
            RosterSeat(label="haiku", kind="native", model="haiku"),
        ]
    )


@pytest.fixture
def sample_seats(sample_roster: RosterConfig) -> list:
    return list(sample_roster.seats)


def make_pool(
    execution_id: str, roster: RosterConfig, seats: list, store: Mock, initial_exclusions=None
) -> ExecutionPool:
    """Build one pool with sane defaults for these tests."""
    return ExecutionPool(
        execution_id=execution_id,
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=roster,
        seats=seats,
        suspension_store=store,
        initial_exclusions=initial_exclusions or [],
    )


def suspension_for(execution_id: str, key: ModelKey, *, attempt_uid: str = "attempt-1") -> SuspensionRecord:
    """One valid timeout incident blocking `key`."""
    occurred_at = datetime.now(timezone.utc)
    return SuspensionRecord(
        execution_id=execution_id,
        feature_id="FEAT-559",
        task_id="TASK-1",
        attempt_uid=attempt_uid,
        source="engine",
        seat_label="qwen",
        backend=key.backend,
        configured_model=key.model,
        blocked_keys=[key],
        reason="timeout",
        occurred_at=occurred_at,
        expires_at=occurred_at + timedelta(seconds=1800),
        duration_s=30.0,
        explanation="Test timeout",
    )


async def test_pool_private_state(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:
    """Different pools share no mutable rotations, caches or exclusions."""
    pool_a = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    pool_b = make_pool(EXEC_B, sample_roster, sample_seats, mock_suspension_store)

    key = ModelKey(backend="nova", model="qwen3")
    record = suspension_for(EXEC_A, key)
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id="test-suspension",
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )

    await pool_a.suspend(record)

    suspended_a = [s for s in pool_a.view().seats if s.suspended]
    suspended_b = [s for s in pool_b.view().seats if s.suspended]
    assert len(suspended_a) == 1
    assert len(suspended_b) == 0
    # Generation and cached assigner are per-pool, not shared.
    assert pool_a.generation == 1
    assert pool_b.generation == 0


async def test_suspend_first_failure(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """One qualifying incident excludes the model and every label alias immediately."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="nova", model="qwen3")
    record = suspension_for(EXEC_A, key)
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id="test-suspension",
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )

    receipt = await pool.suspend(record)

    assert receipt.suspension_id == "test-suspension"
    assert receipt.persisted is True
    assert receipt.pool_generation == 1

    qwen_seat = next(s for s in pool.view().seats if s.label == "qwen")
    assert qwen_seat.suspended is True
    assert qwen_seat.available is False
    assert qwen_seat.reason == "timeout"

    with pytest.raises(ValueError, match="excluded"):
        await pool.admit("TASK-1", key)


async def test_expiry_is_new_execution_only(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """A pool's inherited exclusions are fixed at construction; expiry is a NEW execution's concern.

    Computing which models are still within cooldown is the durable store's
    job (`CoderSuspensionStore.recent()`, covered in test_suspensions.py);
    here we assert the pool faithfully -- and independently, per instance --
    reflects whatever `initial_exclusions` its caller resolved at begin time.
    """
    key = ModelKey(backend="nova", model="qwen3")
    still_excluded = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store, initial_exclusions=[key])
    no_longer_excluded = make_pool(EXEC_B, sample_roster, sample_seats, mock_suspension_store, initial_exclusions=[])

    old_view = next(s for s in still_excluded.view().seats if s.label == "qwen")
    new_view = next(s for s in no_longer_excluded.view().seats if s.label == "qwen")
    assert old_view.suspended is True
    assert new_view.suspended is False

    with pytest.raises(ValueError, match="excluded"):
        await still_excluded.admit("TASK-1", key)
    attempt_uid = await no_longer_excluded.admit("TASK-1", key)
    assert attempt_uid


async def test_suspension_wakes_retry_waiter(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """A waiter blocked on a busy seat is woken -- and fails fast -- once that seat is suspended."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="nova", model="qwen3")

    await pool.admit("TASK-1", key)
    waiter_task = asyncio.create_task(pool.admit("TASK-2", key))
    await asyncio.sleep(0.01)
    assert not waiter_task.done()

    record = suspension_for(EXEC_A, key, attempt_uid="attempt-1")
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id="test-suspension",
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )
    await pool.suspend(record)

    with pytest.raises(ValueError, match="excluded"):
        await waiter_task


async def test_persistence_failure_is_explicit(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """Local exclusion holds even when the durable append fails; the receipt says so, not silently OK."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    mock_suspension_store.record.side_effect = RuntimeError("Disk full")

    key = ModelKey(backend="nova", model="qwen3")
    record = suspension_for(EXEC_A, key)

    receipt = await pool.suspend(record)

    assert receipt.persisted is False
    assert pool.view().persistence_degraded is True

    with pytest.raises(ValueError, match="excluded"):
        await pool.admit("TASK-1", key)


async def test_suspension_does_not_release_reservation(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """Suspending a busy model does not release its live reservation -- it settles normally."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="nova", model="qwen3")

    attempt_uid = await pool.admit("TASK-1", key)
    qwen_seat = next(s for s in pool.view().seats if s.label == "qwen")
    assert qwen_seat.busy is True

    record = suspension_for(EXEC_A, key, attempt_uid="different-attempt")
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id="test-suspension",
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )
    await pool.suspend(record)

    qwen_seat = next(s for s in pool.view().seats if s.label == "qwen")
    assert qwen_seat.busy is True
    assert qwen_seat.suspended is True

    # The live reservation still settles normally afterwards.
    await pool.release(attempt_uid)
    qwen_seat = next(s for s in pool.view().seats if s.label == "qwen")
    assert qwen_seat.busy is False


async def test_admit_without_wait_fails_fast_on_a_busy_seat(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """`wait=False` reports the busy seat (and who holds it) instead of parking forever.

    Regression for the 2026-09-24 sdd-worker wedge: `coder_prepare_native` for a
    second task on the same native model waited on the condition indefinitely
    because the first task's reservation is only released by `coder_merge`.
    """
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="native", model="haiku")
    holder_uid = await pool.admit("TASK-1", key)

    with pytest.raises(SeatBusyError) as excinfo:
        await pool.admit("TASK-2", key, wait=False)
    assert excinfo.value.key == key
    assert excinfo.value.held_by_task_id == "TASK-1"

    # The default (`wait=True`) contract is unchanged: a waiter parks, then wakes on release.
    waiter = asyncio.create_task(pool.admit("TASK-2", key))
    await asyncio.sleep(0.01)
    assert not waiter.done()
    await pool.release(holder_uid)
    assert await asyncio.wait_for(waiter, timeout=1)
    # Once free, the non-waiting form admits normally too.
    await pool.release(await waiter)
    assert await pool.admit("TASK-3", key, wait=False)


# --- FEAT-599 / issue:bd1c792a5afc: suspension attribution (FEAT-559 AC-12) --------------------


async def test_suspend_sets_seat_attribution(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """After `suspend()`, the blocked seat view names the incident's source, task and execution (AC3)."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="nova", model="qwen3")
    record = suspension_for(EXEC_A, key, attempt_uid="att-1")
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id=record.suspension_id,
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )

    await pool.suspend(record)

    seat = next(view for view in pool.view().seats if view.label == "qwen")
    assert seat.suspended is True
    assert seat.suspension_source == "engine"
    assert seat.source_task_id == "TASK-1"
    assert seat.source_execution_id == EXEC_A
    assert seat.suspension_id == record.suspension_id
    untouched = next(view for view in pool.view().seats if view.label == "haiku")
    assert untouched.source_task_id == "" and untouched.suspension_source == ""


def test_inherited_records_attribute_seats_and_summary(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """Durable-history records passed at construction attribute the inherited seat and render the summary (AC2, AC3)."""
    key = ModelKey(backend="nova", model="qwen3")
    record = suspension_for(EXEC_A, key, attempt_uid="att-0")  # recorded by an EARLIER execution
    pool = ExecutionPool(
        execution_id=EXEC_B,
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=sample_roster,
        seats=sample_seats,
        suspension_store=mock_suspension_store,
        initial_exclusions=[key],
        inherited_records=[record],
    )

    view = pool.view()
    seat = next(s for s in view.seats if s.label == "qwen")
    assert seat.suspended is True
    assert seat.reason == "inherited_suspension"  # existing contract preserved
    assert seat.suspension_id == record.suspension_id
    assert seat.suspended_until == record.expires_at.isoformat()
    assert seat.suspension_source == "engine"
    assert seat.source_task_id == "TASK-1"
    assert seat.source_execution_id == EXEC_A
    # AC-12 fields: model, incident id, source task/execution, reason, remaining cooldown
    for needle in (record.suspension_id, "qwen3", "TASK-1", EXEC_A, "timeout", "remaining_cooldown_s="):
        assert needle in view.suspension_summary, needle


def test_view_without_suspensions_has_empty_summary(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """No records → no summary text (never a header-only string)."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    assert pool.view().suspension_summary == ""


# --- FEAT-599 / issue:700660c7f663: public API used by the engine ------------------------------


def test_public_state_accessors(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:
    """The accessors the engine uses instead of reaching into `_status`/`_seats`/`_fallback_*`/`_persistence_degraded`."""
    key = ModelKey(backend="nova", model="qwen3")
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)

    assert pool.status == "active"
    seats = pool.seats
    assert [s.label for s in seats] == ["qwen", "haiku"]
    seats.clear()  # a copy: mutating it never touches the pool
    assert [s.label for s in pool.seats] == ["qwen", "haiku"]

    assert pool.resolve_admission("nope") is None
    pool.require_fallback("all_seats_exhausted")
    view = pool.view()
    assert view.fallback_required is True and view.fallback_reason == "all_seats_exhausted"

    assert pool.persistence_degraded is False
    pool.set_persistence_degraded(True)
    assert pool.persistence_degraded is True and pool.view().persistence_degraded is True
    pool.set_persistence_degraded(False)
    assert pool.view().persisted is True

    pool.restore_local_exclusions([key])
    assert key in pool.snapshot().local_exclusions


def test_complexity_accessor_snapshots_mutable_roster_policy(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """The execution policy remains stable when the source roster policy changes in place."""
    sample_roster.complexity = ComplexityPolicy(version="bound")
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)

    sample_roster.complexity.version = "changed"

    assert pool.complexity.version == "bound"
    assert pool.complexity is not sample_roster.complexity


async def test_resolve_admission_and_mark_exhausted(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """`resolve_admission` mirrors `admit()`/`release()`; `mark_exhausted` flips status and wakes waiters."""
    key = ModelKey(backend="nova", model="qwen3")
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    uid = await pool.admit("TASK-1", key)
    assert pool.resolve_admission(uid) == ("TASK-1", key)
    await pool.release(uid)
    assert pool.resolve_admission(uid) is None

    await pool.mark_exhausted()
    assert pool.status == "exhausted" and pool.view().status == "exhausted"


async def test_select_free_seat_native_never_waits(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """Native selection returns the free seat, skips tried/ineligible labels, and returns None when only busy."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    native_key = ModelKey(backend="native", model="haiku")

    seat = await pool.select_free_seat(kind="native", tried_seats=set())
    assert seat is not None and seat.label == "haiku"
    assert await pool.select_free_seat(kind="native", tried_seats={"haiku"}) is None
    assert await pool.select_free_seat(kind="native", tried_seats=set(), eligible_labels={"qwen"}) is None

    uid = await pool.admit("TASK-1", native_key)
    assert await pool.select_free_seat(kind="native", tried_seats=set(), wait=False) is None
    await pool.release(uid)
    assert (await pool.select_free_seat(kind="native", tried_seats=set())).label == "haiku"


async def test_select_free_seat_mcp_waits_for_release(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """With wait=True a busy-but-healthy MCP seat is waited for; it is handed out once released."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="nova", model="qwen3")
    uid = await pool.admit("TASK-1", key)

    waiter = asyncio.create_task(pool.select_free_seat(kind="mcp", tried_seats=set(), wait=True))
    await asyncio.sleep(0.05)
    assert not waiter.done()

    await pool.release(uid)
    seat = await asyncio.wait_for(waiter, timeout=2)
    assert seat is not None and seat.label == "qwen"


async def test_select_free_seat_returns_none_when_nothing_to_wait_for(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """Suspended/excluded seats are never waited for; a closed pool yields None immediately."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    key = ModelKey(backend="nova", model="qwen3")
    record = suspension_for(EXEC_A, key, attempt_uid="att-9")
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id=record.suspension_id,
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )
    await pool.suspend(record)
    assert await pool.select_free_seat(kind="mcp", tried_seats=set(), wait=True) is None

    fresh = make_pool(EXEC_B, sample_roster, sample_seats, mock_suspension_store)
    await fresh.close()
    assert await fresh.select_free_seat(kind="mcp", tried_seats=set(), wait=True) is None


async def test_missing_identities_and_capacity_warnings(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """Compare missing identities, strong-only, cheap-only and mixed capacity, including simultaneous warnings."""
    from parrot.flows.dev_loop.sdd_coder.complexity_models import (
        ComplexityPolicy,
        CheapModelIdentity,
        StrongModelIdentity,
    )

    # Test with missing identities
    policy_with_missing = ComplexityPolicy(
        strong_models=(
            StrongModelIdentity(canonical_model="strong1", backend="codex", model="gpt-strong"),
            StrongModelIdentity(canonical_model="strong2", backend="native", model="opus"),
        ),
        cheap_models=(CheapModelIdentity(canonical_model="cheap1", backend="nova", model="cheap-model"),),
    )

    roster_with_missing = RosterConfig(seats=sample_seats, complexity=policy_with_missing)
    pool = ExecutionPool(
        execution_id=EXEC_A,
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=roster_with_missing,
        seats=sample_seats,
        suspension_store=mock_suspension_store,
        initial_exclusions=[],
    )

    warnings = pool.view().roster_warnings
    assert any("cheap1" in warning and "no available roster seat" in warning for warning in warnings)

    # Test strong-only capacity (roster with no strong models configured)
    strong_only_policy = ComplexityPolicy(strong_models=(), cheap_models=())  # No strong models

    roster_strong_only = RosterConfig(seats=sample_seats, complexity=strong_only_policy)
    pool_strong_only = ExecutionPool(
        execution_id=EXEC_B,
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=roster_strong_only,
        seats=sample_seats,
        suspension_store=mock_suspension_store,
        initial_exclusions=[],
    )

    strong_warnings = pool_strong_only.view().roster_warnings
    assert any("no strong models" in warning for warning in strong_warnings)

    # Test cheap-only capacity (all non-strong seats are cheap)
    from parrot.flows.dev_loop.sdd_coder.roster import is_cheap_seat
    from uuid import uuid4

    cheap_only_seats = [
        RosterSeat(label="cheap1", backend="nova", model="cheap-model"),
        RosterSeat(label="cheap2", backend="nova", model="cheap-model2"),
    ]

    cheap_only_policy = ComplexityPolicy(
        strong_models=(),
        cheap_models=(
            CheapModelIdentity(canonical_model="cheap1", backend="nova", model="cheap-model"),
            CheapModelIdentity(canonical_model="cheap2", backend="nova", model="cheap-model2"),
        ),
    )

    roster_cheap_only = RosterConfig(seats=cheap_only_seats, complexity=cheap_only_policy)
    pool_cheap_only = ExecutionPool(
        execution_id=str(uuid4()),
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=roster_cheap_only,
        seats=cheap_only_seats,
        suspension_store=mock_suspension_store,
        initial_exclusions=[],
    )

    cheap_warnings = pool_cheap_only.view().roster_warnings
    assert any("only cheap non-strong seats" in warning for warning in cheap_warnings)

    # Test mixed capacity (both strong and cheap available)
    mixed_seats = [
        RosterSeat(label="strong1", backend="codex", model="gpt-strong"),
        RosterSeat(label="cheap1", backend="nova", model="cheap-model"),
        RosterSeat(label="plain1", backend="nova", model="plain-model"),
    ]

    mixed_policy = ComplexityPolicy(
        strong_models=(StrongModelIdentity(canonical_model="strong1", backend="codex", model="gpt-strong"),),
        cheap_models=(CheapModelIdentity(canonical_model="cheap1", backend="nova", model="cheap-model"),),
    )

    roster_mixed = RosterConfig(seats=mixed_seats, complexity=mixed_policy)
    pool_mixed = ExecutionPool(
        execution_id=str(uuid4()),
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=roster_mixed,
        seats=mixed_seats,
        suspension_store=mock_suspension_store,
        initial_exclusions=[],
    )

    mixed_warnings = pool_mixed.view().roster_warnings
    # Should have no warnings about missing capacity since both strong and plain seats are available
    assert not any("only cheap non-strong seats" in warning for warning in mixed_warnings)
    assert not any("no strong models" in warning for warning in mixed_warnings)


async def test_is_dispatchable_counts_busy_but_not_suspended_seats(
    mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list
) -> None:
    """FEAT-1055: busy is still dispatchable; suspended or model-less is not."""
    pool = make_pool(EXEC_A, sample_roster, sample_seats, mock_suspension_store)
    qwen = next(s for s in sample_seats if s.label == "qwen")
    key = ModelKey(backend="nova", model="qwen3")

    assert pool.is_dispatchable(qwen) is True

    await pool.admit("TASK-1", key)
    assert pool.is_busy(qwen) is True
    assert pool.is_dispatchable(qwen) is True, "busy is transient; the seat can be admitted once free"

    record = suspension_for(EXEC_A, key)
    mock_suspension_store.record.return_value = SuspensionReceipt(
        suspension_id="test-suspension",
        execution_id=EXEC_A,
        blocked_keys=[key],
        persisted=True,
        expires_at=record.expires_at,
    )
    await pool.suspend(record)
    assert pool.is_dispatchable(qwen) is False, "a suspended seat is undispatchable for the rest of the execution"

    nomodel = RosterSeat(label="nomodel", kind="mcp", backend="nova", model="")
    assert pool.is_dispatchable(nomodel) is False, "a seat with no model identity can never be admitted"


@pytest.mark.parametrize(("execution_id", "order"), [(EXEC_A, ("sol", "sonnet")), (EXEC_B, ("sonnet", "sol"))])
async def test_strong_rotation_advances_on_admission(
    mock_suspension_store: Mock, execution_id: str, order: tuple[str, str]
) -> None:
    """The execution seeds the strong ring; only admissions advance it, including across resume."""
    seats = [
        RosterSeat(
            label=name,
            kind="native" if name in {"sonnet", "haiku"} else "mcp",
            backend=None if name in {"sonnet", "haiku"} else "codex",
            model=name,
        )
        for name in ("sonnet", "haiku", "terra", "luna", "sol")
    ]
    roster = RosterConfig(
        seats=seats,
        complexity={
            "strong_models": [
                {"canonical_model": name, "backend": backend, "model": name}
                for name, backend in (("sonnet", "native"), ("sol", "codex"))
            ]
        },
    )
    pool = make_pool(execution_id, roster, seats, mock_suspension_store)
    wave = [TaskRef(id=f"TASK-{i}", status="pending") for i in range(6)]
    allowed = {task.id: {"sonnet", "sol"} for task in wave}

    def projection(tasks: list[TaskRef]) -> list[str]:
        assigner = pool.assigner()
        assert assigner is not None
        chunks = assigner.assign(tasks, {}, eligible_labels=allowed)
        return [task.seat_label for chunk in chunks for task in chunk.tasks]

    expected = list(order) * 3
    assigner = pool.assigner()
    assert assigner is not None
    standard = assigner.assign(wave[:1], {}, eligible_labels={wave[0].id: {"haiku", "terra", "luna"}})
    assert standard[0].tasks[0].seat_label == "haiku"
    assert projection(wave) == expected
    for task, winner in zip(wave, expected, strict=True):
        for _ in range(2):
            assert projection([task]) == [winner]
        key = ModelKey(backend="native" if winner == "sonnet" else "codex", model=winner)
        reservation = await pool.admit(task.id, key)
        assert projection([task]) == ["sol" if winner == "sonnet" else "sonnet"]
        await pool.release(reservation)
        await pool.release(await pool.admit("standard", ModelKey(backend="native", model="haiku")))
        pool = ExecutionPool(
            execution_id=execution_id,
            feature_id="FEAT-559",
            worktree_path="/test/path",
            roster=roster,
            seats=seats,
            suspension_store=mock_suspension_store,
            initial_exclusions=[],
            rotation_anchors=pool.snapshot().rotation_anchors,
        )


def _weighted_pool(store: Mock, weights: dict, execution_id: str = EXEC_A, strong: bool = False, **kwargs):
    """A pool of MCP codex seats with the given label -> weight, all strong or all plain."""
    seats = [RosterSeat(label=name, backend="codex", model=name, weight=w) for name, w in weights.items()]
    models = [{"canonical_model": n, "backend": "codex", "model": n} for n in weights] if strong else []
    roster = RosterConfig(seats=seats, complexity={"strong_models": models})
    return ExecutionPool(
        execution_id=execution_id,
        feature_id="FEAT-559",
        worktree_path="/test/path",
        roster=roster,
        seats=seats,
        suspension_store=store,
        initial_exclusions=[],
        **kwargs,
    )


def _projected(pool: ExecutionPool) -> str:
    assigner = pool.assigner()
    assert assigner is not None
    return assigner.assign([TaskRef(id="TASK-1", status="pending")], {})[0].tasks[0].seat_label


async def _admit_next(pool: ExecutionPool) -> str:
    label = _projected(pool)
    await pool.release(await pool.admit("TASK-1", ModelKey(backend="codex", model=label)))
    return label


@pytest.mark.parametrize("third", ["ineligible", "busy"])
async def test_an_idle_third_seat_does_not_freeze_the_weighted_share(mock_suspension_store: Mock, third: str) -> None:
    pool = _weighted_pool(mock_suspension_store, {"a": 3, "b": 1, "c": 1})
    if third == "busy":
        await pool.admit("HELD", ModelKey(backend="codex", model="c"))
    picked = []
    for _ in range(24):
        assigner = pool.assigner()
        assert assigner is not None
        chunks = assigner.assign([TaskRef(id="T", status="pending")], {}, eligible_labels={"T": {"a", "b"}})
        label = chunks[0].tasks[0].seat_label
        await pool.release(await pool.admit("T", ModelKey(backend="codex", model=label)))
        picked.append(label)
    assert picked.count("a") == 18 and picked.count("b") == 6


async def test_weighted_share_planning_and_failed_admission_keep_the_cursor(mock_suspension_store: Mock) -> None:
    pool = _weighted_pool(mock_suspension_store, {"a": 3, "b": 1})
    picked = []
    for _ in range(8):
        assert _projected(pool) == _projected(pool)
        with pytest.raises(ValueError):
            await pool.admit("TASK-1", ModelKey(backend="codex", model="missing"))
        picked.append(await _admit_next(pool))
    assert picked == ["a", "a", "a", "b"] * 2


@pytest.mark.parametrize("weights", [{"a": 3, "b": 1}, {"a": 1, "b": 1, "c": 1}])
async def test_reopen_mid_share_continues_the_sequence(mock_suspension_store: Mock, weights: dict) -> None:
    whole = _weighted_pool(mock_suspension_store, weights, strong=True)
    expected = [await _admit_next(whole) for _ in range(12)]
    pool = _weighted_pool(mock_suspension_store, weights, strong=True)
    picked = []
    for _ in range(12):
        picked.append(await _admit_next(pool))
        saved = pool.snapshot()
        pool = _weighted_pool(
            mock_suspension_store,
            weights,
            strong=True,
            rotation_anchors=saved.rotation_anchors,
            rotation_phase=saved.rotation_phase,
        )
    assert picked == expected


async def test_label_only_and_changed_label_snapshots_restore(mock_suspension_store: Mock) -> None:
    weights = {"a": 1, "b": 1, "c": 1}
    legacy = _weighted_pool(mock_suspension_store, weights, strong=True, rotation_anchors=["a"])
    assert await _admit_next(legacy) == "b"
    changed = _weighted_pool(
        mock_suspension_store, {"a": 3, "b": 1}, rotation_anchors=["gone"], rotation_phase={"gone": 2, "a": 99}
    )
    assert await _admit_next(changed) in {"a", "b"}


async def test_uuid_seed_follows_weights(mock_suspension_store: Mock) -> None:
    rng = random.Random(7)
    firsts = [
        _projected(
            _weighted_pool(mock_suspension_store, {"a": 3, "b": 1}, str(UUID(int=rng.getrandbits(128))), strong=True)
        )
        for _ in range(2000)
    ]
    assert 0.72 < firsts.count("a") / len(firsts) < 0.78


async def test_standard_admissions_keep_the_strong_phase(mock_suspension_store: Mock) -> None:
    seats = [
        RosterSeat(label="a", backend="codex", model="a", weight=3),
        RosterSeat(label="b", backend="codex", model="b"),
        RosterSeat(label="p", backend="codex", model="p", weight=2),
    ]
    roster = RosterConfig(
        seats=seats,
        complexity={"strong_models": [{"canonical_model": n, "backend": "codex", "model": n} for n in ("a", "b")]},
    )
    pool = make_pool(EXEC_A, roster, seats, mock_suspension_store)
    picked = []
    for _ in range(4):
        picked.append((await pool.select_free_seat(kind="mcp", tried_seats=set(), eligible_labels={"a", "b"})).label)
        await pool.release(await pool.admit("T", ModelKey(backend="codex", model=picked[-1])))
        await pool.release(await pool.admit("S", ModelKey(backend="codex", model="p")))
    assert picked.count("a") == 3 and picked.count("b") == 1


@pytest.mark.parametrize("kind", ["mcp", "native"])
async def test_busy_positive_never_spills_onto_zero_weight(mock_suspension_store: Mock, kind: str) -> None:
    backend = None if kind == "native" else "codex"
    seats = [
        RosterSeat(label=name, kind=kind, backend=backend, model=name, weight=w)
        for name, w in (("zero", 0), ("pos", 1))
    ]
    pool = make_pool(EXEC_A, RosterConfig(seats=seats), seats, mock_suspension_store)
    key = ModelKey(backend=backend or "native", model="pos")
    held = await pool.admit("T", key)
    assert await pool.select_free_seat(kind=kind, tried_seats=set()) is None
    assigner = pool.assigner()
    assert assigner is not None and assigner.placeable_labels(None) == set()
    assert assigner.placeable_labels({"zero"}) == {"zero"}
    assert (await pool.select_free_seat(kind=kind, tried_seats={"pos"})).label == "zero"
    assert (await pool.select_free_seat(kind=kind, tried_seats=set(), eligible_labels={"zero"})).label == "zero"

    waiter = asyncio.create_task(pool.select_free_seat(kind=kind, tried_seats=set(), wait=True))
    await asyncio.sleep(0)
    assert not waiter.done()
    await pool.release(held)
    assert (await asyncio.wait_for(waiter, 1)).label == "pos"

    await pool.suspend(suspension_for(EXEC_A, key))
    assert (await pool.select_free_seat(kind=kind, tried_seats=set())).label == "zero"
    assert pool.assigner().placeable_labels(None) == {"zero"}


def test_seat_views_report_weight_and_default_keeps_the_fingerprint() -> None:
    plain = RosterConfig(seats=[RosterSeat(label="a", backend="codex", model="a")])
    explicit = RosterConfig(seats=[RosterSeat(label="a", backend="codex", model="a", weight=1)])
    heavy = RosterConfig(seats=[RosterSeat(label="a", backend="codex", model="a", weight=3)])
    assert roster_fingerprint(plain) == roster_fingerprint(explicit) != roster_fingerprint(heavy)
    for roster, weight in ((plain, 1), (explicit, 1), (heavy, 3)):
        pool = make_pool(EXEC_A, roster, list(roster.seats), Mock(spec=CoderSuspensionStore))
        assert pool.view().seats[0].weight == weight
