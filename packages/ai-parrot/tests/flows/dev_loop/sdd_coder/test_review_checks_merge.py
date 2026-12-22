"""The engine's real merge path, not a hand-seeded map, issues the checks a coder review may cite (FEAT-947)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat
from parrot.flows.dev_loop.test_scope.datatypes import Failure, ValidationVerdict
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview, CoderReviewMeasurement
from parrot.memory.dynamics.models import CheckedPattern, MemoryRef
from parrot.memory.episodic.models import MemoryNamespace

from .test_engine_dispatch import _git

# Opt out of the conftest stub that keeps the gate green: these tests need the real gate call.
pytestmark = pytest.mark.task_tier_gate

EXECUTION_ID = "550e0000-0000-4000-8000-000000000947"
CHECK_ID = "validation-artifact"
TASK_ID = "TASK-0001"


class _EvidenceSupervisor:
    """Gate double: one scripted verdict status, carrying engine-owned evidence when it passes."""

    def __init__(self, status: str) -> None:
        """Remember the verdict status this gate returns.

        Args:
            status: ``passed`` or a red status such as ``failed``.
        """
        self.status = status

    def declares_pytest(self, *_args: Any) -> bool:
        """Report no pytest command, so dispatch needs no launcher preflight.

        Returns:
            Always ``False``.
        """
        return False

    async def start(self, **kwargs: Any) -> SimpleNamespace:
        """Accept one gate run.

        Returns:
            A handle the engine passes back to :meth:`wait_verdict`.
        """
        return SimpleNamespace(handle="h1")

    async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> ValidationVerdict:
        """Return the scripted verdict.

        Returns:
            A task-tier verdict; only a passing one carries evidence.
        """
        passed = self.status == "passed"
        failures = () if passed else (Failure("pytest", "tests/test_x.py::test_y", "new_red", "boom"),)
        return ValidationVerdict(
            schema=1,
            status=self.status,
            tier="task",
            runners=(),
            failures=failures,
            evidence=(CHECK_ID,) if passed else (),
        )


def _review(prep: Any, *, check_id: str = CHECK_ID) -> CoderReview:
    """Build a zero-fix review whose claim cites one check for the merged attempt.

    Args:
        prep: The engine-issued native attempt.
        check_id: The check the claim cites as its evidence.

    Returns:
        A review bound to the attempt's task, backend, model and attempt uid.
    """
    claim = CheckedPattern(
        pattern="preserve-coder-evidence",
        ref=MemoryRef(
            namespace=MemoryNamespace(tenant_id="tenant-a", agent_id="agent-a", model_id=prep.model),
            kind="episode",
            memory_id="memory-a",
            content_version="v1",
        ),
        exposure_id=prep.attempt_uid,
        evidence_refs=(check_id,),
    )
    return CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="The engine task-tier gate passed on the merged attempt.",
        checked_patterns=[claim],
    )


async def _merged_attempt(git_sandbox_feature: tuple, noop_probe: Any, status: str) -> tuple[SddCoderEngine, Any, Any]:
    """Run begin_execution → prepare_native → commit → merge under a scripted gate.

    Args:
        git_sandbox_feature: The sandbox feature fixture tuple.
        noop_probe: Roster probe that accepts every seat.
        status: Verdict status the task-tier gate returns.

    Returns:
        The engine, the native attempt and the merge result.
    """
    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    engine._validation_supervisor = _EvidenceSupervisor(status)
    await engine.begin_execution("demo", str(worktree), EXECUTION_ID)
    prep = await engine.prepare_native("demo", str(worktree), TASK_ID, EXECUTION_ID)
    (Path(prep.worktree_path) / "pkg" / "t1.py").write_text(f"# {TASK_ID}\n")
    await _git("add", "-A", cwd=prep.worktree_path)
    await _git("commit", "-m", f"impl {TASK_ID}", cwd=prep.worktree_path)
    result = await engine.merge("demo", str(worktree), TASK_ID, EXECUTION_ID)
    return engine, prep, result


def _measurements(worktree: Path) -> list[CoderReviewMeasurement]:
    """Return every review measurement the feature's coder store recorded.

    Args:
        worktree: The sandbox feature worktree.

    Returns:
        The recorded measurements, oldest first.
    """
    store = CoderFeedbackStore.from_root(worktree)
    return [
        CoderReviewMeasurement.model_validate_json(event.payload["fact"])
        for event, _offset in store.log.iter_events()
        if "fact" in event.payload
    ]


async def test_merge_records_review_checks_for_verified_claim(git_sandbox_feature: tuple, noop_probe: Any) -> None:
    """A passing gate on the real merge path issues the check that a review claim may cite."""
    worktree = git_sandbox_feature[0]
    engine, prep, result = await _merged_attempt(git_sandbox_feature, noop_probe, "passed")
    assert result.outcome == "merged", result.diagnostics

    receipt = await engine.record_review("demo", str(worktree), _review(prep), EXECUTION_ID)

    assert receipt.review_ref is not None
    measurements = _measurements(Path(worktree))
    assert [m.passed_check_ids for m in measurements] == [(CHECK_ID,)]
    with pytest.raises(CoderFailure, match="engine-owned passed check"):
        await engine.record_review("demo", str(worktree), _review(prep, check_id="unrelated"), EXECUTION_ID)


async def test_red_gate_leaves_no_review_checks(git_sandbox_feature: tuple, noop_probe: Any) -> None:
    """A red gate issues no checks, so the same claim fails closed."""
    worktree = git_sandbox_feature[0]
    engine, prep, result = await _merged_attempt(git_sandbox_feature, noop_probe, "failed")
    assert result.outcome == "validation_failed", result.diagnostics

    with pytest.raises(CoderFailure, match="validation receipt"):
        await engine.record_review("demo", str(worktree), _review(prep), EXECUTION_ID)
    assert _measurements(Path(worktree)) == []
