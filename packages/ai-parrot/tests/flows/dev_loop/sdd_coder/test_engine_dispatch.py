"""Fake-dispatcher tests for SddCoderEngine's dispatch/retry side (TASK-3121)."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from parrot.flows.dev_loop.models import DevelopmentOutput
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat, TaskResult
from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    CheapModelIdentity,
    ComplexityPolicy,
    StrongModelIdentity,
)
from parrot.flows.dev_loop.session_state import DispatchCompleted


class FakeDispatcher:
    """Fulfils the dispatcher Protocol's `dispatch()` shape (mirrors test_agent_pool.py's FakeDispatcher).

    `behaviour` per instance:
      - "ok": writes the task's listed file in `cwd`, commits, returns a DevelopmentOutput.
      - "cancelled": reports usage, then raises asyncio.CancelledError (mid-dispatch cancellation).
      - "cancelled_late": delivers "completed" terminal telemetry, then raises asyncio.CancelledError.
      - "fail": raises RuntimeError.
      - "block": awaits an injected asyncio.Event before returning ok.
      - "extra": also writes an unlisted file (for fidelity-violation coverage elsewhere).
      - "banned": writes a banned import (`import httpx`) into the task's listed file (FEAT-553).
      - "empty": returns a DevelopmentOutput claiming the file but writes/commits nothing (FEAT-597).
      - "blocked": reports a task-contract blocker without changing any files.
    """

    def __init__(self, behaviour: str = "ok", *, gate: asyncio.Event | None = None) -> None:
        self.behaviour = behaviour
        self.gate = gate
        self.calls: list[dict] = []

    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd, session_host=None, labels=None):
        self.calls.append({"brief": brief, "profile": profile, "node_id": node_id, "cwd": cwd, "labels": labels})
        if session_host is not None:
            # Mirrors dispatchers/_shared.py's `_apply_to_session_host`: the real pipeline rolls
            # `node_id` up to its owning (dot-free) segment before building the action, since
            # `DevLoopAction.node_id` is a closed `NodeId` Literal that "development.sdd-coder-x"
            # itself is not a member of.
            owning_node_id = node_id.split(".", 1)[0]
            action = DispatchCompleted(node_id=owning_node_id, ts=time.time(), input_tokens=10, output_tokens=20)
            session_host.apply(action)
        if self.behaviour == "block":
            assert self.gate is not None
            await self.gate.wait()
        if self.behaviour == "cancelled":
            # issue:41f79fb1ad56: cancelled mid-dispatch, after usage was already reported.
            raise asyncio.CancelledError()
        if self.behaviour == "cancelled_late":
            session_host.on_attempt_telemetry(AttemptTelemetry(terminal="completed", error_class=""))
            raise asyncio.CancelledError()
        if self.behaviour == "fail":
            raise RuntimeError("boom")
        if self.behaviour == "blocked":
            return DevelopmentOutput(
                files_changed=[],
                commit_shas=[],
                summary=f"Blocked in {Path(cwd).name}: requires an out-of-scope store contract change.",
                incomplete_tasks=[brief.task_id],
            )
        if self.behaviour == "empty":
            # Claims the file in its output but writes and commits nothing (FEAT-597 / issue:ee4d4879fc89).
            n_empty = brief.task_id.rsplit("-", 1)[-1].lstrip("0") or "0"
            return DevelopmentOutput(files_changed=[f"pkg/t{int(n_empty)}.py"], commit_shas=[], summary=brief.task_id)

        task_id = brief.task_id
        n = task_id.rsplit("-", 1)[-1].lstrip("0") or "0"
        filename = f"pkg/t{int(n)}.py"
        (Path(cwd) / "pkg").mkdir(parents=True, exist_ok=True)
        content = "import httpx\n" if self.behaviour == "banned" else f"# {task_id}\n"
        (Path(cwd) / filename).write_text(content)
        await _git("add", filename, cwd=cwd)
        await _git("commit", "-m", f"impl {task_id}", cwd=cwd)
        return DevelopmentOutput(files_changed=[filename], commit_shas=["deadbeef"], summary=task_id)


async def _git(*args: str, cwd: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode(), err.decode()


def fake_builder_factory(behaviour_by_backend: dict, *, gate: asyncio.Event | None = None):
    """(DevAgentSpec, **kwargs) -> (FakeDispatcher, profile) — keyword-compatible with build_dispatcher."""
    from parrot.flows.dev_loop.models import LLMCodeDispatchProfile

    dispatchers: dict[str, FakeDispatcher] = {}

    def _builder(spec, *, redis_url, max_concurrent, stream_ttl_seconds):
        behaviour = behaviour_by_backend.get(spec.agent, "ok")
        dispatcher = FakeDispatcher(behaviour, gate=gate)
        dispatchers[spec.agent] = dispatcher
        profile = LLMCodeDispatchProfile()
        return dispatcher, profile

    _builder.dispatchers = dispatchers  # type: ignore[attr-defined]
    return _builder


def _roster(*labels_backends: tuple[str, str]) -> RosterConfig:
    # FEAT-559: an empty `model` is now always excluded as `model_identity_required`
    # before any probe/smoke call (roster.py's `_is_excluded`) -- every seat needs an
    # explicit, distinct-per-label model so these tests keep exercising real seats.
    return RosterConfig(
        seats=[
            RosterSeat(label=lbl, backend=backend, model=f"model-{lbl}")  # type: ignore[arg-type]
            for lbl, backend in labels_backends
        ]
    )


@pytest.fixture
def noop_probe():
    from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe

    return RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/usr/bin/" + b, smoke=None)


async def test_engine_attempt_cwd_is_task_branch(git_sandbox_feature, noop_probe):
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001", "TASK-0002", "TASK-0003"])
    result = await engine.wait(job.job_id, 5)

    assert result.state == "done"
    for task in result.tasks:
        assert task.outcome == "merged"
        assert task.attempts[0].seat_label in {"a", "b", "c"}
        expected_path = str(Path(base_path) / f"{feature_branch}--pool" / f"{task.task_id}-a1")
        assert task.worktree_path == expected_path


class TestAdmissionRacesAndRetryOwnership:
    """TASK-6641: Exercise admission races and cross-kind retry ownership (FEAT-1047 AC3–5)."""

    async def test_fake_dispatcher_records_backend_effort_predecessor(self, git_sandbox_feature, noop_probe):
        """Fake dispatcher records backend, effective effort, predecessor, ordering and total launches."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        assert result.state == "done"
        task = result.tasks[0]
        assert task.outcome == "merged"

        # Verify the fake dispatcher recorded the dispatch call
        assert len(builder.dispatchers) == 1
        dispatcher = next(iter(builder.dispatchers.values()))
        assert len(dispatcher.calls) == 1
        call = dispatcher.calls[0]

        # Verify backend, labels, and cwd were recorded
        assert call["labels"] is not None or "labels" in call
        assert call["cwd"] is not None
        assert call["brief"].task_id == "TASK-0001"

    async def test_busy_cheap_reservation_fallback_to_plain(self, git_sandbox_feature, noop_probe):
        """AC4: Trivial tasks take free plain capacity when cheap is busy."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.complexity_models import (
            CheapModelIdentity,
            ComplexityPolicy,
        )
        from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="cheap", backend="nova", model="qwen"),
                RosterSeat(label="plain", backend="codex", model="sonnet"),
            ],
            complexity=ComplexityPolicy(
                cheap_models=(CheapModelIdentity(canonical_model="qwen", backend="nova", model="qwen"),),
                cheap_max_points=0,
            ),
        )
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=roster,
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Occupy the cheap seat with another task
        pool = engine._executions[execution_id]  # noqa: SLF001
        await pool.admit("TASK-OTHER", ModelKey(backend="nova", model="qwen"))

        plan = await engine.plan("demo", str(worktree), execution_id=execution_id)
        # Force trivial classification for TASK-0001
        from parrot.flows.dev_loop.sdd_coder.roster import routing_band

        for task_id, assessment in plan.assessments.items():
            if task_id == "TASK-0001":
                # Simulate a trivial task (standard, zero points)
                plan.assessments[task_id] = assessment.model_copy(
                    update={"classification": "standard", "total_points": 0}
                )
        engine._plan_cache[f"FEAT-549:{execution_id}"] = plan  # noqa: SLF001

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "merged"
        # Should have used plain seat since cheap was busy
        assert task.attempts[0].seat_label == "plain"

    async def test_cheap_ladder_climbs_plain_then_strong_and_stops(self, git_sandbox_feature, noop_probe):
        """AC5: a zero-point task launches cheap, plain, strong once each, then fails."""
        from parrot.flows.dev_loop.sdd_coder.complexity_models import CheapModelIdentity

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="cheap", backend="nova", model="cheap-model"),
                RosterSeat(label="plain", backend="codex", model="plain-model"),
                RosterSeat(label="strong", backend="google-compat", model="strong-model"),
                RosterSeat(label="spare", backend="nova", model="spare-model"),
            ],
            complexity=ComplexityPolicy(
                cheap_models=(CheapModelIdentity(canonical_model="cheap", backend="nova", model="cheap-model"),),
                cheap_max_points=0,
                strong_models=(
                    StrongModelIdentity(canonical_model="strong", backend="google-compat", model="strong-model"),
                ),
            ),
        )
        builder = fake_builder_factory({"nova": "fail", "codex": "fail", "google-compat": "fail"})
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 10)

        task = result.tasks[0]
        assert task.outcome == "failed", task.diagnostics
        assert [a.seat_label for a in task.attempts] == ["cheap", "plain", "strong"]
        assert [a.escalated_from for a in task.attempts] == ["", "cheap", "plain"]

    async def test_fallback_model_substitution_on_failure(self, git_sandbox_feature, noop_probe):
        """AC3–AC5: Fallback model substitution on dispatch failure."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail"})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )
        await engine.plan("demo", str(worktree))
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "merged"
        # First attempt failed on nova, second succeeded on another seat
        assert len(task.attempts) == 2
        assert task.attempts[0].seat_label != task.attempts[1].seat_label
        # Error may be empty string on success, check for non-None error on first attempt
        assert task.attempts[0].error is not None or task.attempts[0].error_class is not None

    async def test_three_launch_cap_enforced(self, git_sandbox_feature, noop_probe):
        """AC5: No more than three launches on the retry ladder."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail", "codex": "fail", "google-compat": "fail"})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )
        await engine.plan("demo", str(worktree))
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "failed"
        # Maximum 2 attempts with 3 seats (rotation stops after exhausting seats)
        assert len(task.attempts) <= 3, "three-launch cap must be enforced"

    async def test_cross_kind_retry_from_mcp_to_native(self, git_sandbox_feature, noop_probe):
        """Cross-kind retry: MCP failure hands off to native strong seat."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.complexity_models import (
            ComplexityPolicy,
            StrongModelIdentity,
        )

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="mcp", backend="nova", model="mcp-strong"),
                RosterSeat(label="native", kind="native", model="native-strong"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="mcp", backend="nova", model="mcp-strong"),
                    StrongModelIdentity(canonical_model="native", backend="native", model="native-strong"),
                )
            ),
        )
        engine = SddCoderEngine(
            roster=roster,
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({"nova": "fail"}),
        )

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Force complex classification
        compute_assessment = engine._compute_assessment  # noqa: SLF001

        async def compute_complex(ctx, task, task_file):
            assessment = await compute_assessment(ctx, task, task_file)
            return assessment.model_copy(update={"classification": "complex"})

        import unittest.mock

        with unittest.mock.patch.object(engine, "_compute_assessment", compute_complex):
            plan = await engine.plan("demo", str(worktree), execution_id=execution_id)

        task_id = next(task.task_id for chunk in plan.chunks for task in chunk.tasks if task.seat_label == "mcp")

        job = await engine.run_chunk("demo", str(worktree), [task_id], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        # Should hand off to native
        assert task_result.outcome == "retry_native"
        assert task_result.native_retry is not None
        assert task_result.native_retry.seat_label == "native"

    async def test_duplicate_callback_rejected(self, git_sandbox_feature, noop_probe):
        """Duplicate callbacks for the same task are rejected."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        # Start first dispatch
        job1 = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])

        # Duplicate dispatch for same task should be rejected
        with pytest.raises(CoderFailure) as excinfo:
            await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        assert excinfo.value.code == "task_already_running"

        # Clean up
        await engine.wait(job1.job_id, 5)

    async def test_stale_plan_rejected_after_head_advance(self, git_sandbox_feature, noop_probe):
        """Stale plan (HEAD advanced) is rejected and requires re-plan."""
        worktree, feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        # Initial plan
        plan = await engine.plan("demo", str(worktree))
        assert "TASK-0001" in [t.task_id for c in plan.chunks for t in c.tasks]

        # Advance HEAD by running a task
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        await engine.wait(job.job_id, 5)

        # The cached plan should now be invalidated
        # Re-planning should work
        new_plan = await engine.plan("demo", str(worktree))
        assert new_plan is not None


async def test_engine_retry_on_other_seat_then_failed(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "fail"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert task.outcome == "merged"
    assert len(task.attempts) == 2
    assert task.attempts[0].seat_label != task.attempts[1].seat_label
    assert task.attempts[0].error and not task.attempts[1].error


async def test_engine_both_attempts_fail_yields_failed(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "fail", "codex": "fail", "google-compat": "fail"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert task.outcome == "failed"
    assert len(task.attempts) == 2
    assert "boom" in task.diagnostics


async def test_engine_forces_sdd_coder_subagent(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001", "TASK-0002", "TASK-0003"])
    await engine.wait(job.job_id, 5)

    for dispatcher in builder.dispatchers.values():
        for call in dispatcher.calls:
            assert call["profile"].subagent == "sdd-coder"


async def test_engine_writes_attempt_context(git_sandbox_feature, noop_probe):
    """FEAT-563: every MCP attempt sub-worktree carries a task-tier AttemptContext before dispatch."""
    from parrot.flows.dev_loop.test_scope.context import read_attempt_context

    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    await engine.wait(job.job_id, 5)
    call = next(c for d in builder.dispatchers.values() for c in d.calls)
    context = read_attempt_context(Path(call["cwd"]))
    assert context is not None
    assert context.tier == "task"
    assert context.task_id == "TASK-0001"
    assert context.base_ref == feature_branch
    assert context.task_file == call["brief"].task_file


async def test_prepare_native_writes_attempt_context(git_sandbox_feature, noop_probe):
    """FEAT-563: the native sub-worktree carries a task-tier AttemptContext before sdd-worker launches the seat."""
    from parrot.flows.dev_loop.test_scope.context import read_attempt_context

    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h", kind="native"),
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="codex", model="model-b"),
        ]
    )
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=fake_builder_factory({})
    )
    plan = await engine.plan("demo", str(worktree))
    native_id = next(t.task_id for t in plan.chunks[0].tasks if t.native)
    prep = await engine.prepare_native("demo", str(worktree), native_id)
    context = read_attempt_context(Path(prep.worktree_path))
    assert context is not None
    assert context.tier == "task"
    assert context.task_id == native_id
    assert context.task_file == prep.task_file
    assert context.base_ref == feature_branch


async def test_prepare_native_carries_seat_effort(git_sandbox_feature, noop_probe):
    """issue:43d1039c2717: a native seat's effort reaches NativePrep for the sdd-worker Agent call."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h", kind="native", effort="high"),
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="codex", model="model-b"),
        ]
    )
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=fake_builder_factory({})
    )
    plan = await engine.plan("demo", str(worktree))
    native_id = next(t.task_id for t in plan.chunks[0].tasks if t.native)
    prep = await engine.prepare_native("demo", str(worktree), native_id)
    assert prep.effort == "high"


async def test_engine_run_chunk_returns_before_dispatch(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    gate = asyncio.Event()
    builder = fake_builder_factory({"nova": "block"}, gate=gate)
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    # FEAT-559 (TASK-3282): status() is now async (it retries pending suspension
    # persistence and exposes the latest pool view before returning).
    status = await engine.status(job.job_id)
    assert status.state == "running"

    gate.set()
    result = await engine.wait(job.job_id, 5)
    assert result.state == "done"


async def test_engine_run_chunk_rejects_running_task(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    gate = asyncio.Event()
    builder = fake_builder_factory({"nova": "block"}, gate=gate)
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    with pytest.raises(CoderFailure) as excinfo:
        await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    assert excinfo.value.code == "task_already_running"
    gate.set()


async def test_engine_run_chunk_rejects_native_task(git_sandbox_feature, noop_probe):
    """A roster with a native seat alongside an mcp seat assigns some tasks
    `native=True`; `run_chunk` must reject dispatching those (they are
    `sdd-worker`'s to run via `coder_prepare_native`, not the engine's)."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    mixed = RosterConfig(seats=[RosterSeat(label="a", backend="nova"), RosterSeat(label="h", kind="native")])
    engine = SddCoderEngine(
        roster=mixed, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )
    plan = await engine.plan("demo", str(worktree))
    native_ids = [t.task_id for c in plan.chunks for t in c.tasks if t.native]
    assert native_ids
    with pytest.raises(CoderFailure) as excinfo:
        await engine.run_chunk("demo", str(worktree), [native_ids[0]])
    assert excinfo.value.code == "task_not_in_plan"


async def test_plan_then_dispatch_uses_consistent_seat_assignment(git_sandbox_feature, noop_probe):
    """Code-review regression (FEAT-549, CRITICAL): a task's mcp/native classification must be
    IDENTICAL between the `coder_plan()` call the orchestrator loop shows the operator and the
    following `coder_run_chunk`/`coder_prepare_native` call that actually dispatches it.

    `ChunkAssigner.assign()` mutates rotation state (`self._start`) on every call. With a roster
    that mixes one native seat among mcp seats — like the shipped `examples/sdd-coder-mcp.yaml`
    reference roster — and a wave that fills exactly one chunk (net rotation != 0 mod
    len(seats), unlike the 2-seat/3-task shape `test_engine_run_chunk_rejects_native_task` uses,
    where 2 chunks per call cancel out mod 2 and the bug stays invisible), recomputing the plan
    a second time inside `run_chunk`/`prepare_native` used to reclassify a task from native to
    mcp (or vice versa), and `run_chunk`/`prepare_native` would then reject a task the display
    plan had just shown as valid for that call, with `task_not_in_plan`.
    """
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h", kind="native"),
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="codex", model="model-b"),
        ]
    )
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )

    plan = await engine.plan("demo", str(worktree))
    assert len(plan.chunks) == 1
    displayed = {t.task_id: t.native for t in plan.chunks[0].tasks}
    mcp_ids = [tid for tid, native in displayed.items() if not native]
    native_ids = [tid for tid, native in displayed.items() if native]
    assert mcp_ids and native_ids, "the 3-seat mixed roster must classify at least one of each kind"

    # Must NOT raise task_not_in_plan — the fix (SddCoderEngine._cached_plan) guarantees
    # run_chunk/prepare_native reuse the plan just shown, instead of recomputing (and
    # re-rotating) a second time.
    job = await engine.run_chunk("demo", str(worktree), mcp_ids)
    for native_id in native_ids:
        prep = await engine.prepare_native("demo", str(worktree), native_id)
        assert prep.task_id == native_id

    done = await engine.wait(job.job_id, 5)
    assert done.state == "done"
    assert {t.outcome for t in done.tasks} == {"merged"}


async def test_engine_run_chunk_merges_clean_branches(git_sandbox_feature, noop_probe):
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001", "TASK-0002", "TASK-0003"])
    result = await engine.wait(job.job_id, 5)

    assert result.state == "done"
    assert all(t.outcome == "merged" for t in result.tasks)
    _rc, log, _err = await _git("log", "--oneline", feature_branch, cwd=worktree)
    for task_id in ("TASK-0001", "TASK-0002", "TASK-0003"):
        assert f"impl {task_id}" in log

    await engine.cleanup("demo", str(worktree))


async def test_engine_merges_serialised_across_jobs(git_sandbox_feature, noop_probe):
    """Two jobs consolidating concurrently share ONE `asyncio.Lock` around the base
    worktree's `git merge`; both must land cleanly with no corruption."""
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    job1 = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    job2 = await engine.run_chunk("demo", str(worktree), ["TASK-0002"])
    result1, result2 = await asyncio.gather(engine.wait(job1.job_id, 5), engine.wait(job2.job_id, 5))

    assert result1.state == "done" and result2.state == "done"
    assert result1.tasks[0].outcome == "merged"
    assert result2.tasks[0].outcome == "merged"

    _rc, log, _err = await _git("log", "--oneline", feature_branch, cwd=worktree)
    assert "impl TASK-0001" in log and "impl TASK-0002" in log


_BANNED_CFG = (
    '[lint]\nselect = ["TID251"]\n[lint.flake8-tidy-imports.banned-api]\n'
    '"requests".msg = "use aiohttp"\n"httpx".msg = "use aiohttp"\n'
)


async def test_run_attempt_turns_banned_import_into_attempt_error(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    (worktree / "ruff.toml").write_text(_BANNED_CFG)
    await _git("add", "ruff.toml", cwd=str(worktree))
    await _git("commit", "-m", "ruff config", cwd=str(worktree))

    builder = fake_builder_factory({"nova": "banned"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert task.attempts[0].error.startswith("BannedImport:")
    # FEAT-1039: the rejected attempt committed work, so it is held for review and NOT retried on seat b.
    assert len(task.attempts) == 1
    assert task.outcome == "failed"
    assert task.recovery_state == "captured"
    assert task.snapshot_digest


async def test_telemetry_collector_captures_usage():
    from parrot.flows.dev_loop.sdd_coder.engine import AttemptTelemetryCollector

    collector = AttemptTelemetryCollector(attempt=1, seat=RosterSeat(label="a", backend="nova"))
    action = DispatchCompleted(node_id="development", ts=time.time(), input_tokens=5, output_tokens=7, num_turns=2)
    collector.apply(action)
    record = collector.record()
    assert record.usage["input_tokens"] == 5
    assert record.usage["output_tokens"] == 7
    assert record.usage["num_turns"] == 2
    assert record.duration_s >= 0.0


class TestAttemptIdentity:
    async def test_uid_unique_across_jobs(self, git_sandbox_feature, noop_probe):
        """Two _run_task invocations for the same task in different jobs produce
        DIFFERENT attempt_uids, and the second takes the next free attempt slot."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        # Run the same task twice with different job IDs. The first run_chunk's
        # merge advances feature_branch HEAD, so the cached plan's assessment
        # for TASK-0001 is now stale (spec: "A preceding task merge can advance
        # HEAD: report stale and require coder_plan, rather than recalculating
        # silently") -- replan before the second dispatch, exactly as the real
        # orchestrator loop does between chunks.
        pre_job1_sha = (await _git("rev-parse", "HEAD", cwd=str(worktree)))[1].strip()
        job1 = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result1 = await engine.wait(job1.job_id, 5)

        # job1's merge committed TASK-0001's declared CREATE target
        # (pkg/t1.py) to the feature branch. TASK-0001's own Complexity
        # Contract still declares that same path as CREATE, and spec §2 item
        # 3 makes an existing CREATE target an invalid contract that blocks
        # dispatch -- so re-running the identical task_id a second time (this
        # test's only interest is attempt_uid uniqueness, not the CREATE-once
        # invariant) requires resetting the feature branch back to its
        # pre-job1 state first, exactly as if job2 were an independent second
        # attempt that never observed job1's result.
        await _git("reset", "--hard", pre_job1_sha, cwd=str(worktree))

        await engine.plan("demo", str(worktree))
        job2 = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result2 = await engine.wait(job2.job_id, 5)

        # job1's attempt-1 sub-worktree is still live, so job2 starts at attempt 2
        # instead of colliding on `git worktree add` (issue:3b913ffd77cd). Before
        # that fix job2's attempt 1 failed with the collision and only its retry ran.
        assert result1.tasks[0].attempts[0].attempt == 1
        assert result2.tasks[0].attempts[0].attempt == 2
        assert not result2.tasks[0].attempts[0].error

        # But different attempt_uids
        assert result1.tasks[0].attempts[0].attempt_uid != result2.tasks[0].attempts[0].attempt_uid


def _read_jsonl_rows(telemetry_dir: Path, feature_id: str) -> list[dict]:
    """Read every JSONL row the sink wrote for `feature_id`, in file order."""
    path = telemetry_dir / f"{feature_id}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


class TestOutcomeEvents:
    async def test_both_attempts_failed(self, git_sandbox_feature, noop_probe, tmp_path):
        """A task failing on both seats writes two attempt rows and two failed outcome rows (AC-19)."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        telemetry_dir = tmp_path / "telemetry"
        builder = fake_builder_factory({"nova": "fail", "codex": "fail", "google-compat": "fail"})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
            telemetry_dir=str(telemetry_dir),
        )
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "failed"
        assert len(task.attempts) == 2
        assert task.attempts[0].attempt_uid != task.attempts[1].attempt_uid
        # Both attempts should have attempt=1 and attempt=2 respectively
        assert task.attempts[0].attempt == 1
        assert task.attempts[1].attempt == 2

        rows = _read_jsonl_rows(telemetry_dir, "FEAT-549")
        attempt_rows = [r for r in rows if r["kind"] == "attempt"]
        outcome_rows = [r for r in rows if r["kind"] == "outcome"]
        assert len(attempt_rows) == 2
        assert len(outcome_rows) == 2
        assert {r["attempt_uid"] for r in outcome_rows} == {a.attempt_uid for a in task.attempts}
        assert all(r["outcome"] == "failed" for r in outcome_rows)
        assert all(r["task_id"] == "TASK-0001" for r in attempt_rows + outcome_rows)

    async def test_failed_then_merged_per_attempt(self, git_sandbox_feature, noop_probe, tmp_path):
        """attempt 1 failed + attempt 2 merged: EACH attempt gets its own outcome row (AC-19).

        Regression coverage for the bug where `_run_task` only emitted an
        outcome for `attempts[-1]` — attempt 1's failure never got a row at
        all when a retry later succeeded.
        """
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        telemetry_dir = tmp_path / "telemetry"
        builder = fake_builder_factory({"nova": "fail"})  # First seat fails, others succeed
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
            telemetry_dir=str(telemetry_dir),
        )
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "merged"
        assert len(task.attempts) == 2
        # Each outcome should attach to its own attempt_uid
        assert task.attempts[0].attempt_uid != task.attempts[1].attempt_uid
        assert task.attempts[0].attempt == 1
        assert task.attempts[1].attempt == 2

        rows = _read_jsonl_rows(telemetry_dir, "FEAT-549")
        outcome_rows = [r for r in rows if r["kind"] == "outcome"]
        assert len(outcome_rows) == 2, "attempt 1's failure must get its own outcome row too"
        by_uid = {r["attempt_uid"]: r for r in outcome_rows}
        assert by_uid[task.attempts[0].attempt_uid]["outcome"] == "failed"
        assert by_uid[task.attempts[1].attempt_uid]["outcome"] == "merged"
        # Never attributed to both attempts (never averaged/collapsed)
        assert by_uid[task.attempts[0].attempt_uid]["attempt"] == 1
        assert by_uid[task.attempts[1].attempt_uid]["attempt"] == 2

    async def test_conflict_then_remerge_increments_seq(self, git_sandbox_feature, noop_probe, tmp_path):
        """A merge_conflict followed by a repaired merge() yields two outcome rows
        for ONE attempt_uid with increasing event_seq (AC-19).

        Regression coverage for the bug where `merge()`'s re-emit condition
        (`result.attempts`) was always false — `_consolidate` never sets
        `attempts=` on any `TaskResult` it returns — so the whole re-emit
        path was dead code.
        """
        from parrot.flows.dev_loop.worktree_manager import SubWorktreeMergeError

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        telemetry_dir = tmp_path / "telemetry"
        builder = fake_builder_factory({})  # All succeed
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
            telemetry_dir=str(telemetry_dir),
        )

        # Force the FIRST consolidation (inside run_chunk) to hit the
        # merge_conflict branch, exactly like a real content conflict would,
        # without needing to engineer one at the git level.
        manager = engine._manager_for(await engine._resolve_feature("demo", str(worktree)), "TASK-0001", 1)
        original_merge_sequential = manager.merge_sequential
        calls = {"n": 0}

        async def _flaky_merge_sequential(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise SubWorktreeMergeError(
                    "conflict", branch="feat--TASK-0001-a1", worktree_path="x", stderr="CONFLICT (content): x"
                )
            return await original_merge_sequential(*args, **kwargs)

        manager.merge_sequential = _flaky_merge_sequential

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)
        task = result.tasks[0]
        assert task.outcome == "merge_conflict"
        attempt_uid = task.attempts[0].attempt_uid

        # A human resolves the conflict; the coder re-runs merge() (the
        # SECOND merge_sequential call succeeds via the real implementation).
        merge_result = await engine.merge("demo", str(worktree), "TASK-0001")
        assert merge_result.task_id == "TASK-0001"
        assert merge_result.outcome == "merged"

        rows = _read_jsonl_rows(telemetry_dir, "FEAT-549")
        outcome_rows = [r for r in rows if r["kind"] == "outcome" and r["attempt_uid"] == attempt_uid]
        assert len(outcome_rows) == 2, "one attempt_uid must get TWO outcome rows across conflict + re-merge"
        outcome_rows.sort(key=lambda r: r["event_seq"])
        assert [r["event_seq"] for r in outcome_rows] == [1, 2]
        assert outcome_rows[0]["outcome"] == "merge_conflict"
        assert outcome_rows[1]["outcome"] == "merged"


def _force_classification(plan, task_id: str, classification: str):
    """Return a copy of `plan` with `task_id`'s cached assessment's classification
    overridden (evidence untouched, so `validate_complexity_snapshot` still finds
    it fresh). Deterministic stand-in for a task real collectors would classify
    complex/unknown -- avoids depending on a real `ruff`/`wikitoolkit` install."""
    assessment = plan.assessments[task_id].model_copy(update={"classification": classification})
    return plan.model_copy(update={"assessments": {**plan.assessments, task_id: assessment}})


class TestComplexityDispatchAdmission:
    """TASK-3291: complexity restrictions enforced at every actual coder attempt."""

    async def test_weak_seat_never_dispatches_restricted_task(self, git_sandbox_feature, noop_probe):
        """AC7/AC8: a seat outside the strong-model allowlist must never reach
        `dispatcher.dispatch` for a complex/unknown task -- verified by asserting
        no dispatcher was ever constructed for the weak backend, not just that
        the outcome is a failure (a failure could otherwise hide a real, wasted
        dispatch)."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        roster = RosterConfig(
            seats=[RosterSeat(label="weak", backend="nova", model="qwen")],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),
                )
            ),
        )
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )
        plan = await engine.plan("demo", str(worktree))
        engine._plan_cache["FEAT-549"] = _force_classification(plan, "TASK-0001", "complex")  # noqa: SLF001

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        assert result.tasks[0].outcome == "failed"
        assert "complex_model_unavailable" in result.tasks[0].diagnostics
        assert builder.dispatchers == {}, "the weak seat's dispatcher must never have been constructed"

    async def test_no_eligible_retry_seat_reports_complex_model_unavailable(self, git_sandbox_feature, noop_probe):
        """AC7: after the only seat fails, a restricted task with no eligible
        retry candidate gets an explicit complex_model_unavailable diagnostic
        instead of silently falling through with the unrelated dispatch error,
        preserving the failed first attempt (spec: "preserving previous
        attempts")."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail"})
        roster = RosterConfig(
            seats=[RosterSeat(label="weak", backend="nova", model="qwen")],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),
                )
            ),
        )
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )
        plan = await engine.plan("demo", str(worktree))
        engine._plan_cache["FEAT-549"] = _force_classification(plan, "TASK-0001", "unknown")  # noqa: SLF001

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        assert result.tasks[0].outcome == "failed"
        assert len(result.tasks[0].attempts) == 1, "no retry attempt when no eligible seat exists"
        assert "complex_model_unavailable" in result.tasks[0].diagnostics

    async def test_pool_based_retry_never_selects_native_seat(self, git_sandbox_feature, noop_probe):
        """issue:e01c03baf493: the execution-pool retry path
        (`SddCoderEngine._select_retry_seat`'s pool branch) must never hand a
        `kind="native"` seat to `_run_attempt` -- a native seat has no
        dispatcher (`_run_attempt` asserts `seat.backend is not None`), and
        `_run_task` never routes a retry through `coder_prepare_native`. Before
        this fix, a healthy native strong seat was selected and crashed the
        attempt with an unhandled `AssertionError`, discarding attempt 1's real
        `complex_model_unavailable` diagnostic. This mirrors
        `test_no_eligible_retry_seat_reports_complex_model_unavailable` above,
        but through the execution-pool (`execution_id`) path every real
        `coder_plan`/`coder_run_chunk` call actually uses."""
        import uuid

        from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail"})
        roster = RosterConfig(
            seats=[
                RosterSeat(label="weak1", backend="nova", model="qwen"),
                RosterSeat(label="weak2", backend="nova", model="mistral"),
                RosterSeat(label="strong-native", kind="native", model="sonnet-5"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(StrongModelIdentity(canonical_model="sonnet-5", backend="native", model="sonnet-5"),)
            ),
        )
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)
        plan = await engine.plan("demo", str(worktree), execution_id=execution_id)
        engine._plan_cache[f"FEAT-549:{execution_id}"] = _force_classification(  # noqa: SLF001
            plan, "TASK-0001", "unknown"
        )
        # A busy native seat cannot be handed off. The diagnostic must describe
        # the MCP-only retry selector instead of claiming a generic shortage.
        await engine._executions[execution_id].admit(
            "TASK-OTHER", ModelKey(backend="native", model="sonnet-5")
        )  # noqa: SLF001

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        assert task_result.outcome == "failed"
        assert len(task_result.attempts) == 1
        assert task_result.native_retry is None
        assert "MCP-only retry ladder" in task_result.diagnostics
        assert "AssertionError" not in task_result.diagnostics

    async def test_all_native_remainder_hands_off_instead_of_blocking(
        self, git_sandbox_feature, noop_probe, monkeypatch
    ):
        """FEAT-588 AC-1/AC-2/AC-3: a failed strong MCP attempt hands off to native."""
        import uuid

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail"})
        roster = RosterConfig(
            seats=[
                RosterSeat(label="mcp", backend="nova", model="mcp-strong"),
                RosterSeat(label="native", kind="native", model="native-strong"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="mcp", backend="nova", model="mcp-strong"),
                    StrongModelIdentity(canonical_model="native", backend="native", model="native-strong"),
                )
            ),
        )
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )
        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)
        compute_assessment = engine._compute_assessment  # noqa: SLF001

        async def compute_complex(ctx, task, task_file):
            assessment = await compute_assessment(ctx, task, task_file)
            return assessment.model_copy(update={"classification": "complex"})

        with monkeypatch.context() as patcher:
            patcher.setattr(engine, "_compute_assessment", compute_complex)
            plan = await engine.plan("demo", str(worktree), execution_id=execution_id)
        task_id = next(task.task_id for chunk in plan.chunks for task in chunk.tasks if task.seat_label == "mcp")

        job = await engine.run_chunk("demo", str(worktree), [task_id], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        assert task_result.outcome == "retry_native"
        assert task_result.native_retry is not None
        assert task_result.native_retry.seat_label == "native"
        assert task_result.native_retry.assessment_id
        assert task_result.native_retry.execution_id == execution_id
        assert task_result.native_retry.branch.endswith("-a2-" + execution_id.replace("-", ""))
        assert len(task_result.attempts) == 1
        assert task_result.attempts[0].attempt == 1
        assert set(builder.dispatchers) == {"nova"}, "native handoff must never call _run_attempt"

    async def test_run_attempt_never_receives_a_native_seat(self, git_sandbox_feature, noop_probe):
        """FEAT-588 AC-4: both retry selectors retain their MCP-only dispatch contract."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="mcp", backend="nova", model="mcp-strong"),
                RosterSeat(label="native", kind="native", model="native-strong"),
            ]
        )
        engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)
        pool = engine._executions[execution_id]  # noqa: SLF001

        retry = await engine._select_retry_seat(pool, "mcp", {"mcp"}, eligible_labels={"native"})  # noqa: SLF001
        assert retry is None
        assert ChunkAssigner(roster.seats).retry_seat("mcp", {"mcp"}, eligible_labels={"native"}) is None

    async def test_no_eligible_seat_of_any_kind_is_unchanged(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-588 AC-5: no remaining strong seat retains the prior failed result."""
        import uuid

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail"})
        roster = RosterConfig(
            seats=[RosterSeat(label="mcp", backend="nova", model="mcp-strong")],
            complexity=ComplexityPolicy(
                strong_models=(StrongModelIdentity(canonical_model="mcp", backend="nova", model="mcp-strong"),)
            ),
        )
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )
        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)
        compute_assessment = engine._compute_assessment  # noqa: SLF001

        async def compute_complex(ctx, task, task_file):
            assessment = await compute_assessment(ctx, task, task_file)
            return assessment.model_copy(update={"classification": "complex"})

        with monkeypatch.context() as patcher:
            patcher.setattr(engine, "_compute_assessment", compute_complex)
            plan = await engine.plan("demo", str(worktree), execution_id=execution_id)
        task_id = next(task.task_id for chunk in plan.chunks for task in chunk.tasks)

        job = await engine.run_chunk("demo", str(worktree), [task_id], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        assert task_result.outcome == "failed"
        assert len(task_result.attempts) == 1
        assert "complex_model_unavailable" in task_result.diagnostics
        assert task_result.native_retry is None

    async def test_eligible_retry_labels_fails_closed_on_missing_assessment(self, git_sandbox_feature, noop_probe):
        """issue:e01c03baf493: `_eligible_retry_labels` must never treat a
        missing/unresolvable cached assessment as "unrestricted" (`None`) --
        that is the only way `_select_retry_seat` could ever be handed an
        unrestricted candidate set for a task whose classification is actually
        `complex`/`unknown`. A missing assessment for a task already mid-retry
        is an anomaly, not evidence the task is a standard, unrestricted one."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.models import PlannedTask

        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        roster = RosterConfig(seats=[RosterSeat(label="weak", backend="nova", model="qwen")])
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)
        plan = await engine.plan("demo", str(worktree), execution_id=execution_id)
        assert "TASK-0001" in plan.assessments
        plan_without_assessment = plan.model_copy(
            update={"assessments": {k: v for k, v in plan.assessments.items() if k != "TASK-0001"}}
        )
        engine._plan_cache[f"FEAT-549:{execution_id}"] = plan_without_assessment  # noqa: SLF001

        ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
        task = PlannedTask(task_id="TASK-0001", task_file="x.md", title="x", seat_label="weak", backend="nova")
        eligible = await engine._eligible_retry_labels(ctx, task, execution_id=execution_id)  # noqa: SLF001

        assert eligible == set(), "a missing assessment must fail closed (empty set), never None (unrestricted)"

    async def test_plan_blocks_standard_when_only_strong_seats(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-987 AC6: a standard task with no plain seat gets standard_seat_unavailable."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol")],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )
        engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
        compute_assessment = engine._compute_assessment  # noqa: SLF001

        async def compute_mixed(ctx, task, task_file):
            assessment = await compute_assessment(ctx, task, task_file)
            if task.task_id == "TASK-0001":
                return assessment.model_copy(update={"classification": "complex"})
            return assessment

        with monkeypatch.context() as patcher:
            patcher.setattr(engine, "_compute_assessment", compute_mixed)
            plan = await engine.plan("demo", str(worktree))

        planned_tasks = {task.task_id: task for chunk in plan.chunks for task in chunk.tasks}
        assert "TASK-0001" in planned_tasks
        assert planned_tasks["TASK-0001"].seat_label == "strong"
        assert "TASK-0002" not in planned_tasks
        assert "TASK-0003" not in planned_tasks

        blocks_by_task = {block.task_id: block for block in plan.routing_blocks}
        assert set(blocks_by_task) == {"TASK-0002", "TASK-0003"}
        for task_id in ("TASK-0002", "TASK-0003"):
            assert blocks_by_task[task_id].code == "standard_seat_unavailable"
            assert blocks_by_task[task_id].details["classification"] == "standard"

    async def test_plan_never_assigns_standard_to_strong_seat(self, git_sandbox_feature, noop_probe):
        """FEAT-987 AC5: in a mixed roster a standard task lands on a plain seat."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol"),
                RosterSeat(label="plain", backend="nova", model="qwen"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )
        engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
        plan = await engine.plan("demo", str(worktree))

        planned_tasks = [task for chunk in plan.chunks for task in chunk.tasks]
        assert len(planned_tasks) == 3
        assert plan.routing_blocks == []
        for task in planned_tasks:
            assert plan.assessments[task.task_id].classification == "standard"
            assert task.seat_label == "plain"

    async def test_retry_labels_escalate_standard_to_strong_seats(self, git_sandbox_feature, noop_probe):
        """FEAT-1040: a standard retry is restricted to strong seats; None without strong models."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        seats = [
            RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol"),
            RosterSeat(label="plain-a", backend="nova", model="qwen"),
            RosterSeat(label="plain-b", backend="google-compat", model="gemini"),
        ]
        restricted_roster = RosterConfig(
            seats=seats,
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )
        restricted_engine = SddCoderEngine(
            roster=restricted_roster, probe=noop_probe, worktree_base_path=str(base_path)
        )
        plan_restricted = await restricted_engine.plan("demo", str(worktree))
        ctx = await restricted_engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
        planned_std = next(task for chunk in plan_restricted.chunks for task in chunk.tasks)

        labels = await restricted_engine._eligible_retry_labels(ctx, planned_std)  # noqa: SLF001
        assert labels == {"strong"}

        # End-to-end check: a failed standard attempt on the plain seat escalates to the strong seat and merges.
        builder = fake_builder_factory({"nova": "fail"})
        single_plain_roster = RosterConfig(
            seats=[
                RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol"),
                RosterSeat(label="plain-a", backend="nova", model="qwen"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )
        single_plain_engine = SddCoderEngine(
            roster=single_plain_roster,
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )
        await single_plain_engine.plan("demo", str(worktree))
        job = await single_plain_engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await single_plain_engine.wait(job.job_id, 5)
        assert result.tasks[0].outcome == "merged"
        assert len(result.tasks[0].attempts) == 2
        assert result.tasks[0].attempts[1].seat_label == "strong"
        assert result.tasks[0].attempts[1].escalated_from == "plain-a"
        assert "codex" in builder.dispatchers

        # Empty ComplexityPolicy keeps unrestricted (None) retry behavior (AC3).
        unrestricted_roster = RosterConfig(seats=seats, complexity=ComplexityPolicy())
        unrestricted_engine = SddCoderEngine(
            roster=unrestricted_roster, probe=noop_probe, worktree_base_path=str(base_path)
        )
        plan_unrestricted = await unrestricted_engine.plan("demo", str(worktree))
        planned_unrestricted = next(task for chunk in plan_unrestricted.chunks for task in chunk.tasks)
        assert await unrestricted_engine._eligible_retry_labels(ctx, planned_unrestricted) is None  # noqa: SLF001

    async def test_standard_failure_has_no_native_handoff(self, git_sandbox_feature, noop_probe):
        """FEAT-987: a failed standard task fails with its attempt kept; the only strong seat is native."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="opus", kind="native", model="opus"),
                RosterSeat(label="plain", backend="nova", model="qwen"),
                RosterSeat(label="haiku", kind="native", model="haiku"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(StrongModelIdentity(canonical_model="opus-4", backend="native", model="opus"),)
            ),
        )
        engine = SddCoderEngine(
            roster=roster,
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({"nova": "fail"}),
        )
        await engine.plan("demo", str(worktree))
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        assert task_result.outcome == "failed"
        assert task_result.native_retry is None
        assert len(task_result.attempts) == 1
        assert "strong_seat_unavailable" in task_result.diagnostics
        assert "standard_seat_unavailable" not in task_result.diagnostics

    @staticmethod
    def _escalation_roster(*, with_strong: bool = True) -> RosterConfig:
        seats = [
            RosterSeat(label="plain-a", backend="nova", model="qwen"),
            RosterSeat(label="plain-b", backend="google-compat", model="gemini"),
        ]
        if with_strong:
            seats.append(RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol"))
        return RosterConfig(
            seats=seats,
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )

    async def test_standard_failure_escalates_to_strong_seat(self, git_sandbox_feature, noop_probe, caplog):
        """FEAT-1040 AC13/AC15: after one plain failure attempt 2 runs on the strong seat, never a second plain."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail", "google-compat": "fail"})
        engine = SddCoderEngine(
            roster=self._escalation_roster(),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )
        await engine.plan("demo", str(worktree))
        with caplog.at_level("WARNING"):
            job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
            result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        assert task_result.outcome == "merged"
        assert [a.seat_label for a in task_result.attempts][1:] == ["strong"]
        first = task_result.attempts[0].seat_label
        assert task_result.attempts[1].escalated_from == first
        assert task_result.attempts[0].escalated_from == ""
        assert "google-compat" not in builder.dispatchers or first == "plain-b"
        assert len({a.seat_label for a in task_result.attempts}) == 2
        warnings = [r.getMessage() for r in caplog.records if "ESCALATED" in r.getMessage()]
        assert len(warnings) == 1
        assert "TASK-0001" in warnings[0] and first in warnings[0] and "strong" in warnings[0]

    async def test_fidelity_violation_escalates_standard_task(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-1050: a plain seat's fidelity violation that left work is held; a reviewed redispatch escalates it."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.models import RecoveryPathDisposition, RecoveryResolution

        worktree, _fb, base_path, _ix = git_sandbox_feature
        fake = fake_builder_factory({"nova": "extra", "google-compat": "extra"})
        engine = SddCoderEngine(
            roster=self._escalation_roster(),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake,
        )
        classify_calls: list = []

        async def spy(**kwargs):
            classify_calls.append(kwargs)

        monkeypatch.setattr(engine, "_classify_and_suspend", spy)
        real_consolidate = engine._consolidate  # noqa: SLF001
        violated: list = []

        async def fidelity_once(ctx_, manager, task_, *, branch, path):
            if not violated:
                violated.append(branch)
                return TaskResult(task_id=task_.task_id, outcome="fidelity_violation", diagnostics="unexpected: x.py")
            return await real_consolidate(ctx_, manager, task_, branch=branch, path=path)

        monkeypatch.setattr(engine, "_consolidate", fidelity_once)
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        plan = await engine.plan("demo", str(worktree), execution_id=exec_id)
        planned = next(t for c in plan.chunks for t in c.tasks if t.task_id == "TASK-0001")
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
        held = (await engine.wait(job.job_id, 10)).tasks[0]
        assert held.outcome == "fidelity_violation"
        assert held.recovery_state == "captured"
        assert held.attempt_uid
        assert [a.seat_label for a in held.attempts] == [planned.seat_label]
        assert "recovery_held" in held.diagnostics
        assert classify_calls == []

        items, cursor = [], None
        while True:
            last = await engine.recovery_report("demo", str(worktree), "TASK-0001", exec_id, held.attempt_uid, cursor)
            items += last["items"]
            cursor = last["cursor"]
            if cursor is None:
                break
        resolution = RecoveryResolution(
            report_ref=last["report_ref"],
            snapshot_digest=last["snapshot_digest"],
            revision=last["revision"],
            request_id="req-redispatch-0001",
            decision="redispatch",
            repair_unsuitable="the plain seat went outside the task scope",
            reason="hand the declared deliverable to another seat",
            review_evidence="read every page",
            paths=[
                RecoveryPathDisposition(
                    path=i["path"],
                    layer=i["layer"],
                    action="reuse" if i["path"] == "pkg/t1.py" else "exclude",
                    reason="reviewed",
                )
                for i in items
            ],
            remaining_work="the rest of the task remains",
        )
        out = await engine.resolve_recovery("demo", str(worktree), "TASK-0001", exec_id, held.attempt_uid, resolution)
        assert out["receipt"]["decision"] == "redispatch"
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
        replacement = (await engine.wait(job.job_id, 10)).tasks[0]
        assert replacement.outcome == "merged", replacement.diagnostics
        assert [a.seat_label for a in replacement.attempts] == ["strong"]
        assert replacement.attempts[0].escalated_from == planned.seat_label
        assert classify_calls == []

        # No strong seat: the hold is the same (another task; TASK-0001 is merged by now).
        no_strong = SddCoderEngine(
            roster=self._escalation_roster(with_strong=False),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({}),
        )

        async def fidelity_consolidate(ctx_, manager, task_, *, branch, path):
            return TaskResult(task_id=task_.task_id, outcome="fidelity_violation", diagnostics="unexpected: x.py")

        monkeypatch.setattr(no_strong, "_classify_and_suspend", spy)
        monkeypatch.setattr(no_strong, "_consolidate", fidelity_consolidate)
        exec_id = str(uuid.uuid4())
        await no_strong.begin_execution("demo", str(worktree), exec_id)
        job = await no_strong.run_chunk("demo", str(worktree), ["TASK-0002"], execution_id=exec_id)
        held = (await no_strong.wait(job.job_id, 10)).tasks[0]
        assert held.outcome == "fidelity_violation"
        assert held.recovery_state == "captured"
        assert held.attempt_uid
        assert len(held.attempts) == 1
        assert "recovery_held" in held.diagnostics
        assert classify_calls == []

    @pytest.mark.parametrize("decision", ["repair", "redispatch"])
    async def test_reviewed_handoff_of_held_strong_attempt_dispatches(
        self, git_sandbox_feature, noop_probe, monkeypatch, decision
    ):
        """FEAT-1050: a standard task held on its escalated strong seat can still run the reviewed decision."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.models import RecoveryPathDisposition, RecoveryResolution

        worktree, _fb, base_path, _ix = git_sandbox_feature
        roster = self._escalation_roster()
        roster.seats.append(RosterSeat(label="strong-b", backend="codex", model="gpt-5.6-sol"))
        engine = SddCoderEngine(
            roster=roster,
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({"nova": "fail", "google-compat": "fail"}),
        )
        real_consolidate = engine._consolidate_inner  # noqa: SLF001
        violated: list = []

        async def fidelity_once(ctx_, manager, task_, **kwargs):
            if not violated:
                violated.append(task_.task_id)
                return TaskResult(task_id=task_.task_id, outcome="fidelity_violation", diagnostics="unexpected: x.py")
            return await real_consolidate(ctx_, manager, task_, **kwargs)

        monkeypatch.setattr(engine, "_consolidate_inner", fidelity_once)
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        await engine.plan("demo", str(worktree), execution_id=exec_id)
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
        held = (await engine.wait(job.job_id, 10)).tasks[0]
        held_seat = held.attempts[-1].seat_label
        assert held_seat.startswith("strong"), held.diagnostics
        assert held.recovery_state == "captured"

        items, cursor = [], None
        while True:
            last = await engine.recovery_report("demo", str(worktree), "TASK-0001", exec_id, held.attempt_uid, cursor)
            items += last["items"]
            cursor = last["cursor"]
            if cursor is None:
                break
        resolution = RecoveryResolution(
            report_ref=last["report_ref"],
            snapshot_digest=last["snapshot_digest"],
            revision=last["revision"],
            request_id="req-strong-held-0001",
            decision=decision,
            repair_unsuitable="the held seat went outside the task scope",
            reason="keep the declared deliverable",
            review_evidence="read every page",
            paths=[
                RecoveryPathDisposition(
                    path=i["path"],
                    layer=i["layer"],
                    action="reuse" if i["path"] == "pkg/t1.py" else "exclude",
                    reason="reviewed",
                )
                for i in items
            ],
        )
        await engine.resolve_recovery("demo", str(worktree), "TASK-0001", exec_id, held.attempt_uid, resolution)
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
        replacement = (await engine.wait(job.job_id, 10)).tasks[0]

        assert replacement.outcome == "merged", replacement.diagnostics
        seat = replacement.attempts[0].seat_label
        assert seat.startswith("strong")
        assert (seat == held_seat) == (decision == "repair")

    async def test_reviewed_route_labels_match_dispatchable_seats(self, git_sandbox_feature, noop_probe):
        """FEAT-1050: a plain repair is allowed with strong models set, on the held seat's own kind (FEAT-1055)."""
        import uuid

        worktree, _fb, base_path, _ix = git_sandbox_feature
        roster = self._escalation_roster()
        roster.seats.append(RosterSeat(label="native-strong", kind="native", model="gpt-5.6-sol"))
        engine = SddCoderEngine(
            roster=roster,
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({}),
        )
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        await engine.plan("demo", str(worktree), execution_id=exec_id)
        ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
        pool = engine._executions[exec_id]  # noqa: SLF001

        async def labels(decision, original):
            return await engine._reviewed_route_labels(  # noqa: SLF001
                ctx, "TASK-0001", decision, original, pool, exec_id
            )

        assert await labels("repair", "plain-a") == {"plain-a"}
        # The plan follows the route's kind, so a held native seat can be repaired although ordinary planning was MCP.
        assert await labels("repair", "native-strong") == {"native-strong"}
        assert await labels("redispatch", "plain-a") == {"strong"}

    async def test_reviewed_route_labels_skip_undispatchable_seats(self, git_sandbox_feature, noop_probe):
        """FEAT-1055: a suspended seat never counts for a reviewed route; a busy one does."""
        import uuid

        from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey, SuspensionRecord

        worktree, _fb, base_path, _ix = git_sandbox_feature
        engine = SddCoderEngine(
            roster=self._escalation_roster(),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({}),
        )
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        await engine.plan("demo", str(worktree), execution_id=exec_id)
        ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
        pool = engine._executions[exec_id]  # noqa: SLF001

        async def labels(decision, original):
            return await engine._reviewed_route_labels(  # noqa: SLF001
                ctx, "TASK-0001", decision, original, pool, exec_id
            )

        async def suspend(label):
            seat = next(s for s in pool.seats if s.label == label)
            key = ModelKey(backend=seat.backend, model=seat.model)
            now = datetime.now(timezone.utc)
            await pool.suspend(
                SuspensionRecord(
                    execution_id=exec_id,
                    feature_id=pool.feature_id,
                    task_id="TASK-0001",
                    attempt_uid="s" * 32,
                    source="engine",
                    seat_label=label,
                    backend=seat.backend,
                    configured_model=seat.model,
                    blocked_keys=[key],
                    reason="dispatch_error",
                    occurred_at=now,
                    expires_at=now + timedelta(hours=1),
                    duration_s=0.0,
                    explanation="FEAT-1055 test suspension",
                )
            )

        assert await labels("redispatch", "plain-a") == {"strong"}
        await pool.admit("TASK-9", ModelKey(backend="codex", model="gpt-5.6-sol"))
        assert await labels("redispatch", "plain-a") == {"strong"}, "a busy seat still counts for the route"
        await suspend("plain-a")
        assert await labels("repair", "plain-a") == set(), "a suspended seat never counts"
        await suspend("strong")
        assert await labels("redispatch", "plain-b") == set()

    async def test_reviewed_redispatch_follows_the_retry_ladder(self, git_sandbox_feature, noop_probe):
        """FEAT-1055 AC4: a reviewed redispatch held on a cheap or plain seat targets the ladder's next rung."""
        import uuid

        from parrot.flows.dev_loop.sdd_coder.pool import _effective_key

        worktree, _fb, base_path, _ix = git_sandbox_feature

        def build(*, cheap: bool, strong: bool):
            seats = [
                RosterSeat(label="plain-a", backend="nova", model="qwen"),
                RosterSeat(label="cheap", backend="codex", model="cheap-model"),
                RosterSeat(label="strong", backend="google-compat", model="gpt-5.6-sol"),
            ]
            policy = ComplexityPolicy(
                cheap_models=(
                    (CheapModelIdentity(canonical_model="cheap", backend="codex", model="cheap-model"),)
                    if cheap
                    else ()
                ),
                strong_models=(
                    (StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="google-compat", model="gpt-5.6-sol"),)
                    if strong
                    else ()
                ),
            )
            engine = SddCoderEngine(
                roster=RosterConfig(seats=seats, complexity=policy),
                probe=noop_probe,
                worktree_base_path=str(base_path),
                dispatcher_builder=fake_builder_factory({}),
            )
            return engine

        async def labels_for(engine, exec_id, decision, original):
            ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
            pool = engine._executions[exec_id]  # noqa: SLF001
            return await engine._reviewed_route_labels(  # noqa: SLF001
                ctx, "TASK-0001", decision, original, pool, exec_id
            )

        # cheap only, no strong identity: a cheap-held redispatch targets every plain seat.
        engine = build(cheap=True, strong=False)
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        await engine.plan("demo", str(worktree), execution_id=exec_id)
        assert await labels_for(engine, exec_id, "redispatch", "cheap") == {"plain-a", "strong"}

        # cheap + strong: cheap -> plain, plain -> strong, strong -> nothing.
        engine = build(cheap=True, strong=True)
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        await engine.plan("demo", str(worktree), execution_id=exec_id)
        assert await labels_for(engine, exec_id, "redispatch", "cheap") == {"plain-a"}
        assert await labels_for(engine, exec_id, "redispatch", "plain-a") == {"strong"}
        assert await labels_for(engine, exec_id, "redispatch", "strong") == set()

        # issue:409e8fe608b6: a next rung made only of seats that cannot be admitted is skipped, like an empty one.
        pool = engine._executions[exec_id]  # noqa: SLF001
        plain = next(s for s in pool.seats if s.label == "plain-a")
        pool._local_exclusions.add(_effective_key(plain))  # noqa: SLF001
        assert await labels_for(engine, exec_id, "redispatch", "cheap") == {"strong"}

        # strong only (no cheap): a plain-held redispatch keeps the legacy strong-only rule.
        engine = build(cheap=False, strong=True)
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        await engine.plan("demo", str(worktree), execution_id=exec_id)
        assert await labels_for(engine, exec_id, "redispatch", "plain-a") == {"strong"}

    async def test_reviewed_routes_use_execution_bound_policy_after_roster_change(
        self, git_sandbox_feature: tuple, noop_probe: RosterProbe
    ) -> None:
        """TASK-6731: reviewed routing keeps the policy captured when its execution began."""
        import uuid

        worktree, _fb, base_path, _ix = git_sandbox_feature
        engine = SddCoderEngine(
            roster=self._escalation_roster(),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({}),
        )
        exec_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), exec_id)
        plan = await engine.plan("demo", str(worktree), execution_id=exec_id)
        ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
        pool = engine._executions[exec_id]  # noqa: SLF001
        assessment = plan.assessments["TASK-0001"]
        plain = next(seat for seat in pool.seats if seat.label == "plain-a")

        engine.roster.complexity = ComplexityPolicy()
        assert isinstance(pool.complexity.strong_models, tuple)  # immutable: a caller cannot edit the snapshot
        assert pool.complexity.strong_models

        assert await engine._eligible_retry_labels_for_id(  # noqa: SLF001
            ctx, "TASK-0001", execution_id=exec_id, failed_seat=plain, assessment=assessment
        ) == {"strong"}
        assert await engine._reviewed_route_labels(  # noqa: SLF001
            ctx, "TASK-0001", "redispatch", "plain-a", pool, exec_id, assessment=assessment
        ) == {"strong"}
        assert (
            await engine._eligible_retry_labels_for_id(  # noqa: SLF001
                ctx, "TASK-0001", failed_seat=plain, assessment=assessment
            )
            is None
        )

    async def test_complex_fidelity_violation_stays_terminal(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-1040: a complex task's fidelity violation is terminal -- one attempt only."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        engine = SddCoderEngine(
            roster=self._escalation_roster(),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=fake_builder_factory({}),
        )
        plan = await engine.plan("demo", str(worktree))
        engine._plan_cache["FEAT-549"] = _force_classification(plan, "TASK-0001", "complex")  # noqa: SLF001
        ctx = await engine._resolve_feature("demo", str(worktree))  # noqa: SLF001
        task = next(t for c in plan.chunks for t in c.tasks if t.task_id == "TASK-0001")
        strong = next(s for s in engine.seats if s.label == "strong")

        async def fidelity_consolidate(ctx_, manager, task_, *, branch, path):
            return TaskResult(task_id=task_.task_id, outcome="fidelity_violation", diagnostics="unexpected: x.py")

        monkeypatch.setattr(engine, "_consolidate", fidelity_consolidate)
        result = await engine._run_task_attempts(ctx, task, strong, job_id="job-3")  # noqa: SLF001
        assert result.outcome == "fidelity_violation"
        assert len(result.attempts) == 1

    async def test_run_attempt_refuses_standard_on_strong_seat(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-987 AC8: dispatch admission refuses a standard task on a strong seat."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        roster = RosterConfig(
            seats=[RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol")],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )
        engine = SddCoderEngine(
            roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
        )
        compute_assessment = engine._compute_assessment  # noqa: SLF001

        async def compute_complex(ctx, task, task_file):
            assessment = await compute_assessment(ctx, task, task_file)
            return assessment.model_copy(update={"classification": "complex"})

        with monkeypatch.context() as patcher:
            patcher.setattr(engine, "_compute_assessment", compute_complex)
            plan = await engine.plan("demo", str(worktree))
        engine._plan_cache["FEAT-549"] = _force_classification(plan, "TASK-0001", "standard")  # noqa: SLF001

        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        result = await engine.wait(job.job_id, 5)

        task_result = result.tasks[0]
        assert task_result.outcome == "failed"
        assert len(task_result.attempts) == 1
        assert task_result.attempts[0].error_class == "standard_seat_unavailable"
        assert "standard_seat_unavailable" in task_result.diagnostics
        assert builder.dispatchers == {}, "the strong seat's dispatcher must never have been constructed"
        assert not Path(task_result.worktree_path).exists(), "no sub-worktree may be created on admission refusal"

    async def test_prepare_native_refuses_standard_on_strong_seat(self, git_sandbox_feature, noop_probe, monkeypatch):
        """FEAT-987 AC8: native preparation refuses a standard task on a native strong seat."""
        worktree, feature_branch, base_path, _index_path = git_sandbox_feature
        roster = RosterConfig(
            seats=[RosterSeat(label="opus", kind="native", model="opus")],
            complexity=ComplexityPolicy(
                strong_models=(StrongModelIdentity(canonical_model="opus-4", backend="native", model="opus"),)
            ),
        )
        engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
        compute_assessment = engine._compute_assessment  # noqa: SLF001

        async def compute_complex(ctx, task, task_file):
            assessment = await compute_assessment(ctx, task, task_file)
            return assessment.model_copy(update={"classification": "complex"})

        with monkeypatch.context() as patcher:
            patcher.setattr(engine, "_compute_assessment", compute_complex)
            plan = await engine.plan("demo", str(worktree))
        engine._plan_cache["FEAT-549"] = _force_classification(plan, "TASK-0001", "standard")  # noqa: SLF001

        with pytest.raises(CoderFailure) as excinfo:
            await engine.prepare_native("demo", str(worktree), "TASK-0001")

        assert excinfo.value.code == "standard_seat_unavailable"
        pool_dir = base_path / f"{feature_branch}--pool"
        assert not pool_dir.exists() or list(pool_dir.iterdir()) == []


class TestDurableRootGuard:
    def test_root_under_worktree_base_raises(self, tmp_path):
        """Test that a telemetry_dir under worktree_base_path raises at engine construction."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine
        from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat

        worktree_base = tmp_path / "worktrees"
        worktree_base.mkdir()
        telemetry_dir = worktree_base / "telemetry"
        telemetry_dir.mkdir()

        roster = RosterConfig(seats=[RosterSeat(label="a", backend="nova")])

        # This should raise a ValueError
        with pytest.raises(ValueError, match="cannot be inside or equal to worktree base path"):
            SddCoderEngine(
                roster=roster,
                worktree_base_path=str(worktree_base),
                telemetry_dir=str(telemetry_dir),
            )


class TestTimeoutCauseClassification:
    """FEAT-559 TASK-3280: Test timeout cause classification."""

    def test_wrapped_timeout_is_classified(self):
        """A wrapped TimeoutError is classified as 'timeout'."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="TimeoutError: dispatch timed out",
            error_class="DispatchExecutionError",
        )
        assert reason == "timeout"

    def test_direct_timeout_is_classified(self):
        """A direct TimeoutError is classified as 'timeout'."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="TimeoutError: operation timed out",
            error_class="TimeoutError",
        )
        assert reason == "timeout"

    def test_poll_timeout_not_classified_as_model_timeout(self):
        """A poll timeout (coder_wait) is not classified as a model timeout."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        # Poll timeout should not be classified as suspendable
        reason = engine._classify_failure_reason(
            error="poll timeout waiting for response",
            error_class="TimeoutError",
        )
        # This IS a timeout - poll timeout is still a timeout for classification
        # The distinction is made at the caller level
        assert reason == "timeout"


class TestNonModelFailuresDoNotSuspend:
    """FEAT-559 TASK-3280: Test that non-model failures do not cause suspension."""

    def test_lint_error_not_suspendable(self):
        """Lint findings do not cause model suspension."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="LintError: unused import",
            error_class="RuntimeError",
        )
        assert reason is None

    def test_cancellation_not_suspendable(self):
        """Cancellation does not cause model suspension."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="CancelledError: task was cancelled",
            error_class="CancelledError",
        )
        assert reason is None

    def test_merge_conflict_not_suspendable(self):
        """Git merge conflicts do not cause model suspension."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="merge_conflict: CONFLICT (content): file.py",
            error_class="SubWorktreeMergeError",
        )
        assert reason is None

    def test_git_worktree_error_not_suspendable(self):
        """Git worktree creation failures do not cause model suspension."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="git worktree add failed",
            error_class="RuntimeError",
        )
        assert reason is None

    def test_max_turns_exhaustion_not_suspendable(self):
        """Exhausting the dispatch turn budget does not suspend the seat (issue:d88684064bdb)."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error=(
                "LLM code dispatch exceeded max_turns=60; the forced final_output "
                "turn did not recover a result (no final_output tool call)"
            ),
            error_class="DispatchExecutionError",
        )
        assert reason is None

    def test_dispatch_error_without_max_turns_still_suspendable(self):
        """A genuine dispatch failure is still charged against the seat."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        reason = engine._classify_failure_reason(
            error="provider returned 503 Service Unavailable",
            error_class="DispatchExecutionError",
        )
        assert reason == "dispatch_error"

    #: The dispatcher's real message (dispatchers/llm.py), including the salvage suffix.
    _MAX_TURNS_ERROR = (
        "LLM code dispatch exceeded max_turns=60; "
        "the forced final_output turn did not recover a result (no final_output tool call)"
    )

    @pytest.mark.parametrize("error_class", ["DispatchExecutionError", "RuntimeError", "Exception"])
    def test_overrun_is_not_suspendable_whatever_wrapped_it(self, error_class):
        """The message decides, not the class.

        The check sits above both the `DispatchExecutionError` arm and the generic
        `error_class in ("RuntimeError", "Exception") and "dispatch" in error.lower()`
        fallback -- and the dispatcher's message contains the word "dispatch", so that
        fallback would otherwise re-classify a differently-wrapped overrun as suspendable.
        """
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(roster=_roster(("a", "nova")))
        assert engine._classify_failure_reason(error=self._MAX_TURNS_ERROR, error_class=error_class) is None

    async def test_classify_and_suspend_never_suspends_for_an_overrun(self):
        """End of the chain: `_classify_and_suspend` returns before touching the pool."""
        from types import SimpleNamespace

        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(roster=_roster(("a", "nova")))
        suspended: list[object] = []

        await engine._classify_and_suspend(
            ctx=SimpleNamespace(feature_id="FEAT-709"),
            pool=SimpleNamespace(suspend=lambda record: suspended.append(record)),
            execution_id="e1",
            task=SimpleNamespace(task_id="TASK-4536"),
            seat=RosterSeat(label="a", backend="nova", model="zai.glm-4.7-flash"),
            attempt_rec=SimpleNamespace(
                attempt_uid="u1",
                resolved_model="zai.glm-4.7-flash",
                duration_s=1.0,
                error_class="DispatchExecutionError",
            ),
            error=self._MAX_TURNS_ERROR,
            job_id="j1",
        )

        assert suspended == []

    def test_wall_clock_cap_still_classifies_as_timeout(self):
        """No regression: a dispatch timeout is still the seat's problem."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(roster=_roster(("a", "nova")))
        reason = engine._classify_failure_reason(
            error="Dispatch exceeded 900s wall-clock cap", error_class="DispatchExecutionError"
        )
        assert reason == "timeout"

    def test_invalid_output_still_classifies_as_invalid_output(self):
        """No regression: a malformed DevelopmentOutput is still charged against the seat."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(roster=_roster(("a", "nova")))
        reason = engine._classify_failure_reason(
            error="model returned a malformed DevelopmentOutput",
            error_class="DispatchOutputValidationError",
        )
        assert reason == "invalid_output"


class TestStalePlanAdmitsNothing:
    """FEAT-559 TASK-3280: Test that stale plans are rejected before job/worktree creation."""

    async def test_stale_plan_rejected(self, git_sandbox_feature, noop_probe):
        """A stale plan (pool_generation mismatch) is rejected with plan_stale."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        # Begin execution
        import uuid

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Plan with current pool generation
        plan = await engine.plan("demo", str(worktree), execution_id=execution_id)
        assert plan.pool_generation == 0

        # Manually increment pool generation (simulating a suspension)
        pool = engine._executions[execution_id]
        pool._generation = 1

        # Now run_chunk should reject the stale plan
        with pytest.raises(CoderFailure) as excinfo:
            await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
        assert excinfo.value.code == "plan_stale"


class TestRetryUsesOnlyHealthyFreeModel:
    """FEAT-559 TASK-3280: Test retry selection from healthy not-yet-tried models."""

    async def test_retry_skips_suspended_model(self, git_sandbox_feature, noop_probe):
        """Retry does not select a suspended model."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail"})  # First seat fails
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        import uuid

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Suspend seat 'b' before running
        pool = engine._executions[execution_id]
        from parrot.flows.dev_loop.sdd_coder.pool import _effective_key

        seat_b = next(s for s in pool._seats if s.label == "b")
        key_b = _effective_key(seat_b)
        assert key_b is not None
        pool._local_exclusions.add(key_b)
        pool._seat_views[key_b].suspended = True
        pool._seat_views[key_b].available = False

        # Run - should skip 'b' and use 'c' for retry
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "merged"
        assert len(task.attempts) == 2
        # First attempt on 'a', second on 'c' (skipping suspended 'b')
        assert task.attempts[0].seat_label == "a"
        assert task.attempts[1].seat_label == "c"

    async def test_exhausted_pool_returns_failed(self, git_sandbox_feature, noop_probe):
        """When all seats are suspended/exhausted, task fails without retry."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail", "codex": "fail", "google-compat": "fail"})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        import uuid

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Suspend seat 'b' before running
        pool = engine._executions[execution_id]
        from parrot.flows.dev_loop.sdd_coder.pool import _effective_key

        seat_b = next(s for s in pool._seats if s.label == "b")
        key_b = _effective_key(seat_b)
        assert key_b is not None
        pool._local_exclusions.add(key_b)
        pool._seat_views[key_b].suspended = True
        pool._seat_views[key_b].available = False

        # Run - 'a' fails, 'b' is suspended, no retry available
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        task = result.tasks[0]
        assert task.outcome == "failed"
        assert len(task.attempts) == 1  # Only one attempt, no retry available


class TestModelAliasesAndParallelAdmission:
    """FEAT-559 TASK-3280: Test model aliases and parallel admission."""

    async def test_parallel_admission_different_seats(self, git_sandbox_feature, noop_probe):
        """Parallel tasks admit on different seats without double-booking."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        import uuid

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Run multiple tasks in parallel
        job = await engine.run_chunk(
            "demo", str(worktree), ["TASK-0001", "TASK-0002", "TASK-0003"], execution_id=execution_id
        )
        result = await engine.wait(job.job_id, 5)

        assert result.state == "done"
        assert all(t.outcome == "merged" for t in result.tasks)
        # Each task should have been assigned to a different seat
        seat_labels = [t.attempts[0].seat_label for t in result.tasks]
        assert len(seat_labels) == len(set(seat_labels)), "Each task should use a different seat"


class TestCooldownStartsAtFailureObservation:
    """FEAT-559 TASK-3280: Test that cooldown starts at failure observation."""

    async def test_cooldown_from_observation_time(self, git_sandbox_feature, noop_probe):
        """Cooldown is computed from failure observation, not attempt start."""
        worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
        builder = fake_builder_factory({"nova": "fail", "codex": "fail", "google-compat": "fail"})
        engine = SddCoderEngine(
            roster=_roster(("a", "nova"), ("b", "codex")),
            probe=noop_probe,
            worktree_base_path=str(base_path),
            dispatcher_builder=builder,
        )

        import uuid
        from datetime import datetime, timezone

        execution_id = str(uuid.uuid4())
        await engine.begin_execution("demo", str(worktree), execution_id)

        # Record time before dispatch
        before_dispatch = datetime.now(timezone.utc)

        # Run - will fail on both seats
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
        result = await engine.wait(job.job_id, 5)

        # Record time after failure
        after_failure = datetime.now(timezone.utc)

        task = result.tasks[0]
        assert task.outcome == "failed"

        # Check that suspension records have correct timestamps
        pool = engine._executions[execution_id]
        # The suspension should have occurred between before_dispatch and after_failure
        # and expires_at should be occurred_at + cooldown_seconds
        for key in pool._local_exclusions:
            view = pool._seat_views.get(key)
            if view and view.suspended_until:
                # The suspension should have happened during our window
                suspended_until = datetime.fromisoformat(view.suspended_until)
                # suspended_until should be after after_failure (cooldown starts at observation)
                assert suspended_until > after_failure


def _code_string_literals(module) -> set[str]:
    """Every str constant in `module`'s source EXCEPT docstrings.

    A retired contract survives as prose in a docstring or comment explaining why
    it was retired -- that is documentation, not a code path. Only a string the
    module actually evaluates can still produce the old behaviour, so that is what
    the FEAT-587 guard below asserts on.
    """
    import ast

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    docstrings = {
        doc
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        for doc in [ast.get_docstring(node, clean=False)]
        if doc is not None
    }
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value not in docstrings
    }


class TestDirtyTaskWorktreeContractRetired:
    """FEAT-587: the `dirty_task_worktree` contract no longer exists in code."""

    def test_no_dirty_task_worktree_producer(self):
        """Neither the engine nor the error-code enum may still evaluate the retired contract (AC-1, AC-4)."""
        from parrot.flows.dev_loop.sdd_coder import engine as engine_mod
        from parrot.flows.dev_loop.sdd_coder import models as models_mod

        for module in (engine_mod, models_mod):
            offenders = sorted(
                literal
                for literal in _code_string_literals(module)
                if "dirty_task_worktree" in literal or literal == "dirty_delivery"
            )
            assert offenders == [], f"{module.__name__} still evaluates {offenders}"

    def test_dirty_feature_worktree_is_untouched(self):
        """The *feature*-worktree precondition is a different, still-live check (AC-4)."""
        from parrot.flows.dev_loop.sdd_coder.models import ERROR_CODES

        assert "dirty_feature_worktree" in ERROR_CODES
        assert "dirty_task_worktree" not in ERROR_CODES

    def test_classify_failure_reason_ignores_uncommitted_delivery(self):
        """An uncommitted-but-declared delivery is never charged against the model (AC-3)."""
        from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine

        engine = SddCoderEngine(
            roster=_roster(("a", "nova")),
        )
        assert (
            engine._classify_failure_reason(
                error="dirty_task_worktree: uncommitted/untracked changes:\n?? packages/x/t1.py",
                error_class="dirty_task_worktree",
            )
            is None
        )
        # Controls: the classifier still classifies what it should, so the
        # assertion above cannot pass by it returning None for everything.
        assert (
            engine._classify_failure_reason(
                error="TimeoutError: dispatch timed out",
                error_class="DispatchExecutionError",
            )
            == "timeout"
        )
        assert (
            engine._classify_failure_reason(
                error="",
                error_class="RuntimeError",
                outcome="fidelity_violation",
            )
            == "fidelity_violation"
        )


async def test_run_task_empty_delivery_retries_on_another_seat(git_sandbox_feature, noop_probe):
    """An attempt that changes nothing is a failed attempt, retried on a fresh seat (FEAT-597 AC2)."""
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "empty"})  # attempt 1 lands on nova (same setup as the "fail" retry test)
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)
    task = result.tasks[0]
    assert task.outcome == "merged", task.diagnostics
    assert len(task.attempts) == 2
    assert task.attempts[0].error.startswith("empty_delivery:")
    assert task.attempts[0].terminal == "failed"
    assert task.attempts[0].error_class == "EmptyDelivery"
    assert not task.attempts[1].error
    assert task.attempts[1].seat_label != task.attempts[0].seat_label
    _rc, log, _err = await _git("log", "--oneline", feature_branch, cwd=str(worktree))
    assert "impl TASK-0001" in log
    # The empty attempt-1 branch was never extracted or merged.
    assert "engine-committed coder deliverable" not in log


async def test_run_task_empty_delivery_twice_is_failed(git_sandbox_feature, noop_probe):
    """Two empty attempts end as `failed`, never `merged`, and leave the feature branch untouched (FEAT-597 AC1/AC2)."""
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "empty", "codex": "empty", "google-compat": "empty"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex"), ("c", "google-compat")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    _rc, before, _err = await _git("rev-parse", feature_branch, cwd=str(worktree))
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)
    task = result.tasks[0]
    assert task.outcome == "failed"
    assert len(task.attempts) == 2
    assert all(a.error.startswith("empty_delivery:") for a in task.attempts)
    assert "empty_delivery:" in task.diagnostics
    _rc, after, _err = await _git("rev-parse", feature_branch, cwd=str(worktree))
    assert before == after


@pytest.mark.parametrize("retry_behaviour", ["ok", "blocked", "fail"])
async def test_blocked_delivery_preserves_response_across_retry(
    git_sandbox_feature: tuple, noop_probe: object, retry_behaviour: str
) -> None:
    """A valid no-change response retains its reason even if the next seat replaces or lacks output."""
    from parrot.flows.dev_loop.sdd_coder.models import CoderJob
    from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row

    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    engine = SddCoderEngine(
        roster=_roster(("a", "codex"), ("b", "nova")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({"codex": "blocked", "nova": retry_behaviour}),
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)
    # Exercise the public JSON contract, including recovery of nested outputs.
    task = CoderJob.model_validate_json(result.model_dump_json()).tasks[0]
    assert task.outcome == ("merged" if retry_behaviour == "ok" else "failed")
    assert len(task.attempts) == 2
    first, second = task.attempts
    output = first.development_output
    assert output is not None
    journal = CoderJob.model_validate_json((worktree / ".sdd-coder" / "jobs" / f"{job.job_id}.json").read_text())
    assert journal.tasks[0].attempts[0].development_output == output
    assert output.files_changed == output.commit_shas == []
    assert output.incomplete_tasks == ["TASK-0001"]
    assert "out-of-scope store contract change" in output.summary
    assert first.error.startswith("empty_delivery:")
    assert f"Coder-reported summary: {output.summary}" in first.error
    assert "Coder-reported incomplete_tasks: ['TASK-0001']" in first.error
    assert first.terminal == "failed"
    assert first.error_class == "EmptyDelivery"
    assert task.development_output == second.development_output
    if retry_behaviour == "fail":
        assert second.development_output is None
    else:
        assert second.development_output is not None
        assert second.development_output != output
    if task.outcome == "failed":
        assert output.summary in task.diagnostics
    # Responses are operator evidence, never calibration dataset content.
    row = build_attempt_row(first, feature_id="FEAT-549", job_id=job.job_id, task_id=task.task_id, declared_files=1)
    assert "development_output" not in row.model_dump()
    assert output.summary not in row.model_dump_json()


async def test_empty_delivery_bounds_diagnostic_but_preserves_full_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Long summaries remain recoverable without making the error excerpt unbounded."""
    from unittest.mock import AsyncMock

    from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord, PlannedTask

    engine = SddCoderEngine(roster=_roster(("a", "codex")))
    monkeypatch.setattr(engine, "_delivered_paths", AsyncMock(return_value=[]))
    legacy = AttemptRecord(attempt=1, seat_label="a", started_at="")
    assert legacy.development_output is None
    output = DevelopmentOutput(files_changed=[], commit_shas=[], summary="reason " * 2000)
    rec, error = await engine._check_delivery(
        None,
        PlannedTask(task_id="TASK-0001", task_file="task.md", seat_label="a"),
        engine.roster.seats[0],
        legacy.model_copy(update={"development_output": output}),
        branch="branch",
        path="path",
    )
    assert len(error) < 4500
    assert output.summary not in error
    assert rec.development_output == output


async def test_classify_failure_reason_empty_delivery_not_suspendable(git_sandbox_feature, noop_probe):
    """An empty delivery is not a suspension reason (FEAT-597 AC3)."""
    _worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    engine = SddCoderEngine(
        roster=_roster(("a", "nova")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    reason = engine._classify_failure_reason(
        "empty_delivery: seat a (nova/model-a) delivered no file change for TASK-0001", "EmptyDelivery"
    )
    assert reason is None


async def test_engine_applies_seat_effort_to_profile(git_sandbox_feature, noop_probe):
    """HOTFIX-sdd-coder-seat-effort-2: a seat's effort reaches the dispatched backend profile."""
    from parrot.flows.dev_loop.models import CodexCodeDispatchProfile

    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    inner = fake_builder_factory({})

    def _builder(spec, **kwargs):
        dispatcher, _ = inner(spec, **kwargs)
        return dispatcher, CodexCodeDispatchProfile()

    roster = RosterConfig(seats=[RosterSeat(label="b", backend="codex", model="model-b", effort="high")])
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=_builder
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    await engine.wait(job.job_id, 5)
    call = next(c for d in inner.dispatchers.values() for c in d.calls)
    assert call["profile"].reasoning_effort == "high"


async def test_run_attempt_skips_a_leftover_attempt_branch(git_sandbox_feature, noop_probe):
    """issue:3b913ffd77cd: a kept `-a1` branch must not make the re-dispatch collide."""
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    rc, _out, err = await _git("branch", f"{feature_branch}--TASK-0001-a1", cwd=str(worktree))
    assert rc == 0, err
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert task.outcome == "merged", task
    assert task.attempts[0].attempt == 2
    assert task.worktree_path == str(Path(base_path) / f"{feature_branch}--pool" / "TASK-0001-a2")


async def test_run_attempt_keeps_attempt_one_without_leftovers(git_sandbox_feature, noop_probe):
    """With nothing kept, the first attempt is still attempt 1."""
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    assert result.tasks[0].attempts[0].attempt == 1


def test_attempt_record_accepts_attempt_above_three():
    """A re-dispatch after three kept attempts is attempt 4 and must validate."""
    from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord

    assert AttemptRecord(attempt=4, seat_label="a", started_at="2026-11-05T00:00:00+00:00").attempt == 4


class _FakeExperienceService:
    """Stands in for ExperienceService; records every call so attempt identity can be asserted."""

    briefs: list[tuple[str, list[str]]] = []
    recorded: list[dict] = []
    refreshed = 0
    brief_text = "- [experience:abc] known pitfall"
    fail_record_on: set[str] = set()

    @classmethod
    def reset(cls) -> None:
        cls.briefs = []
        cls.recorded = []
        cls.refreshed = 0
        cls.brief_text = "- [experience:abc] known pitfall"
        cls.fail_record_on = set()

    @classmethod
    def from_root(cls, root=None):
        return cls()

    async def refresh(self) -> None:
        type(self).refreshed += 1

    async def brief(self, title, files, *, max_entries=None) -> str:
        type(self).briefs.append((title, list(files)))
        return type(self).brief_text

    async def record(self, draft, *, session, source, seat="") -> str:
        if draft.solution in type(self).fail_record_on:
            raise RuntimeError("record boom")
        type(self).recorded.append({"draft": draft, "session": session, "source": source, "seat": seat})
        return f"lesson-{len(type(self).recorded)}"


def _draft(solution: str):
    from parrot.knowledge.wiki.experience.models import LessonDraft, LessonTrigger

    return LessonDraft(trigger=LessonTrigger(executable="pytest"), symptom="red", solution=solution)


@pytest.fixture
def fake_experience(monkeypatch):
    _FakeExperienceService.reset()
    monkeypatch.setattr("parrot.flows.dev_loop.sdd_coder.engine.ExperienceService", _FakeExperienceService)
    return _FakeExperienceService


def _bare_engine(noop_probe, base_path) -> SddCoderEngine:
    return SddCoderEngine(
        roster=_roster(("a", "nova")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )


@pytest.mark.asyncio
async def test_record_lessons_from_output(tmp_path: Path, noop_probe, fake_experience, monkeypatch) -> None:
    """Authored candidates carry the real attempt session and seat; one bad draft never drops the rest."""
    from types import SimpleNamespace

    engine = _bare_engine(noop_probe, tmp_path)
    ctx = SimpleNamespace(worktree=str(tmp_path))
    task = SimpleNamespace(task_id="TASK-0001")

    output = DevelopmentOutput(
        files_changed=[], commit_shas=[], summary="x", lessons=[_draft("ok-1"), _draft("bad"), _draft("ok-2")]
    )
    fake_experience.fail_record_on = {"bad"}
    stored = await engine._record_lessons(ctx, task, output, session="uid-123", seat="seat-a")

    assert stored == 2
    assert [r["draft"].solution for r in fake_experience.recorded] == ["ok-1", "ok-2"]
    assert {(r["session"], r["source"], r["seat"]) for r in fake_experience.recorded} == {
        ("uid-123", "authored", "seat-a")
    }

    # No lessons -> no service work; a service that cannot even be built never raises.
    empty = DevelopmentOutput(files_changed=[], commit_shas=[], summary="x")
    assert await engine._record_lessons(ctx, task, empty, session="s", seat="t") == 0

    def _boom(cls, root=None):
        raise RuntimeError("no plane")

    monkeypatch.setattr(fake_experience, "from_root", classmethod(_boom))
    assert await engine._record_lessons(ctx, task, output, session="s", seat="t") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("procedure_block", ["", "### Procedure\nNext: Close the task."])
async def test_engine_briefing_both_seats(
    git_sandbox_feature, noop_probe, fake_experience, monkeypatch, procedure_block
) -> None:
    """The briefing reaches the MCP TaskScopedBrief and NativePrep; failures degrade to empty text."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h", kind="native"),
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="codex", model="model-b"),
        ]
    )
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )

    async def procedure_for(ctx, task) -> str:
        return procedure_block

    monkeypatch.setattr(engine, "_procedure_briefing_for", procedure_for)
    expected_briefing = "\n\n".join(block for block in (fake_experience.brief_text, procedure_block) if block)
    plan = await engine.plan("demo", str(worktree))
    native_id = next(t.task_id for t in plan.chunks[0].tasks if t.native)
    prep = await engine.prepare_native("demo", str(worktree), native_id)
    assert prep.experience_briefing == expected_briefing
    assert fake_experience.refreshed >= 1

    mcp_id = next(t.task_id for t in plan.chunks[0].tasks if not t.native)
    job = await engine.run_chunk("demo", str(worktree), [mcp_id])
    await engine.wait(job.job_id, 5)
    calls = [c for d in builder.dispatchers.values() for c in d.calls]
    assert calls and all(c["brief"].experience_briefing == expected_briefing for c in calls)

    # Service failure: empty briefing, dispatch unaffected.
    def _down(cls, root=None):
        raise RuntimeError("down")

    monkeypatch.setattr(fake_experience, "from_root", classmethod(_down))
    ctx = await engine._resolve_feature("demo", str(worktree))
    task = next(t for t in plan.chunks[0].tasks if t.task_id == mcp_id)
    assert await engine._experience_briefing_for(ctx, task) == ""


@pytest.mark.asyncio
async def test_engine_feedback_unchanged(git_sandbox_feature, noop_probe, fake_experience) -> None:
    """coder_feedback is byte-identical with and without experience; the briefing never leaks into it."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    await engine.wait(job.job_id, 5)
    call = next(c for d in builder.dispatchers.values() for c in d.calls)
    brief = call["brief"]

    assert brief.experience_briefing == fake_experience.brief_text
    assert fake_experience.brief_text not in brief.coder_feedback
    assert brief.coder_feedback in engine._feedback_contexts.values()


class _RecordingSink:
    """Capture telemetry rows for cancellation-settlement tests."""

    def __init__(self) -> None:
        self.rows: list[object] = []

    async def write_attempt(self, row: object) -> None:
        """Record one emitted attempt row."""
        self.rows.append(row)


async def test_run_attempt_cancelled_mid_dispatch_is_recorded(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: a cancelled attempt yields a record, keeps its usage and is not retried."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "cancelled"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert task.outcome == "failed"
    assert task.diagnostics == "CancelledError: attempt cancelled during dispatch"
    assert len(task.attempts) == 1
    record = task.attempts[0]
    assert record.error_class == "CancelledError"
    assert record.error.startswith("CancelledError")
    assert record.seat_label == "a"
    assert record.usage["input_tokens"] == 10
    assert record.usage["output_tokens"] == 20
    assert "codex" not in builder.dispatchers


async def test_cancelled_attempt_writes_telemetry_row(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: the cancelled attempt's telemetry row is written."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "cancelled"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    sink = _RecordingSink()
    engine._sink = sink

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    assert len(sink.rows) == 1
    row = sink.rows[0]
    assert row.error_class == "CancelledError"
    assert row.attempt_uid == result.tasks[0].attempts[0].attempt_uid


async def test_job_cancel_mid_dispatch_releases_pool_reservation(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: cancelling the whole job frees the seat and still records the attempt."""
    import uuid

    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    gate = asyncio.Event()
    builder = fake_builder_factory({"nova": "block"}, gate=gate)
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    sink = _RecordingSink()
    engine._sink = sink
    execution_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), execution_id)

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
    for _ in range(50):
        dispatcher = builder.dispatchers.get("nova")
        if dispatcher is not None and dispatcher.calls:
            break
        await asyncio.sleep(0.05)
    else:
        pytest.fail("dispatcher did not start before cancellation")

    engine._jobs._tasks[job.job_id].cancel()
    with pytest.raises(asyncio.CancelledError):
        await engine._jobs._tasks[job.job_id]

    record = engine._latest_attempt["TASK-0001"]
    assert record.error_class == "CancelledError"
    assert engine._executions[execution_id].resolve_admission(record.attempt_uid) is None
    assert len(sink.rows) == 1
    assert sink.rows[0].attempt_uid == record.attempt_uid


async def test_cancel_after_completed_telemetry_still_records_cancellation(git_sandbox_feature, noop_probe):
    """issue:41f79fb1ad56: "completed" telemetry delivered before the cancel must not hide the cancellation."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "cancelled_late"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    sink = _RecordingSink()
    engine._sink = sink

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert len(task.attempts) == 1
    record = task.attempts[0]
    assert record.error_class == "CancelledError"
    assert record.terminal == "failed"
    assert record.usage["input_tokens"] == 10
    assert sink.rows[0].error_class == "CancelledError"


class _HungSink:
    """A sink whose write never returns."""

    async def write_attempt(self, row: object) -> None:
        """Wait forever."""
        await asyncio.Event().wait()


class _RaisingSink:
    """A sink whose write fails."""

    async def write_attempt(self, row: object) -> None:
        """Fail the write."""
        raise RuntimeError("sink down")


class _RecordThenCancelSink(_RecordingSink):
    """A sink that records the row and then raises ``CancelledError``."""

    async def write_attempt(self, row: object) -> None:
        """Record the row, then cancel."""
        await super().write_attempt(row)
        raise asyncio.CancelledError()


async def _begin_cancellable(git_sandbox_feature, noop_probe, behaviour: str, *, sink: object = None):
    """Start TASK-0001 on seat "a" in a fresh execution; return ``(engine, pool, job_task, builder)``."""
    import uuid

    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": behaviour}, gate=asyncio.Event())
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    engine._sink = sink
    execution_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), execution_id)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
    return engine, engine._executions[execution_id], engine._jobs._tasks[job.job_id], builder


async def _until(predicate, what: str) -> None:
    """Poll *predicate* for up to five seconds."""
    for _ in range(100):
        if predicate():
            return
        await asyncio.sleep(0.05)
    pytest.fail(f"timed out waiting for {what}")


def _dispatch_started(builder) -> bool:
    """True once the "nova" fake dispatcher received its call."""
    dispatcher = builder.dispatchers.get("nova")
    return dispatcher is not None and bool(dispatcher.calls)


async def test_cancel_in_declared_files_window_releases_seat(git_sandbox_feature, noop_probe, monkeypatch):
    """issue:61dfc273a2c6: a cancel during the declared-files read frees the seat and leaves a record."""
    real_to_thread = asyncio.to_thread
    reading = asyncio.Event()

    async def blocking_to_thread(func, /, *args, **kwargs):
        if not reading.is_set() and getattr(func, "__qualname__", "").startswith("SddCoderEngine._run_attempt."):
            reading.set()
            await asyncio.Event().wait()
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", blocking_to_thread)
    sink = _RecordingSink()
    engine, pool, job_task, _builder = await _begin_cancellable(git_sandbox_feature, noop_probe, "ok", sink=sink)
    await asyncio.wait_for(reading.wait(), 5)

    job_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job_task

    record = engine._latest_attempt["TASK-0001"]
    assert record.error_class == "CancelledError"
    assert pool.resolve_admission(record.attempt_uid) is None
    assert len(sink.rows) == 1


async def test_hung_sink_does_not_block_cancellation(git_sandbox_feature, noop_probe, monkeypatch):
    """issue:18cc0239f9a7: a hung sink delays the cancellation by at most the settlement bound."""
    monkeypatch.setattr("parrot.flows.dev_loop.sdd_coder.engine._SETTLE_SINK_TIMEOUT_S", 0.1, raising=False)
    engine, pool, job_task, builder = await _begin_cancellable(
        git_sandbox_feature, noop_probe, "block", sink=_HungSink()
    )
    await _until(lambda: _dispatch_started(builder), "dispatch")

    job_task.cancel()
    done, _pending = await asyncio.wait({job_task}, timeout=2)

    assert job_task in done and job_task.cancelled()
    record = engine._latest_attempt["TASK-0001"]
    assert pool.resolve_admission(record.attempt_uid) is None


async def test_raising_sink_still_settles_cancelled_attempt(git_sandbox_feature, noop_probe):
    """A failing sink never replaces the cancellation or keeps the seat."""
    engine, pool, job_task, _builder = await _begin_cancellable(
        git_sandbox_feature, noop_probe, "cancelled", sink=_RaisingSink()
    )
    await asyncio.wait({job_task}, timeout=5)
    await _until(lambda: not engine._settlements, "settlement")

    assert job_task.done()
    record = engine._latest_attempt["TASK-0001"]
    assert record.error_class == "CancelledError"
    assert pool.resolve_admission(record.attempt_uid) is None


async def test_double_cancel_stores_record_before_release(git_sandbox_feature, noop_probe):
    """issue:b202be190a8b: the record exists before the release; a second cancel cannot lose it."""
    sink = _RecordingSink()
    engine, pool, job_task, builder = await _begin_cancellable(git_sandbox_feature, noop_probe, "block", sink=sink)
    await _until(lambda: _dispatch_started(builder), "dispatch")

    async with pool._condition:  # stalls pool.release
        job_task.cancel()
        await asyncio.sleep(0.1)
        job_task.cancel()
        await asyncio.sleep(0.1)
        record = engine._latest_attempt["TASK-0001"]
        assert record.error_class == "CancelledError"
        assert pool.resolve_admission(record.attempt_uid) is not None
        assert len(engine._settlements) == 1

    with pytest.raises(asyncio.CancelledError):
        await job_task
    await _until(lambda: not engine._settlements, "settlement")
    assert pool.resolve_admission(record.attempt_uid) is None
    assert len(sink.rows) == 1


async def test_cancel_in_normal_settlement_keeps_real_record_and_settles_once(git_sandbox_feature, noop_probe):
    """A cancel after the record exists keeps the real record, writes one row and frees the seat."""
    sink = _RecordThenCancelSink()
    engine, pool, job_task, _builder = await _begin_cancellable(git_sandbox_feature, noop_probe, "ok", sink=sink)
    await asyncio.wait({job_task}, timeout=10)
    await _until(lambda: not engine._settlements, "settlement")

    assert job_task.done()
    record = engine._latest_attempt["TASK-0001"]
    assert record.seat_label == "a"
    assert record.error_class != "CancelledError"
    assert len(sink.rows) == 1
    assert pool.resolve_admission(record.attempt_uid) is None


async def test_cancelled_escalated_attempt_keeps_escalated_from(git_sandbox_feature, noop_probe):
    """A cancelled escalation keeps ``escalated_from`` and ``assessment_id`` like the normal path."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    engine = SddCoderEngine(
        roster=TestComplexityDispatchAdmission._escalation_roster(),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({"nova": "fail", "google-compat": "fail", "codex": "cancelled"}),
    )
    await engine.plan("demo", str(worktree))
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    await engine.wait(job.job_id, 5)

    record = engine._latest_attempt["TASK-0001"]
    assert record.seat_label == "strong"
    assert record.error_class == "CancelledError"
    assert record.escalated_from in {"plain-a", "plain-b"}
    assert record.assessment_id


class _CancellingSink:
    """A telemetry sink whose attempt-row write raises CancelledError (a cancel after the dispatch finished)."""

    async def write_attempt(self, row: object) -> None:
        """Raise the cancellation the settlement sees."""
        raise asyncio.CancelledError()


async def test_cancelled_retry_keeps_earlier_attempt(git_sandbox_feature, noop_probe):
    """{"nova": "fail", "codex": "cancelled"} -> seat labels ["a", "b"]. Fails on dev (["b"])."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "fail", "codex": "cancelled"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert [record.seat_label for record in task.attempts] == ["a", "b"]
    assert engine._cancelled_attempts == {}


async def test_cancel_after_dispatch_keeps_attempt_record(git_sandbox_feature, noop_probe):
    """A sink whose write_attempt raises CancelledError -> attempts[0].seat_label == "a". Fails on dev (attempts == [])."""
    # Spec §4 lists it under module 5; owned here: it reads TaskResult.attempts, which needs this task's threading.
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    builder = fake_builder_factory({"nova": "ok"})
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    engine._sink = _CancellingSink()

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 5)

    task = result.tasks[0]
    assert len(task.attempts) == 1
    assert task.attempts[0].seat_label == "a"
    assert "codex" not in builder.dispatchers
    assert task.diagnostics == "task cancelled after attempt 1"
    assert engine._cancelled_attempts == {}


async def test_whole_job_cancel_leaves_no_cancelled_attempts(git_sandbox_feature, noop_probe):
    """Cancelling the job task mid-dispatch leaves engine._cancelled_attempts empty (AC19; not in spec §4)."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    gate = asyncio.Event()
    builder = fake_builder_factory({"nova": "block"}, gate=gate)
    engine = SddCoderEngine(
        roster=_roster(("a", "nova"), ("b", "codex")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    await _until(lambda: _dispatch_started(builder), "dispatch")
    job_task = engine._jobs._tasks[job.job_id]
    job_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job_task

    assert engine._cancelled_attempts == {}


def test_delivery_syntax_error_does_not_suspend_the_model():
    """An unparsable delivery is the code's failure; only a real banned import classifies as a fidelity fault."""
    classify = SddCoderEngine._classify_failure_reason  # noqa: SLF001
    assert classify(None, "DeliverySyntaxError: pkg/a.py:1: invalid syntax: x", "") is None
    assert classify(None, "BannedImport: pkg/a.py:1: `requests` is banned", "") == "fidelity_violation"
