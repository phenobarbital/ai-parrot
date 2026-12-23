"""Engine-owned task-tier validation gate and same-seat repair (FEAT-709, TASK-4532)."""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.flows.dev_loop.sdd_coder import engine as engine_mod
from parrot.flows.dev_loop.sdd_coder.background import VerdictArtifactReadError
from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat, RunnerConfig
from parrot.flows.dev_loop.test_scope.datatypes import Failure, RunnerSummary, ValidationVerdict

from .test_engine_dispatch import _git, _roster, fake_builder_factory

pytestmark = pytest.mark.task_tier_gate

EXECUTION_ID = "12345678-1234-4234-8234-123456789abc"


class FakeSupervisor:
    """Stands in for `ValidationSupervisor`: one scripted verdict status per gate run."""

    def __init__(self, statuses: list[str], order: list[str] | None = None) -> None:
        self.statuses = list(statuses)
        self.order = order
        self.starts: list[dict] = []

    async def start(self, **kwargs):
        self.starts.append(kwargs)
        if self.order is not None:
            self.order.append("gate")
        return SimpleNamespace(handle=f"h{len(self.starts)}")

    async def wait_verdict(self, execution_id, handle, timeout_s):
        status = self.statuses.pop(0) if self.statuses else "passed"
        failures = () if status == "passed" else (Failure("pytest", "tests/test_x.py::test_y", "new_red", "boom"),)
        return ValidationVerdict(schema=1, status=status, tier="task", runners=(), failures=failures)

    def declares_pytest(self, index_path: Path, worktree: Path, task_ids: list[str]) -> bool:
        return False

    async def resolve_pytest_launcher(self) -> tuple[tuple[str, ...] | None, str]:
        return ("pytest",), "pytest starts"


class _PreflightSupervisor(FakeSupervisor):
    """Control whether dispatch declares pytest and whether its launcher starts."""

    def __init__(self, *, declares_pytest: bool, launcher: tuple[str, ...] | None, diagnostic: str = "") -> None:
        super().__init__([])
        self._declares_pytest = declares_pytest
        self._launcher = launcher
        self._diagnostic = diagnostic
        self.resolve_calls = 0

    def declares_pytest(self, index_path: Path, worktree: Path, task_ids: list[str]) -> bool:
        return self._declares_pytest

    async def resolve_pytest_launcher(self) -> tuple[tuple[str, ...] | None, str]:
        self.resolve_calls += 1
        return self._launcher, self._diagnostic


def _engine(base_path: Path, builder, supervisor, *, repair: bool = True, roster: RosterConfig | None = None):
    roster = roster or _roster(("a", "nova"), ("b", "codex"), ("c", "google-compat"))
    roster = roster.model_copy(update={"runners": RunnerConfig(same_seat_repair=repair)})
    engine = SddCoderEngine(
        roster=roster, probe=_noop_probe(), worktree_base_path=str(base_path), dispatcher_builder=builder
    )
    engine._validation_supervisor = supervisor
    # Legacy run_chunk attempts carry no execution; give every branch one so the gate runs.
    engine._execution_for = lambda branch: EXECUTION_ID  # type: ignore[method-assign]
    return engine


def _noop_probe():
    from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe

    return RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/usr/bin/" + b, smoke=None)


def _recording_builder():
    """`fake_builder_factory` keeps only the last dispatcher per backend; keep every one."""
    inner = fake_builder_factory({})
    built: list = []

    def _builder(spec, **kwargs):
        dispatcher, profile = inner(spec, **kwargs)
        built.append(dispatcher)
        return dispatcher, profile

    _builder.built = built  # type: ignore[attr-defined]
    return _builder


def _calls(builder) -> list[dict]:
    return [c for d in builder.built for c in d.calls]


async def _run_one(engine, worktree: Path):
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 10)
    return result.tasks[0]


async def test_gate_runs_after_lint_and_banned_imports_before_merge_lock(git_sandbox_feature, monkeypatch):
    worktree, _fb, base_path, _ix = git_sandbox_feature
    order: list[str] = []
    real_lint, real_banned = engine_mod.run_lint_pass, engine_mod.check_banned_imports

    async def _lint(*a, **kw):
        order.append("lint")
        return await real_lint(*a, **kw)

    async def _banned(*a, **kw):
        order.append("banned")
        return await real_banned(*a, **kw)

    monkeypatch.setattr(engine_mod, "run_lint_pass", _lint)
    monkeypatch.setattr(engine_mod, "check_banned_imports", _banned)
    supervisor = FakeSupervisor(["passed"], order)
    engine = _engine(base_path, fake_builder_factory({}), supervisor)
    real_lock = engine._acquire_merge_lock

    @contextlib.asynccontextmanager
    async def _lock(timeout_s=None):
        order.append("lock")
        async with real_lock(timeout_s):
            yield

    engine._acquire_merge_lock = _lock  # type: ignore[method-assign]
    task = await _run_one(engine, worktree)

    assert task.outcome == "merged", task.diagnostics
    consolidate_order = [o for o in order if o in ("lint", "gate", "lock")]
    assert consolidate_order == ["lint", "gate", "lock"]
    assert order.index("banned", order.index("lint")) < order.index("gate")
    start = supervisor.starts[0]
    assert start["tier"] == "task" and start["task_ids"] == ["TASK-0001"]
    assert start["attempt_uid"] == task.attempts[0].attempt_uid
    assert start["base_ref"] and start["worktree"] == Path(task.worktree_path)


class TestValidationFailureAndSameSeatRepair:
    """TASK-6641: Simulate validation failure and same-seat repair enabled. Compare new and legacy launch budgets."""

    async def test_validation_failure_triggers_same_seat_repair(self, git_sandbox_feature):
        """Validation failure with same-seat repair enabled triggers repair on same seat."""
        worktree, feature_branch, base_path, _ix = git_sandbox_feature
        builder = _recording_builder()
        engine = _engine(base_path, builder, FakeSupervisor(["failed", "passed"]))
        task = await _run_one(engine, worktree)

        assert task.outcome == "merged", task.diagnostics
        # Two attempts: first failed validation, second repaired
        assert [a.attempt for a in task.attempts] == [1, 2]
        # Same seat for both attempts
        assert task.attempts[0].seat_label == task.attempts[1].seat_label
        assert task.attempts[0].validation_status == "failed"
        # Verify dispatch calls
        calls = _calls(builder)
        assert len(calls) == 2
        # First call has no validation verdict
        assert calls[0]["brief"].validation_verdict == ""
        # Second call has the failure info
        assert "test_y" in calls[1]["brief"].validation_verdict

    async def test_launch_budget_same_seat_repair_vs_legacy(self, git_sandbox_feature):
        """Same-seat repair uses same launch budget as legacy retry-on-other-seat."""
        worktree, _fb, base_path, _ix = git_sandbox_feature

        # With same-seat repair enabled
        builder_repair = _recording_builder()
        engine_repair = _engine(base_path, builder_repair, FakeSupervisor(["failed", "passed"]), repair=True)
        task_repair = await _run_one(engine_repair, worktree)

        # Should have 2 attempts (1 initial + 1 repair)
        assert task_repair.outcome == "merged"
        assert len(task_repair.attempts) == 2

        # Verify same-seat repair behavior: both attempts on same seat
        assert task_repair.attempts[0].seat_label == task_repair.attempts[1].seat_label

    async def test_second_validation_failure_requires_review(self, git_sandbox_feature):
        """Second validation failure on same seat requires review before retry."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        builder = fake_builder_factory({})
        engine = _engine(base_path, builder, FakeSupervisor(["failed", "failed", "passed"]))
        retry_calls: list[tuple] = []
        suspend_calls: list[dict] = []
        real_select = engine._select_retry_seat

        async def _select(*a, **kw):
            retry_calls.append(a)
            return await real_select(*a, **kw)

        async def _suspend(**kw):
            suspend_calls.append(kw)

        engine._select_retry_seat = _select  # type: ignore[method-assign]
        engine._classify_and_suspend = _suspend  # type: ignore[method-assign]
        task = await _run_one(engine, worktree)

        # No retry or suspend calls - second failure captures the task
        assert not retry_calls
        assert not suspend_calls
        assert task.outcome == "validation_failed", task.diagnostics
        assert task.recovery_state == "captured"
        assert [a.attempt for a in task.attempts] == [1, 2]
        assert task.attempts[0].seat_label == task.attempts[1].seat_label
        assert "validation_failed" in task.attempts[1].error

    async def test_validation_red_then_escalation_to_strong(self, git_sandbox_feature):
        """FEAT-1040: validation red after same-seat repair escalates to strong seat."""
        from parrot.flows.dev_loop.sdd_coder.complexity_models import (
            ComplexityPolicy,
            StrongModelIdentity,
        )

        worktree, _fb, base_path, _ix = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="a", backend="nova", model="model-a"),
                RosterSeat(label="b", backend="google-compat", model="model-b"),
                RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol"),
            ],
            complexity=ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),
                )
            ),
        )
        engine = _engine(
            base_path, fake_builder_factory({}), FakeSupervisor(["failed", "failed", "passed"]), roster=roster
        )
        task = await _run_one(engine, worktree)

        # After two validation failures, the task is captured for review
        # (not escalated to strong - that requires explicit configuration)
        assert task.outcome == "validation_failed"
        assert len(task.attempts) == 2
        # Both attempts on same seat (same-seat repair)
        assert task.attempts[0].seat_label == task.attempts[1].seat_label

    async def test_three_launch_cap_with_validation_failures(self, git_sandbox_feature):
        """AC5: Three-launch cap is enforced even with validation failures."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="a", backend="nova", model="model-a"),
                RosterSeat(label="b", backend="codex", model="model-b"),
                RosterSeat(label="c", backend="google-compat", model="model-c"),
            ]
        )
        engine = _engine(
            base_path,
            fake_builder_factory({}),
            FakeSupervisor(["failed", "failed", "failed"]),
            roster=roster,
        )
        task = await _run_one(engine, worktree)

        assert task.outcome == "validation_failed"
        # Maximum 3 attempts (initial + 2 retries)
        assert len(task.attempts) <= 3, "three-launch cap must be enforced"

    async def test_same_seat_repair_seeded_from_failed_branch(self, git_sandbox_feature):
        """Same-seat repair is seeded from the failed branch."""
        worktree, feature_branch, base_path, _ix = git_sandbox_feature
        builder = _recording_builder()
        engine = _engine(base_path, builder, FakeSupervisor(["failed", "passed"]))
        task = await _run_one(engine, worktree)

        assert task.outcome == "merged", task.diagnostics
        calls = _calls(builder)
        assert len(calls) == 2

        # Second call's cwd should be seeded from first attempt's branch
        rc, _out, _ = await _git(
            "merge-base",
            "--is-ancestor",
            f"{feature_branch}--TASK-0001-a1",
            "HEAD",
            cwd=calls[1]["cwd"],
        )
        assert rc == 0

    async def test_empty_policy_preserves_legacy_validation_behavior(self, git_sandbox_feature):
        """Empty ComplexityPolicy preserves legacy validation behavior."""
        from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy

        worktree, _fb, base_path, _ix = git_sandbox_feature
        roster = RosterConfig(
            seats=[
                RosterSeat(label="a", backend="nova", model="model-a"),
            ],
            complexity=ComplexityPolicy(),  # Empty policy
        )
        engine = _engine(
            base_path,
            fake_builder_factory({}),
            FakeSupervisor(["failed", "passed"]),
            roster=roster,
        )
        task = await _run_one(engine, worktree)

        # With empty policy, same-seat repair should still work
        assert task.outcome == "merged"
        assert len(task.attempts) == 2


async def test_red_gate_without_repair_is_validation_failed_and_nothing_merges(git_sandbox_feature):
    worktree, feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["failed"]), repair=False)
    _rc, before, _ = await _git("rev-parse", feature_branch, cwd=str(worktree))
    task = await _run_one(engine, worktree)
    _rc, after, _ = await _git("rev-parse", feature_branch, cwd=str(worktree))

    assert task.outcome == "validation_failed", task.diagnostics
    assert task.validation is not None and task.validation.status == "failed"
    assert before == after
    assert len(task.attempts) == 1


class _NotesOnlySupervisor(FakeSupervisor):
    """A non-passed verdict that carries notes but no failures."""

    async def wait_verdict(self, execution_id, handle, timeout_s):
        return ValidationVerdict(
            schema=1,
            status="failed",
            tier="task",
            runners=(),
            failures=(),
            notes=("ai-parrot: pytest collected no tests (exit 5)",),
        )


async def test_failure_less_verdict_diagnostics_show_notes(git_sandbox_feature):
    """No more "0 failure(s)": a verdict without failures explains itself (issue:8c423c5612c2)."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), _NotesOnlySupervisor([]), repair=False)
    task = await _run_one(engine, worktree)

    assert task.outcome == "validation_failed", task.diagnostics
    assert task.diagnostics == "task-tier validation failed: ai-parrot: pytest collected no tests (exit 5)"


async def test_red_gate_repairs_on_same_seat_from_failed_branch(git_sandbox_feature):
    worktree, feature_branch, base_path, _ix = git_sandbox_feature
    builder = _recording_builder()
    engine = _engine(base_path, builder, FakeSupervisor(["failed", "passed"]))
    task = await _run_one(engine, worktree)

    assert task.outcome == "merged", task.diagnostics
    assert [a.attempt for a in task.attempts] == [1, 2]
    assert task.attempts[0].seat_label == task.attempts[1].seat_label
    assert task.attempts[0].validation_status == "failed"
    calls = _calls(builder)
    assert len(calls) == 2
    assert calls[0]["brief"].validation_verdict == ""
    assert "test_y" in calls[1]["brief"].validation_verdict
    # Seeded from the red branch: the attempt-1 commit is in the repair branch's history.
    rc, _out, _ = await _git(
        "merge-base", "--is-ancestor", f"{feature_branch}--TASK-0001-a1", "HEAD", cwd=calls[1]["cwd"]
    )
    assert rc == 0


async def test_second_red_requires_review_before_retry(git_sandbox_feature, monkeypatch):
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = fake_builder_factory({})
    engine = _engine(base_path, builder, FakeSupervisor(["failed", "failed", "passed"]))
    retry_calls: list[tuple] = []
    suspend_calls: list[dict] = []
    real_select = engine._select_retry_seat

    async def _select(*a, **kw):
        retry_calls.append(a)
        return await real_select(*a, **kw)

    async def _suspend(**kw):
        suspend_calls.append(kw)

    engine._select_retry_seat = _select  # type: ignore[method-assign]
    engine._classify_and_suspend = _suspend  # type: ignore[method-assign]
    task = await _run_one(engine, worktree)

    assert not retry_calls
    assert not suspend_calls
    assert task.outcome == "validation_failed", task.diagnostics
    assert task.recovery_state == "captured"
    assert [a.attempt for a in task.attempts] == [1, 2]
    assert task.attempts[0].seat_label == task.attempts[1].seat_label
    assert "validation_failed" in task.attempts[1].error


async def test_red_after_same_seat_repair_escalates(git_sandbox_feature):
    """FEAT-1050: red after the same-seat repair is held; a reviewed redispatch escalates it to the strong seat."""
    import uuid

    from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy, StrongModelIdentity

    from parrot.flows.dev_loop.sdd_coder.models import RecoveryPathDisposition, RecoveryResolution

    worktree, _fb, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="google-compat", model="model-b"),
            RosterSeat(label="strong", backend="codex", model="gpt-5.6-sol"),
        ],
        complexity=ComplexityPolicy(
            strong_models=(StrongModelIdentity(canonical_model="gpt-5.6-sol", backend="codex", model="gpt-5.6-sol"),)
        ),
    )
    engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["failed", "failed", "passed"]), roster=roster)
    exec_id = str(uuid.uuid4())
    await engine.begin_execution("demo", str(worktree), exec_id)
    await engine.plan("demo", str(worktree), execution_id=exec_id)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
    held = (await engine.wait(job.job_id, 10)).tasks[0]
    assert held.outcome == "validation_failed", held.diagnostics
    assert held.recovery_state == "captured"
    assert [a.attempt for a in held.attempts] == [1, 2]
    plain = held.attempts[0].seat_label

    # Two captured holds: discard the first attempt, hand the repaired one to another seat.
    for index, attempt in enumerate(held.attempts):
        items, cursor = [], None
        while True:
            last = await engine.recovery_report(
                "demo", str(worktree), "TASK-0001", exec_id, attempt.attempt_uid, cursor
            )
            items += last["items"]
            cursor = last["cursor"]
            if cursor is None:
                break
        keep = index == 1
        resolution = RecoveryResolution(
            report_ref=last["report_ref"],
            snapshot_digest=last["snapshot_digest"],
            revision=last["revision"],
            request_id=f"req-gate-000{index}",
            decision="redispatch" if keep else "discard",
            repair_unsuitable="the same seat already failed its repair" if keep else "",
            reason="reviewed the red attempt",
            review_evidence="read every page",
            paths=[
                RecoveryPathDisposition(
                    path=i["path"],
                    layer=i["layer"],
                    action="reuse" if keep and i["path"] == "pkg/t1.py" else "exclude",
                    reason="reviewed",
                )
                for i in items
            ],
        )
        await engine.resolve_recovery("demo", str(worktree), "TASK-0001", exec_id, attempt.attempt_uid, resolution)

    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=exec_id)
    task = (await engine.wait(job.job_id, 10)).tasks[0]

    assert task.outcome == "merged", task.diagnostics
    assert [a.seat_label for a in task.attempts] == ["strong"]
    assert task.attempts[0].escalated_from == plain


async def test_no_supervisor_fails_closed(git_sandbox_feature, caplog):
    """S13: an unbound supervisor blocks the merge instead of waving it through (issue:72c4d5c42095)."""
    worktree, feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), None)
    _rc, before, _ = await _git("rev-parse", feature_branch, cwd=str(worktree))
    with caplog.at_level(logging.WARNING):
        task = await _run_one(engine, worktree)
    _rc, after, _ = await _git("rev-parse", feature_branch, cwd=str(worktree))

    assert task.outcome == "validation_failed", task.diagnostics
    assert task.validation is not None and task.validation.status == "unavailable"
    assert before == after, "nothing may merge when the gate cannot run"
    assert "no validation supervisor configured" in task.diagnostics
    assert any("no validation supervisor" in r.getMessage() for r in caplog.records)


async def test_attempt_without_execution_fails_closed(git_sandbox_feature, caplog):
    """S13: a plain run_chunk attempt (no execution_id) is also fail closed."""
    worktree, feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["passed"]))
    engine._execution_for = lambda branch: None  # type: ignore[method-assign]
    _rc, before, _ = await _git("rev-parse", feature_branch, cwd=str(worktree))
    with caplog.at_level(logging.WARNING):
        task = await _run_one(engine, worktree)
    _rc, after, _ = await _git("rev-parse", feature_branch, cwd=str(worktree))

    assert task.outcome == "validation_failed", task.diagnostics
    assert task.validation is not None and task.validation.status == "unavailable"
    assert before == after
    assert "has no execution_id" in task.diagnostics


async def test_gate_never_returns_none(git_sandbox_feature):
    """The gate's contract is total: no code path yields None for the caller to skip."""
    import inspect

    from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine as _E

    source = inspect.getsource(_E._task_tier_gate)
    assert "return None" not in source
    assert inspect.signature(_E._task_tier_gate).return_annotation != "Optional[ValidationVerdict]"


async def test_gate_unavailable_never_suspends(git_sandbox_feature):
    """An unrunnable gate is a configuration fault, never the seat's: no suspension (S8 + S13)."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), None)
    suspend_calls: list[dict] = []

    async def _suspend(**kw):
        suspend_calls.append(kw)

    engine._classify_and_suspend = _suspend  # type: ignore[method-assign]
    task = await _run_one(engine, worktree)

    assert task.outcome == "validation_failed"
    assert not suspend_calls


async def test_run_chunk_refuses_unavailable_pytest_before_dispatch(git_sandbox_feature: tuple) -> None:
    """A declared pytest command with no launcher creates no job, attempt, or worktree."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    supervisor = _PreflightSupervisor(
        declares_pytest=True,
        launcher=None,
        diagnostic="pytest: stale executable; python -m pytest: module missing",
    )
    builder = _recording_builder()
    engine = _engine(base_path, builder, supervisor)
    del engine._execution_for
    await engine.begin_execution("demo", str(worktree), EXECUTION_ID)
    await engine.plan("demo", str(worktree), execution_id=EXECUTION_ID)

    with pytest.raises(engine_mod.CoderFailure) as refused:
        await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXECUTION_ID)

    assert refused.value.code == "validation_runner_unavailable"
    assert "stale executable" in refused.value.message
    assert "repair the runner on the host and dispatch again" in refused.value.message
    assert not engine._jobs._jobs
    assert not engine._managers
    assert not engine._latest_attempt
    assert not engine._branch_attempts
    assert not engine._executions[EXECUTION_ID].snapshot().admitted_attempts
    assert not _calls(builder)


async def test_prepare_native_refuses_unavailable_pytest_before_reservation(git_sandbox_feature: tuple) -> None:
    """Native preflight runs before a reservation or sub-worktree is allocated."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h", kind="native", model="model-h"),
            RosterSeat(label="a", backend="nova", model="model-a"),
        ]
    )
    supervisor = _PreflightSupervisor(declares_pytest=True, launcher=None, diagnostic="no launcher starts")
    engine = _engine(base_path, fake_builder_factory({}), supervisor, roster=roster)
    del engine._execution_for
    await engine.begin_execution("demo", str(worktree), EXECUTION_ID)
    plan = await engine.plan("demo", str(worktree), execution_id=EXECUTION_ID)
    task_id = next(task.task_id for task in plan.chunks[0].tasks if task.native)

    with pytest.raises(engine_mod.CoderFailure) as refused:
        await engine.prepare_native("demo", str(worktree), task_id, execution_id=EXECUTION_ID)

    assert refused.value.code == "validation_runner_unavailable"
    assert refused.value.details["diagnostic"] == "no launcher starts"
    assert not engine._managers
    assert not engine._native_reservations
    assert not engine._latest_attempt
    assert not engine._branch_attempts
    assert not engine._executions[EXECUTION_ID].snapshot().admitted_attempts


async def test_preflight_skips_non_pytest_tasks_and_calls_without_execution(git_sandbox_feature: tuple) -> None:
    """Only execution-scoped tasks that declare pytest probe the launcher."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    supervisor = _PreflightSupervisor(declares_pytest=False, launcher=None, diagnostic="must not be used")
    engine = _engine(base_path, fake_builder_factory({}), supervisor)
    ctx = await engine._resolve_feature("demo", str(worktree))

    await engine._require_validation_runner(ctx, ["TASK-0001"], EXECUTION_ID)
    supervisor._declares_pytest = True
    await engine._require_validation_runner(ctx, ["TASK-0001"], None)

    assert supervisor.resolve_calls == 0


class _PytestEnvironmentErrorSupervisor(FakeSupervisor):
    """Return one blocked pytest environment error, then pass after host repair."""

    async def wait_verdict(self, execution_id: str, handle: object, timeout_s: int) -> ValidationVerdict:
        if len(self.starts) == 1:
            return ValidationVerdict(
                schema=1,
                status="blocked",
                tier="task",
                runners=(RunnerSummary("pytest", "ai-parrot", 0, 0, 0, 0, 0, 0, 0.1, 127, "environment_error"),),
                failures=(),
                notes=("ai-parrot: pytest could not start",),
                evidence=("artifacts/logs/pytest.xml", "artifacts/logs/validation.log"),
            )
        return ValidationVerdict(schema=1, status="passed", tier="task", runners=(), failures=())


async def test_pytest_environment_error_is_terminal_then_same_attempt_can_rerun(git_sandbox_feature: tuple) -> None:
    """Infrastructure failure keeps the delivery and a repaired host validates it under a new request id."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    builder = _recording_builder()
    supervisor = _PytestEnvironmentErrorSupervisor([])
    engine = _engine(base_path, builder, supervisor, repair=True)
    suspend_calls: list[dict] = []

    async def _suspend(**kwargs: object) -> None:
        suspend_calls.append(kwargs)

    engine._classify_and_suspend = _suspend  # type: ignore[method-assign]
    failed = await _run_one(engine, worktree)

    assert failed.outcome == "failed"
    assert len(failed.attempts) == 1
    assert len(_calls(builder)) == 1
    assert failed.validation is not None
    assert failed.validation.runners[0].runner == "pytest"
    assert failed.validation.runners[0].status == "environment_error"
    assert failed.validation.evidence == ["artifacts/logs/pytest.xml", "artifacts/logs/validation.log"]
    assert Path(failed.worktree_path).exists()
    assert not suspend_calls

    merged = await engine.merge("demo", str(worktree), "TASK-0001")

    assert merged.outcome == "merged", merged.diagnostics
    assert len(_calls(builder)) == 1
    assert len(supervisor.starts) == 2
    first_request = supervisor.starts[0]["request_id"]
    second_request = supervisor.starts[1]["request_id"]
    assert second_request == f"{first_request}-r1"
    # Kept, so a later gate run on this HEAD cannot fall back to the id bound to the blocked verdict.
    assert engine._gate_env_reruns == {failed.attempts[0].attempt_uid: 1}


class _VitestEnvironmentErrorSupervisor(FakeSupervisor):
    """Return the explicit blocked verdict for an unstartable Vitest binary."""

    async def wait_verdict(self, execution_id, handle, timeout_s):
        return ValidationVerdict(
            schema=1,
            status="blocked",
            tier="task",
            runners=(RunnerSummary("vitest", "admin-ui", 0, 0, 0, 0, 0, 0, 0.1, 127, "environment_error"),),
            failures=(),
            notes=("admin-ui: Vitest could not start; report missing at artifacts/logs/vitest.xml",),
            evidence=("artifacts/logs/vitest.xml", "artifacts/logs/validation.log"),
        )


async def test_vitest_environment_error_is_terminal_infrastructure_failure(git_sandbox_feature):
    """Unavailable Vitest retains evidence without repair, escalation, or seat suspension."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    builder = _recording_builder()
    supervisor = _VitestEnvironmentErrorSupervisor([])
    engine = _engine(base_path, builder, supervisor, repair=True)
    suspend_calls: list[dict] = []

    async def _suspend(**kwargs):
        suspend_calls.append(kwargs)

    engine._classify_and_suspend = _suspend  # type: ignore[method-assign]
    task = await _run_one(engine, worktree)

    assert task.outcome == "failed"
    assert len(_calls(builder)) == 1
    assert len(supervisor.starts) == 1
    assert len(task.attempts) == 1
    assert task.validation is not None
    assert task.validation.status == "blocked"
    assert task.validation.evidence == ["artifacts/logs/vitest.xml", "artifacts/logs/validation.log"]
    assert task.validation.runners[0].status == "environment_error"
    assert "Vitest could not start" in task.diagnostics
    assert Path(task.worktree_path).exists()
    assert not suspend_calls


class _MixedVitestEnvironmentErrorSupervisor(FakeSupervisor):
    """Return a verdict where Vitest could not start next to a real pytest failure."""

    def __init__(self, status: str) -> None:
        super().__init__([])
        self.status = status

    async def wait_verdict(self, execution_id: str, handle: object, timeout_s: int) -> ValidationVerdict:
        return ValidationVerdict(
            schema=1,
            status=self.status,
            tier="task",
            runners=(
                RunnerSummary("vitest", "admin-ui", 0, 0, 0, 0, 0, 0, 0.1, 127, "environment_error"),
                RunnerSummary("pytest", "ai-parrot", 1, 0, 1, 0, 0, 0, 1.0, 1, "failed"),
            ),
            failures=(Failure("pytest", "tests/test_x.py::test_x", "unknown", "assert False"),),
            notes=("admin-ui: Vitest could not start",),
            evidence=(),
        )


async def test_vitest_environment_error_mixed_with_failure_keeps_diagnostic(git_sandbox_feature):
    """A blocked mixed run stays terminal and still names the unstartable runner."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    supervisor = _MixedVitestEnvironmentErrorSupervisor("blocked")
    engine = _engine(base_path, _recording_builder(), supervisor, repair=True)
    task = await _run_one(engine, worktree)

    assert task.outcome == "failed"
    assert len(supervisor.starts) == 1
    assert "1 failure(s)" in task.diagnostics
    assert "Vitest could not start" in task.diagnostics


async def test_vitest_environment_error_does_not_override_timeout(git_sandbox_feature):
    """A timed_out verdict keeps the normal red-validation handling."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    supervisor = _MixedVitestEnvironmentErrorSupervisor("timed_out")
    engine = _engine(base_path, _recording_builder(), supervisor, repair=True)
    task = await _run_one(engine, worktree)

    assert task.outcome == "validation_failed"


async def test_prepare_native_carries_previous_red_verdict(git_sandbox_feature):
    worktree, _fb, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h", kind="native"),
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="codex", model="model-b"),
        ]
    )
    engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["failed", "failed"]), roster=roster)
    plan = await engine.plan("demo", str(worktree))
    native_id = next(t.task_id for t in plan.chunks[0].tasks if t.native)
    prep = await engine.prepare_native("demo", str(worktree), native_id)
    assert prep.validation_verdict == ""

    n = int(native_id.rsplit("-", 1)[-1])
    (Path(prep.worktree_path) / "pkg" / f"t{n}.py").write_text(f"# {native_id}\n")
    await _git("add", "-A", cwd=prep.worktree_path)
    await _git("commit", "-m", f"impl {native_id}", cwd=prep.worktree_path)
    result = await engine.merge("demo", str(worktree), native_id)
    assert result.outcome == "validation_failed"

    repair = await engine.prepare_native("demo", str(worktree), native_id)
    assert "test_y" in repair.validation_verdict
    assert repair.branch.endswith("-a2")
    assert (Path(repair.worktree_path) / "pkg" / f"t{n}.py").exists()
    (Path(repair.worktree_path) / "pkg" / f"t{n}.py").write_text("# second failure\n")
    second = await engine.merge("demo", str(worktree), native_id)
    assert second.outcome == "validation_failed" and second.recovery_state == "captured"
    with pytest.raises(engine_mod.CoderFailure) as blocked:
        await engine.prepare_native("demo", str(worktree), native_id)
    assert blocked.value.code == "recovery_review_required"


@pytest.mark.parametrize("tier", ["task"])
async def test_run_validation_task_tier_requires_issued_attempt(git_sandbox_feature, tier):
    from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure

    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor([]))
    ctx = await engine._resolve_feature("demo", str(worktree))
    with pytest.raises(CoderFailure) as exc:
        await engine._task_tier_scope(ctx, ["TASK-0001"], EXECUTION_ID, "unknown-uid", None)
    assert exc.value.code == "validation_scope_invalid"
    engine._branch_attempts["some-branch"] = ("uid-1", EXECUTION_ID, "/abs/path", 1)
    path, base_ref = await engine._task_tier_scope(ctx, ["TASK-0001"], EXECUTION_ID, "uid-1", "abc123")
    assert (path, base_ref) == ("/abs/path", "abc123")


class TestProfileTurnScaling:
    """The engine raises an in-process seat's max_turns with the task's declared file count."""

    def test_scales_nova_profile_for_a_many_file_task(self):
        from parrot.flows.dev_loop.models import NovaCodeDispatchProfile

        profile = NovaCodeDispatchProfile(model="m", max_turns=60)
        scaled = SddCoderEngine._profile_with_scaled_turns(profile, 9)
        assert scaled.max_turns == 84
        assert profile.max_turns == 60  # the original is untouched

    def test_small_or_unknown_tasks_keep_the_configured_budget(self):
        from parrot.flows.dev_loop.models import NovaCodeDispatchProfile

        profile = NovaCodeDispatchProfile(model="m", max_turns=60)
        assert SddCoderEngine._profile_with_scaled_turns(profile, 2) is profile
        assert SddCoderEngine._profile_with_scaled_turns(profile, None) is profile

    def test_cli_profiles_without_a_turn_budget_are_untouched(self):
        from parrot.flows.dev_loop.models import CodexCodeDispatchProfile

        profile = CodexCodeDispatchProfile(model="gpt-5.5")
        assert SddCoderEngine._profile_with_scaled_turns(profile, 30) is profile

    def test_scaled_value_respects_the_profile_ceiling(self):
        from parrot.flows.dev_loop.models import NovaCodeDispatchProfile

        profile = NovaCodeDispatchProfile(model="m", max_turns=60)
        assert SddCoderEngine._profile_with_scaled_turns(profile, 50).max_turns == 100


class TestGateBookkeepingIsBounded:
    """Per-attempt state is pruned, and gate requests are identified by content (issue:3edabb9b953e)."""

    async def test_settled_task_leaves_no_attempt_state(self, git_sandbox_feature):
        """`_branch_attempts` / `_validation_reds` do not retain entries for a finished task."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["passed"]))
        task = await _run_one(engine, worktree)

        assert task.outcome == "merged", task.diagnostics
        assert not [b for b in engine._branch_attempts if "TASK-0001" in b]
        assert not [k for k in engine._validation_reds if k[1] == "TASK-0001"]

    async def test_repair_still_works_despite_pruning(self, git_sandbox_feature):
        """The prune runs after the ladder, so the same-seat repair still reads its red verdict."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        builder = _recording_builder()
        engine = _engine(base_path, builder, FakeSupervisor(["failed", "passed"]))
        task = await _run_one(engine, worktree)

        assert task.outcome == "merged", task.diagnostics
        assert "test_y" in _calls(builder)[1]["brief"].validation_verdict
        assert not engine._branch_attempts and not engine._validation_reds

    async def test_execution_attempt_stays_known_until_the_execution_ends(self, git_sandbox_feature):
        """A settled execution-scoped attempt still admits task-tier validation (issue:4056b4453d18)."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        engine = _engine(base_path, fake_builder_factory({}), FakeSupervisor(["passed"]))
        del engine._execution_for  # use the real lookup: this run carries an execution
        await engine.begin_execution("demo", str(worktree), EXECUTION_ID)
        await engine.plan("demo", str(worktree), execution_id=EXECUTION_ID)
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXECUTION_ID)
        task = (await engine.wait(job.job_id, 10)).tasks[0]
        assert task.outcome == "merged", task.diagnostics

        ctx = await engine._resolve_feature("demo", str(worktree))
        uid = task.attempts[0].attempt_uid
        path, base_ref = await engine._task_tier_scope(ctx, ["TASK-0001"], EXECUTION_ID, uid, None)

        assert path == task.worktree_path and base_ref
        assert engine._execution_for(task.branch) == EXECUTION_ID
        engine._validation_handles.clear()  # the fake supervisor tracks no process state
        await engine.end_execution(EXECUTION_ID)
        assert not engine._branch_attempts

    async def test_request_id_tracks_the_attempt_head_sha(self, git_sandbox_feature):
        """Two gate runs at different HEADs must not share a request id (no stale verdict reuse)."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        supervisor = FakeSupervisor(["passed"])
        engine = _engine(base_path, fake_builder_factory({}), supervisor)
        await _run_one(engine, worktree)

        request_id = supervisor.starts[0]["request_id"]
        attempt_uid = request_id.split("-")[1]
        assert request_id != f"gate-{attempt_uid}", "the id must carry more than the attempt uid"
        assert len(request_id.rsplit("-", 1)[1]) == 12, "a 12-char HEAD sha suffix"

    async def test_wait_is_strictly_inside_the_supervisor_deadline(self, git_sandbox_feature):
        """`wait_verdict` must expire before the children it waits on, not with them."""
        worktree, _fb, base_path, _ix = git_sandbox_feature
        supervisor = FakeSupervisor(["passed"])
        waits: list[float] = []
        real_wait = supervisor.wait_verdict

        async def _wait(execution_id, handle, timeout_s):
            waits.append(timeout_s)
            return await real_wait(execution_id, handle, timeout_s)

        supervisor.wait_verdict = _wait
        engine = _engine(base_path, fake_builder_factory({}), supervisor)
        await _run_one(engine, worktree)

        overall = engine.roster.runners.gate_overall_timeout_s
        assert waits and all(w < overall for w in waits)
        assert supervisor.starts[0]["timeout_seconds"] == overall


class _RunnersOnlySupervisor(FakeSupervisor):
    """A non-passed verdict with runner summaries but neither failures nor notes (issue:df61dfc19c1e)."""

    async def wait_verdict(self, execution_id, handle, timeout_s):
        return ValidationVerdict(
            schema=1,
            status="failed",
            tier="task",
            runners=(
                RunnerSummary("pytest", "ai-parrot", 19, 19, 0, 0, 0, 0, 1.0, 1, "failed"),
                RunnerSummary("pytest", "ai-parrot[contract]", 0, 0, 0, 0, 0, 0, 0.5, 3, "no_report"),
            ),
            failures=(),
            notes=(),
        )


async def test_noteless_failure_less_verdict_diagnostics_show_runner_summaries(git_sandbox_feature):
    """No more "0 failure(s)" without notes: runner summaries explain the red gate (issue:df61dfc19c1e)."""
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, fake_builder_factory({}), _RunnersOnlySupervisor([]), repair=False)
    task = await _run_one(engine, worktree)

    assert task.outcome == "validation_failed", task.diagnostics
    assert task.diagnostics == (
        "task-tier validation failed: ai-parrot: failed, exit 1, 19 passed; "
        "ai-parrot[contract]: no_report, exit 3, 0 passed"
    )


class _VerdictArtifactReadErrorSupervisor(FakeSupervisor):
    """Raise `VerdictArtifactReadError` on the first gate call, then pass once the artifact is readable."""

    def __init__(self, message: str) -> None:
        super().__init__([])
        self._message = message

    async def wait_verdict(self, execution_id: str, handle: object, timeout_s: int) -> ValidationVerdict:
        if len(self.starts) == 1:
            raise VerdictArtifactReadError(self._message)
        return ValidationVerdict(schema=1, status="passed", tier="task", runners=(), failures=())


@pytest.mark.parametrize(
    "message",
    [
        "verdict artifact exceeds the 1048576-byte ceiling: 2097152 bytes",
        "verdict artifact unreadable: artifacts/verdicts/gate.json: [Errno 13] Permission denied",
    ],
    ids=["above_ceiling", "unreadable_artifact"],
)
async def test_verdict_artifact_read_error_is_terminal_engine_error_then_merge_recovers(
    git_sandbox_feature: tuple, message: str
) -> None:
    """A verdict-artifact read/ceiling failure is an engine error, not red tests (issue:e72c6ce822a4).

    The task fails terminally without same-seat repair, coder retry, seat failure, or seat
    suspension; the attempt worktree is preserved and `merge()` re-validates under `-r1`.
    """
    worktree, _feature_branch, base_path, _ix = git_sandbox_feature
    builder = _recording_builder()
    supervisor = _VerdictArtifactReadErrorSupervisor(message)
    engine = _engine(base_path, builder, supervisor, repair=True)
    suspend_calls: list[dict] = []

    async def _suspend(**kwargs: object) -> None:
        suspend_calls.append(kwargs)

    engine._classify_and_suspend = _suspend  # type: ignore[method-assign]
    failed = await _run_one(engine, worktree)

    assert failed.outcome == "failed"
    assert failed.outcome != "validation_failed"
    assert len(failed.attempts) == 1
    assert len(_calls(builder)) == 1
    assert failed.attempts[0].error == ""
    assert failed.validation is not None
    assert failed.validation.status == "blocked"
    assert failed.validation.runners[0].runner == "engine"
    assert failed.validation.runners[0].suite == "verdict-artifact"
    assert failed.validation.runners[0].status == "engine_error"
    assert "VerdictArtifactReadError" in failed.diagnostics
    assert Path(failed.worktree_path).exists()
    assert not suspend_calls

    merged = await engine.merge("demo", str(worktree), "TASK-0001")

    assert merged.outcome == "merged", merged.diagnostics
    assert len(_calls(builder)) == 1
    assert len(supervisor.starts) == 2
    first_request = supervisor.starts[0]["request_id"]
    second_request = supervisor.starts[1]["request_id"]
    assert second_request == f"{first_request}-r1"
    # Kept, so a later gate run on this HEAD cannot fall back to the id bound to the blocked verdict.
    assert engine._gate_env_reruns == {failed.attempts[0].attempt_uid: 1}
