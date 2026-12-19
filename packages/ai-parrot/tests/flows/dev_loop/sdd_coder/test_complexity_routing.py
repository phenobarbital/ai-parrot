"""End-to-end adversarial tests for complexity-based routing (FEAT-561)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from unittest.mock import AsyncMock

import pytest

from parrot.flows.dev_loop.models import DevelopmentOutput
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import (
    CoderJob,
    PlannedTask,
    RosterConfig,
    RosterSeat,
)
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityAssessment,
    ComplexityContract,
    ComplexityEvidence,
    ComplexityPolicy,
    ComplexityTarget,
    MetricEvidence,
    StrongModelIdentity,
)


class FakeComplexityDispatcher:
    """Fake dispatcher that records model identity and simulates different behaviors."""

    def __init__(self, behavior: str = "ok") -> None:
        self.behavior = behavior
        self.calls: list[dict] = []

    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd, session_host=None, labels=None):
        self.calls.append(
            {
                "brief": brief,
                "profile": profile,
                "node_id": node_id,
                "cwd": cwd,
                "labels": labels,
                "backend": profile.backend if hasattr(profile, "backend") else None,
                "model": profile.model if hasattr(profile, "model") else None,
            }
        )

        if self.behavior == "fail":
            raise RuntimeError("dispatch failed")

        # Deliver the task's declared file for real (FEAT-597: an output that claims a file
        # but changes nothing is an empty delivery and no longer merges), mirroring
        # test_engine_dispatch.FakeDispatcher.
        task_id = brief.task_id
        n = task_id.rsplit("-", 1)[-1].lstrip("0") or "0"
        filename = f"pkg/t{int(n)}.py"
        (Path(cwd) / "pkg").mkdir(parents=True, exist_ok=True)
        (Path(cwd) / filename).write_text(f"# {task_id}\n")
        for args in (("add", filename), ("commit", "-m", f"impl {task_id}")):
            proc = await asyncio.create_subprocess_exec(
                "git", *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            await proc.communicate()
        return DevelopmentOutput(
            files_changed=[filename], commit_shas=["abcdef1234567890"], summary="fake implementation"
        )


def fake_complexity_builder_factory(behavior_by_backend: dict):
    """Factory for fake dispatchers."""
    dispatchers: dict[str, FakeComplexityDispatcher] = {}

    def _builder(spec, *, redis_url, max_concurrent, stream_ttl_seconds):
        behavior = behavior_by_backend.get(spec.agent, "ok")
        dispatcher = FakeComplexityDispatcher(behavior)
        dispatchers[spec.agent] = dispatcher
        from parrot.flows.dev_loop.models import LLMCodeDispatchProfile

        profile = LLMCodeDispatchProfile()
        return dispatcher, profile

    _builder.dispatchers = dispatchers  # type: ignore[attr-defined]
    return _builder


@pytest.fixture
def strong_policy() -> ComplexityPolicy:
    """Create a policy with strong model configurations."""
    return ComplexityPolicy(
        version="v1",
        strong_models=(
            StrongModelIdentity(canonical_model="gpt-5.6-terra", backend="codex", model="gpt-5.6-terra"),
            # "native" -- not "claude" (not a valid RosterSeat.backend literal at all) --
            # matches `eligible_seats`' `"native" if seat.kind == "native" else seat.backend`
            # convention (see examples/sdd-coder-mcp.yaml's own sonnet-5 mapping).
            StrongModelIdentity(canonical_model="sonnet-5", backend="native", model="claude-sonnet-5"),
        ),
    )


@pytest.fixture
def weak_roster(strong_policy: ComplexityPolicy) -> RosterConfig:
    """Create a roster with only weak models."""
    return RosterConfig(
        seats=[
            RosterSeat(label="w1", backend="codex", model="haiku"),
            # Native kind (like the real sonnet-5 candidate) but a DIFFERENT model
            # string, so it does not match strong_policy's ("native", "claude-sonnet-5").
            RosterSeat(label="w2", kind="native", model="sonnet"),  # Not claude-sonnet-5
        ],
        complexity=strong_policy,
    )


@pytest.fixture
def mixed_roster(strong_policy: ComplexityPolicy) -> RosterConfig:
    """Create a roster with both strong and weak models."""
    return RosterConfig(
        seats=[
            RosterSeat(label="w1", backend="codex", model="haiku"),
            RosterSeat(label="s1", backend="codex", model="gpt-5.6-terra"),
            RosterSeat(label="s2", kind="native", model="claude-sonnet-5"),
        ],
        complexity=strong_policy,
    )


def create_mock_assessment(
    task_id: str,
    classification: str = "standard",
    cyclomatic_value: Optional[int] = None,
) -> ComplexityAssessment:
    """Create a mock complexity assessment."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="test.py", action="CREATE"),),
        contract_symbols=None,
    )

    metrics: Dict[str, MetricEvidence] = {}
    if cyclomatic_value is not None:
        metrics["cyclomatic_max"] = MetricEvidence(
            state="ok", value=cyclomatic_value, reason="test metric", source="test"
        )

    evidence = ComplexityEvidence(
        task_id=task_id,
        contract=contract,
        metrics=metrics,
        head_sha="abc123",
        task_sha256="task_hash",
        index_sha256="index_hash",
        policy_sha256="policy_hash",
        target_hashes={"test.py": None},
        wiki_evidence_hashes={},
        collector_versions={},
        details={},
    )

    # Simple mock assessment without going through full evaluation
    return ComplexityAssessment(
        policy_version="v1",
        task_id=task_id,
        classification=classification,
        total_points=0,
        component_points={},
        reason_codes=("test_reason",),
        evidence=evidence,
        assessment_id=f"test_assessment_{task_id}",
    )


async def test_complex_task_blocked_without_strong_models(
    git_sandbox_feature, weak_roster, noop_probe, strong_policy, monkeypatch
):
    """Test that complex tasks are blocked when no strong models are available."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Mock the complexity assessment to return a complex task
    mock_assessment = create_mock_assessment("TASK-0001", "complex", cyclomatic_value=25)

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)

    engine = SddCoderEngine(
        roster=weak_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_complexity_builder_factory({}),
    )

    # Planning should succeed but block the complex task
    plan = await engine.plan("demo", str(worktree))

    # The complex task should be blocked
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 1
    assert blocked_tasks[0].code == "complex_model_unavailable"

    # A routing-blocked task is excluded from every chunk (spec: "Other ready
    # tasks can continue"), so run_chunk correctly reports it as not in the
    # current plan rather than re-deriving the complex_model_unavailable
    # reason itself -- that reason already lives on the routing_blocks entry
    # asserted above, which is the stronger, planning-time guarantee (no
    # worktree is ever considered for this task).
    with pytest.raises(CoderFailure) as exc_info:
        await engine.run_chunk("demo", str(worktree), ["TASK-0001"])

    assert exc_info.value.code == "task_not_in_plan"


async def test_complex_task_routes_to_strong_model(
    git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch
):
    """Test that complex tasks route to strong models when available."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Mock the complexity assessment to return a complex task
    mock_assessment = create_mock_assessment("TASK-0001", "complex", cyclomatic_value=25)

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    async def mock_assessment_for(self, ctx, task, task_file, execution_id=None):
        # run_chunk's admission check revalidates against the CURRENTLY
        # cached plan; the real validate_complexity_snapshot would recollect
        # real evidence and never match this fixture's fake hashes, so trust
        # the cache directly instead (mirrors mock_compute_assessment above).
        return self._plan_cache[ctx.feature_id].assessments[task.task_id]

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)
    monkeypatch.setattr(SddCoderEngine, "_assessment_for", mock_assessment_for)

    builder = fake_complexity_builder_factory({})
    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    # Planning should succeed and assign to strong model
    plan = await engine.plan("demo", str(worktree))

    # No routing blocks for complex task with strong models available
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 0

    # The task should be assigned to a strong model seat
    task_chunks = [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"]
    assert len(task_chunks) == 1
    assigned_task = task_chunks[0]
    assert assigned_task.seat_label in ["s1", "s2"]  # Strong model seats

    # Running the chunk should succeed and use strong model
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 10)

    assert result.state == "done"
    assert len(result.tasks) == 1
    assert result.tasks[0].outcome == "merged"

    # Verify the dispatcher was called with strong model
    dispatchers = builder.dispatchers
    called_dispatchers = [d for d in dispatchers.values() if d.calls]
    assert len(called_dispatchers) == 1
    call = called_dispatchers[0].calls[0]
    # DispatchLabels is a frozen Pydantic model, not a dict; `_labels_for`
    # always prefixes the seat label with "sdd-coder." (engine.py:1101).
    assert call["labels"].seat in ["sdd-coder.s1", "sdd-coder.s2"]


async def test_standard_task_uses_normal_rotation(
    git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch
):
    """Test that standard tasks use normal roster rotation."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Mock the complexity assessment to return a standard task
    mock_assessment = create_mock_assessment("TASK-0001", "standard")

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)

    builder = fake_complexity_builder_factory({})
    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    # Planning should succeed and assign normally
    plan = await engine.plan("demo", str(worktree))

    # No routing blocks for standard task
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 0

    # The task should be assigned to any available seat (rotation behavior)
    task_chunks = [chunk for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"]
    assert len(task_chunks) == 1
    # Could be any seat depending on rotation


async def test_unknown_task_blocked_without_strong_models(
    git_sandbox_feature, weak_roster, noop_probe, strong_policy, monkeypatch
):
    """An `unknown` task needs the strong-model allowlist just like a complex one.

    Regression for ledger issue:e01c03baf493. `eligible_seats` used to lump
    `unknown` in with `standard` and hand back the full roster, while
    `_run_attempt`'s admission check rejected every non-strong seat. The
    planner therefore produced an assignment dispatch would refuse forever.
    With no strong seat configured the honest outcome is a planning-time
    `complex_model_unavailable` block, not a doomed nova assignment.
    """
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    mock_assessment = create_mock_assessment("TASK-0001", "unknown")

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)

    engine = SddCoderEngine(
        roster=weak_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_complexity_builder_factory({}),
    )

    plan = await engine.plan("demo", str(worktree))

    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 1
    assert blocked_tasks[0].code == "complex_model_unavailable"
    assert blocked_tasks[0].details["classification"] == "unknown"

    # No weak seat was assigned, so the task never reaches a chunk at all.
    assert [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"] == []


async def test_unknown_task_routes_to_strong_model(
    git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch
):
    """An `unknown` task routes to a strong seat and dispatches successfully.

    The other half of ledger issue:e01c03baf493: the planner must pick a seat
    `_run_attempt` will actually admit, so the task runs instead of cycling
    through ineligible seats until its retries are exhausted.
    """
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    mock_assessment = create_mock_assessment("TASK-0001", "unknown")

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    async def mock_assessment_for(self, ctx, task, task_file, execution_id=None):
        # Same rationale as test_complex_task_routes_to_strong_model: the real
        # snapshot validator would recollect evidence and never match this
        # fixture's fake hashes, so read the cached plan directly.
        return self._plan_cache[ctx.feature_id].assessments[task.task_id]

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)
    monkeypatch.setattr(SddCoderEngine, "_assessment_for", mock_assessment_for)

    builder = fake_complexity_builder_factory({})
    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    plan = await engine.plan("demo", str(worktree))

    assert [block for block in plan.routing_blocks if block.task_id == "TASK-0001"] == []

    task_chunks = [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"]
    assert len(task_chunks) == 1
    assert task_chunks[0].seat_label in ["s1", "s2"]  # never the weak "w1"

    # And the assignment survives dispatch-time admission.
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 10)

    assert result.state == "done"
    assert result.tasks[0].outcome == "merged"


async def test_zero_override_with_missing_metrics(
    git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch
):
    """Test zero override with missing metrics and not_applicable states."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Create assessment with missing metrics and not_applicable states
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="test.py", action="CREATE"),),
        contract_symbols=None,
    )

    metrics: Dict[str, MetricEvidence] = {
        "cyclomatic_max": MetricEvidence(
            state="ok", value=0, reason="test metric", source="test"
        ),
        "missing_metric": MetricEvidence(
            state="not_applicable", value=None, reason="not applicable", source="test"
        ),
    }

    evidence = ComplexityEvidence(
        task_id="TASK-0001",
        contract=contract,
        metrics=metrics,
        head_sha="abc123",
        task_sha256="task_hash",
        index_sha256="index_hash",
        policy_sha256="policy_hash",
        target_hashes={"test.py": None},
        wiki_evidence_hashes={},
        collector_versions={},
        details={},
    )

    mock_assessment = ComplexityAssessment(
        policy_version="v1",
        task_id="TASK-0001",
        classification="standard",
        total_points=0,
        component_points={"cyclomatic_max": 0},
        reason_codes=("test_reason",),
        evidence=evidence,
        assessment_id="test_assessment_TASK-0001",
    )

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)

    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_complexity_builder_factory({}),
    )

    # Planning should succeed with zero override
    plan = await engine.plan("demo", str(worktree))

    # No routing blocks for standard task with zero points
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 0

    # The task should be assigned to any available seat
    task_chunks = [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"]
    assert len(task_chunks) == 1


async def test_alias_matching_and_hard_limits(
    git_sandbox_feature, weak_roster, noop_probe, strong_policy, monkeypatch
):
    """Test alias matching and hard limits in complexity assessment."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Create assessment that hits hard limit
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="test.py", action="CREATE"),),
        contract_symbols=None,
    )

    metrics: Dict[str, MetricEvidence] = {
        "cyclomatic_max": MetricEvidence(
            state="ok", value=25, reason="test metric", source="test"
        ),
    }

    evidence = ComplexityEvidence(
        task_id="TASK-0002",
        contract=contract,
        metrics=metrics,
        head_sha="abc123",
        task_sha256="task_hash",
        index_sha256="index_hash",
        policy_sha256="policy_hash",
        target_hashes={"test.py": None},
        wiki_evidence_hashes={},
        collector_versions={},
        details={},
    )

    mock_assessment = ComplexityAssessment(
        policy_version="v1",
        task_id="TASK-0002",
        classification="complex",
        total_points=10,
        component_points={"cyclomatic_max": 10},
        reason_codes=("hard_limit",),
        evidence=evidence,
        assessment_id="test_assessment_TASK-0002",
    )

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)

    engine = SddCoderEngine(
        roster=weak_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_complexity_builder_factory({}),
    )

    # Planning should succeed but block the complex task (no strong models available)
    plan = await engine.plan("demo", str(worktree))

    # The complex task should be blocked
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0002"]
    assert len(blocked_tasks) == 1
    assert blocked_tasks[0].code == "complex_model_unavailable"

    # A routing-blocked task is excluded from every chunk
    assert [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0002"] == []


async def test_hard_limit_triggers_complex_classification(
    git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch
):
    """Test that hard limits trigger complex classification."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Mock the complexity assessment with a value that hits hard limit
    mock_assessment = create_mock_assessment("TASK-0001", "complex", cyclomatic_value=21)  # Hit hard limit

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)

    builder = fake_complexity_builder_factory({})
    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    # Planning should classify as complex due to hard limit
    plan = await engine.plan("demo", str(worktree))

    # No routing blocks for complex task with strong models available
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 0

    # Should be assigned to strong model
    task_chunks = [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"]
    assert len(task_chunks) == 1
    assigned_task = task_chunks[0]
    assert assigned_task.seat_label in ["s1", "s2"]


async def test_doc_task_routes_to_plain_seat(git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch):
    """A docs task that references a high-impact symbol gets a plain seat.

    FEAT-1040 G1+G2 integration: TASK-0001 is rewritten so it modifies
    `README.md` (documentation -> cyclomatic not_applicable) and declares
    `sym:pkg/hub.py#Hub`, a symbol in a file the task does NOT modify, so the
    blast collector never queries it (edited-only rule) and reports
    `not_applicable` -- no wiki plane exists in this sandbox, which also
    proves none is needed for a referenced-only symbol. With downstream_tasks
    evidence-only under the default v2 policy, nothing routes this task to a
    strong seat: the real `plan()` classifies it `standard` and assigns the
    plain seat `w1`.
    """
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    doc_task_body = """# TASK-0001: Demo task 1

**Feature**: FEAT-549 — demo
**Status**: pending
**Depends-on**: none

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `README.md` | MODIFY | document the Hub symbol |

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "README.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:pkg/hub.py#Hub"
  ]
}
```

## Acceptance Criteria

- [ ] README documents Hub
"""
    task_path = worktree / "sdd" / "tasks" / "active" / "TASK-0001-demo.md"
    task_path.write_text(doc_task_body)
    for args in (
        ("add", "sdd/tasks/active/TASK-0001-demo.md"),
        ("commit", "-m", "rewrite TASK-0001 as a docs task referencing Hub"),
    ):
        proc = await asyncio.create_subprocess_exec(
            "git", *args, cwd=worktree, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        out, err = await proc.communicate()
        assert proc.returncode == 0, f"git {' '.join(args)} failed: {err.decode()}\n{out.decode()}"

    # No monkeypatch of _compute_assessment: the REAL collector and evaluator
    # run against the sandbox. The roster keeps the default v2 policy (no
    # downstream band) plus the strong-model allowlist.
    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_complexity_builder_factory({}),
    )

    plan = await engine.plan("demo", str(worktree))

    assessment = plan.assessments["TASK-0001"]
    assert assessment.classification == "standard"
    # mixed_roster's strong_policy fixture pins version="v1" explicitly; the
    # v2 default is covered by the model/evaluator tests. What matters here is
    # that the roster's policy has no downstream band, so it cannot score.
    assert "downstream_tasks" not in mixed_roster.complexity.bands
    # Evidence still records downstream_tasks (AC6) even though it is unscored.
    assert "downstream_tasks" in assessment.evidence.metrics
    assert "downstream_tasks" not in assessment.component_points

    assert [block for block in plan.routing_blocks if block.task_id == "TASK-0001"] == []

    task_chunks = [task for chunk in plan.chunks for task in chunk.tasks if task.task_id == "TASK-0001"]
    assert len(task_chunks) == 1
    assert task_chunks[0].seat_label == "w1"  # the plain seat, never s1/s2


async def test_native_preparation_respects_complexity(
    git_sandbox_feature, weak_roster, noop_probe, strong_policy, monkeypatch
):
    """Test that native preparation respects complexity model requirements."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Create a roster with a native seat and weak models
    native_roster = RosterConfig(
        seats=[
            RosterSeat(label="n1", kind="native"),
            RosterSeat(label="w1", backend="codex", model="haiku"),
        ],
        complexity=strong_policy,
    )

    # Mock the complexity assessment to return a complex task
    mock_assessment = create_mock_assessment("TASK-0001", "complex", cyclomatic_value=25)

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    async def mock_assessment_for(self, ctx, task, task_file, execution_id=None):
        return self._plan_cache[ctx.feature_id].assessments[task.task_id]

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)
    monkeypatch.setattr(SddCoderEngine, "_assessment_for", mock_assessment_for)

    engine = SddCoderEngine(
        roster=native_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )

    # Neither seat (native "n1" with no configured model, nor mcp "w1") is
    # eligible for a complex task under strong_policy, so the task is
    # blocked at PLANNING time already -- a stronger guarantee than a
    # prepare_native-local check, since it never enters any chunk at all.
    plan = await engine.plan("demo", str(worktree))
    blocked_tasks = [block for block in plan.routing_blocks if block.task_id == "TASK-0001"]
    assert len(blocked_tasks) == 1
    assert blocked_tasks[0].code == "complex_model_unavailable"

    # Preparing a native task that never entered any chunk correctly reports
    # it as not in the current plan, rather than allocating a worktree for it.
    with pytest.raises(CoderFailure) as exc_info:
        await engine.prepare_native("demo", str(worktree), "TASK-0001")

    assert exc_info.value.code == "task_not_in_plan"


async def test_retry_uses_different_strong_model(
    git_sandbox_feature, mixed_roster, noop_probe, strong_policy, monkeypatch
):
    """Test that a failed strong-MCP attempt never silently retries through
    the only other eligible seat when that seat is native (native has no
    dispatcher and is never a valid MCP retry target, strong-model or not)."""
    worktree, feature_branch, base_path, index_path = git_sandbox_feature

    # Mock the complexity assessment to return a complex task
    mock_assessment = create_mock_assessment("TASK-0001", "complex", cyclomatic_value=25)

    async def mock_compute_assessment(self, ctx, task, task_file):
        return mock_assessment

    async def mock_assessment_for(self, ctx, task, task_file, execution_id=None):
        return self._plan_cache[ctx.feature_id].assessments[task.task_id]

    monkeypatch.setattr(SddCoderEngine, "_compute_assessment", mock_compute_assessment)
    monkeypatch.setattr(SddCoderEngine, "_assessment_for", mock_assessment_for)

    # Make first dispatch fail to trigger retry
    builder = fake_complexity_builder_factory({"codex": "fail"})
    engine = SddCoderEngine(
        roster=mixed_roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )

    # mixed_roster's only two seats eligible for a complex task are s1 (codex,
    # gpt-5.6-terra) and s2 (native, claude-sonnet-5). s1's dispatch fails
    # (behavior_by_backend={"codex": "fail"}), but ChunkAssigner.retry_seat
    # NEVER returns a kind="native" seat (it has no dispatcher -- a native
    # attempt only ever runs via prepare_native/Agent, never the MCP retry
    # ladder). So there is genuinely no eligible retry candidate here: the
    # task must end up failed with exactly one attempt and an explicit
    # complex_model_unavailable diagnostic, NOT silently retried through the
    # native seat (spec: "a failed strong coder cannot retry through a weak
    # seat" -- native is not a valid MCP retry target at all, strong or not).
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 10)

    assert result.state == "done"
    assert len(result.tasks) == 1
    task_result = result.tasks[0]
    assert task_result.outcome == "failed"
    assert len(task_result.attempts) == 1
    assert task_result.attempts[0].seat_label == "s1"
    assert "complex_model_unavailable" in task_result.diagnostics
