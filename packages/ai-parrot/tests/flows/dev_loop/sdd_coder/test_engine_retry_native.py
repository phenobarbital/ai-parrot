"""FEAT-1047: the retry ladder after a validation red and after a failed native attempt."""

from __future__ import annotations

import uuid

import pytest

from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    CheapModelIdentity,
    ComplexityPolicy,
    StrongModelIdentity,
)
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey

from .test_engine_dispatch import fake_builder_factory
from .test_engine_validation_gate import FakeSupervisor, _engine, _run_one


def _roster() -> RosterConfig:
    """A native cheap seat, one plain MCP seat and one strong MCP seat."""
    return RosterConfig(
        seats=[
            RosterSeat(label="cheap", kind="native", model="haiku"),
            RosterSeat(label="plain", backend="codex", model="plain-model"),
            RosterSeat(label="strong", backend="google-compat", model="strong-model"),
        ],
        complexity=ComplexityPolicy(
            cheap_models=(CheapModelIdentity(canonical_model="haiku", backend="native", model="haiku"),),
            cheap_max_points=0,
            strong_models=(
                StrongModelIdentity(canonical_model="strong", backend="google-compat", model="strong-model"),
            ),
        ),
    )


async def _failed_native(engine, worktree) -> tuple[str, str]:
    """Plan, prepare the native attempt and record it as failed; returns (execution_id, attempt_uid)."""
    execution_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), execution_id)
    await engine.plan("demo", str(worktree), execution_id=execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
    await engine._write_native_attempt(ctx, prep.attempt_uid, terminal="failed")  # noqa: SLF001
    return execution_id, prep.attempt_uid


async def test_native_failure_climbs_plain_then_strong_as_a_job(git_sandbox_feature, noop_probe):
    """A native first launch still reaches the strong rung, three launches in total."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = fake_builder_factory({"codex": "fail", "google-compat": "fail"})
    engine = SddCoderEngine(
        roster=_roster(), probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )
    execution_id, attempt_uid = await _failed_native(engine, worktree)

    first = await engine._retry_native("demo", str(worktree), "TASK-0001", execution_id, attempt_uid)  # noqa: SLF001
    replay = await engine._retry_native("demo", str(worktree), "TASK-0001", execution_id, attempt_uid)  # noqa: SLF001

    assert first.outcome == "retry_dispatched" and first.job_id
    assert replay.job_id == first.job_id, "a replay must not launch again"
    result = (await engine.wait(first.job_id, 10)).tasks[0]
    assert result.outcome == "failed", result.diagnostics
    assert [a.seat_label for a in result.attempts] == ["cheap", "plain", "strong"]
    assert [a.attempt for a in result.attempts] == [1, 2, 3]
    assert [a.escalated_from for a in result.attempts] == ["", "cheap", "plain"]


async def test_native_retry_is_available_after_a_rejected_merge(git_sandbox_feature, noop_probe):
    """merge() releases the reservation, yet a rejected attempt can still be continued."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = SddCoderEngine(
        roster=_roster(),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    execution_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), execution_id)
    await engine.plan("demo", str(worktree), execution_id=execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)

    rejected = await engine.merge("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    assert rejected.outcome != "merged"
    retry = await engine._retry_native(  # noqa: SLF001
        "demo", str(worktree), "TASK-0001", execution_id, prep.attempt_uid
    )

    assert retry.outcome == "retry_dispatched", retry.diagnostics
    assert (await engine.wait(retry.job_id, 10)).tasks[0].outcome == "merged"


async def test_native_retry_rejects_an_unknown_attempt(git_sandbox_feature, noop_probe):
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = SddCoderEngine(
        roster=_roster(),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    execution_id, _uid = await _failed_native(engine, worktree)

    with pytest.raises(CoderFailure) as excinfo:
        await engine._retry_native("demo", str(worktree), "TASK-0001", execution_id, "nope")  # noqa: SLF001
    assert excinfo.value.code == "attempt_not_found"


@pytest.mark.task_tier_gate
async def test_cheap_seat_gets_the_same_seat_repair_on_a_validation_red(git_sandbox_feature):
    """A red on the cheap ladder is repaired once on the same seat instead of ending the task."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="cheap", backend="nova", model="cheap-model"),
            RosterSeat(label="plain", backend="codex", model="plain-model"),
        ],
        complexity=ComplexityPolicy(
            cheap_models=(CheapModelIdentity(canonical_model="cheap", backend="nova", model="cheap-model"),),
            cheap_max_points=0,
        ),
    )
    engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["failed", "passed"]), roster=roster)

    task = await _run_one(engine, worktree)

    assert task.outcome == "merged", task.diagnostics
    assert [a.seat_label for a in task.attempts] == ["cheap", "cheap"]


async def test_native_retry_waits_for_a_busy_strong_seat(git_sandbox_feature, noop_probe):
    """AC4: with plain capacity suspended, a busy strong seat is waited for, not reported as unavailable."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = SddCoderEngine(
        roster=_roster(),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    execution_id, attempt_uid = await _failed_native(engine, worktree)
    pool = engine._executions[execution_id]  # noqa: SLF001
    pool._seat_views[ModelKey(backend="codex", model="plain-model")].suspended = True  # noqa: SLF001
    holder = await pool.admit("TASK-OTHER", ModelKey(backend="google-compat", model="strong-model"))

    retry = await engine._retry_native("demo", str(worktree), "TASK-0001", execution_id, attempt_uid)  # noqa: SLF001
    assert retry.outcome == "retry_dispatched", retry.diagnostics
    await pool.release(holder)

    result = (await engine.wait(retry.job_id, 10)).tasks[0]
    assert result.outcome == "merged", result.diagnostics
    assert [a.seat_label for a in result.attempts] == ["cheap", "strong"]


async def test_pending_repair_is_not_moved_to_another_native_seat(git_sandbox_feature, noop_probe):
    """A red attempt is repaired on its own seat: a busy seat is reported, never substituted."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="n1", kind="native", model="sonnet"),
            RosterSeat(label="n2", kind="native", model="opus"),
        ]
    )
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=fake_builder_factory({})
    )
    execution_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), execution_id)
    await engine.plan("demo", str(worktree), execution_id=execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    await engine.merge("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    engine._validation_reds[(execution_id, "TASK-0001")] = (prep.branch, 1, "tests red")  # noqa: SLF001
    await engine._executions[execution_id].admit(  # noqa: SLF001
        "TASK-OTHER", ModelKey(backend="native", model=prep.model)
    )

    with pytest.raises(CoderFailure) as excinfo:
        await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id=execution_id)
    assert excinfo.value.code == "seat_busy"
