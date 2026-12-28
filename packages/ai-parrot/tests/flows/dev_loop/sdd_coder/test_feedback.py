"""Persistent correction feedback and dispatch regression coverage."""

from pathlib import Path
from datetime import datetime, timedelta, timezone
import asyncio
import hashlib
import json
import logging
import uuid
import warnings
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot.flows.dev_loop.sdd_coder.engine import (
    CoderFailure,
    SddCoderEngine,
    _UtilityFallback,
    _price_utility_exposure,
)
from parrot.flows.dev_loop.sdd_coder.evidence import EvidenceConflictError
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat
from parrot.flows.dev_loop.sdd_coder.optimization_models import ReviewArtifact
from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe
from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow, feature_file_name, read_attempt_usage
from parrot.knowledge.wiki.ledger.coder_feedback import (
    UTILITY_CANDIDATE_CATEGORY,
    CoderFeedback,
    CoderFeedbackStore,
    UTILITY_CALL_CATEGORY,
    UtilityCall,
    UtilityCallError,
    UtilityCallStart,
    UtilityCandidate,
    UtilityCandidateError,
    UtilityReservation,
)
from parrot.knowledge.wiki.ledger.events import LedgerEvent
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview, CoderReviewMeasurement, CoderReviewStore
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
from parrot.knowledge.wiki.store import estimate_tokens
from parrot.observability.cost.calculator import CostCalculator
from parrot.flows.dev_loop.sdd_coder.utility_baseline import UtilityBaseline, UtilityUsageRow

from .conftest import FEATURE_BRANCH, _run_git
from .test_engine_dispatch import fake_builder_factory


def feedback(**overrides: object) -> CoderFeedback:
    """Build a confirmed defect with a reusable regression check."""
    data = dict(
        task_id="TASK-0001",
        attempt_uid="attempt-1",
        backend="nova",
        model="qwen",
        source="code_review",
        pattern="fail-open-authorization",
        files=["pkg/t1.py"],
        defect="Exception handler allowed access when authorization failed.",
        evidence="commit abc123, pkg/t1.py:authorize; failing exception-path test.",
        correction="Reject the operation when authorization cannot be verified.",
        verification="pytest test_auth.py::test_lookup_failure_denies: passed after fix.",
    )
    data.update(overrides)
    return CoderFeedback(**data)


@pytest.fixture
def store(tmp_path: Path) -> CoderFeedbackStore:
    """Use an isolated durable ledger without external services."""
    return CoderFeedbackStore(LedgerLog(str(tmp_path / "events.jsonl")))


def test_feedback_accepts_brief_task_ids_only_in_the_known_shapes() -> None:
    """A brief task (``HOTFIX-<key>-<n>``) can carry feedback like a ``TASK-<n>``; other ids still fail."""
    assert feedback(task_id="HOTFIX-tool-source-documents-3").task_id == "HOTFIX-tool-source-documents-3"
    for bad in ("HOTFIX-3", "hotfix-x-3", "TASK-x", "FEAT-559", ""):
        with pytest.raises(ValidationError):
            feedback(task_id=bad)


async def test_replay_deduplicates_occurrences_and_isolates_models(store: CoderFeedbackStore) -> None:
    """Repeated recording is one occurrence; another attempt is reinforcement."""
    first = feedback()
    receipt = await store.record(first)
    await store.record(first)
    await store.record(feedback(attempt_uid="attempt-2"))
    await store.record(feedback(model="mistral", defect="Mistral-only defect"))
    restarted = CoderFeedbackStore(LedgerLog(store.log.path))
    context = await restarted.context("nova", "qwen", ["pkg/new.py"])
    assert "confirmed deliveries: 2" in context
    assert "Required correction: Reject" in context
    assert "Verification: pytest" in context
    assert "Mistral-only" not in context
    assert receipt.feedback_id == first.feedback_id()
    assert await restarted.context("codex", "qwen", ["pkg/t1.py"]) == ""


async def test_scope_ranking_budget_and_issue_closure(store: CoderFeedbackStore) -> None:
    """Closed work cannot erase a lesson; output never exceeds its estimated budget."""
    await store.record(feedback(pattern="unrelated", files=["other/a.py"]))
    await store.record(feedback(pattern="exact"))
    await store.record(feedback(pattern="component", files=["pkg/t2.py"]))
    store.log.append(LedgerEvent(kind="issue.closed", subject="issue:abc", actor="test", payload={"reason": "fixed"}))
    context = await store.context("nova", "qwen", ["pkg/t1.py"], max_tokens=1800)
    assert context.index("] exact;") < context.index("] component;") < context.index("] unrelated;")
    for budget in (0, 1, 50, 300, 700, 1800):
        assert estimate_tokens(await store.context("nova", "qwen", ["pkg/t1.py"], budget)) <= budget


@pytest.mark.parametrize("files", [["../a.py"], ["/tmp/a.py"], ["pkg/../a.py"], ["pkg//a.py"], ["."]])
def test_feedback_rejects_invalid_scope(files: list[str]) -> None:
    """Scope must be normalized and relative to the repository."""
    with pytest.raises(ValidationError):
        feedback(files=files)


async def test_oversize_is_explicit_and_does_not_append(store: CoderFeedbackStore) -> None:
    """Unicode and JSON escaping can exceed the ledger's byte cap even with short fields."""
    with pytest.raises(ValueError, match="4 KiB"):
        await store.record(feedback(defect="漢" * 600, evidence="漢" * 600, correction="漢" * 600))
    assert list(store.log.iter_events()) == []


async def test_default_policy_dispatch_emits_no_age_deprecation(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """A dispatch under the default FeedbackConfig retrieves feedback without the max_age_days warning."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        prepared = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    assert prepared.model  # a seat model, so the feedback store was actually queried
    assert not [warning for warning in caught if "max_age_days" in str(warning.message)]


async def test_native_handoff_records_then_recalls_verified_correction(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """A new native dispatch gets feedback saved from the previous prepared attempt."""
    worktree, _branch, base_path, index_path = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    first = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    assert first.coder_feedback == ""
    correction = feedback(attempt_uid=first.attempt_uid, backend="native", model=first.model)
    receipt = await engine.record_feedback("demo", str(worktree), correction)
    index = json.loads(index_path.read_text())
    index["tasks"][0]["status"] = "done"
    index_path.write_text(json.dumps(index))
    await engine.plan("demo", str(worktree))
    second = await engine.prepare_native("demo", str(worktree), "TASK-0002")
    assert first.attempt_uid != second.attempt_uid
    assert receipt.feedback_id in second.coder_feedback
    assert "You previously delivered:" in second.coder_feedback
    with pytest.raises(CoderFailure, match="feedback must match"):
        await engine.record_feedback("demo", str(worktree), correction.model_copy(update={"model": "qwen"}))


async def test_mcp_retry_refreshes_feedback_for_each_model(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch, store: CoderFeedbackStore
) -> None:
    """Both dispatch briefs carry their own model's history, refreshed at attempt time."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    await store.record(feedback())
    builder = fake_builder_factory({"nova": "fail"})
    engine = SddCoderEngine(
        roster=RosterConfig(
            seats=[
                RosterSeat(label="q", backend="nova", model="qwen"),
                RosterSeat(label="m", backend="codex", model="mistral"),
            ]
        ),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=builder,
    )
    monkeypatch.setattr(CoderFeedbackStore, "from_root", lambda root: store)
    original = store.context

    async def retrieve(backend: str, model: str, files: list[str], max_tokens: int, max_age_days: int) -> str:
        """Simulate feedback becoming available between attempts."""
        result = await original(backend, model, files, max_tokens, max_age_days)
        if model == "qwen":
            await store.record(feedback(backend="codex", model="mistral", defect="Mistral previous attribute bug"))
        return result

    monkeypatch.setattr(store, "context", retrieve)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 10)
    assert result.tasks[0].outcome == "merged"
    assert len(result.tasks[0].attempts) == 2
    briefs = [call["brief"] for dispatcher in builder.dispatchers.values() for call in dispatcher.calls]
    assert len(briefs) == 2
    assert "Exception handler allowed" in briefs[0].coder_feedback
    assert "Mistral previous attribute bug" in briefs[1].coder_feedback
    assert "Exception handler allowed" not in briefs[1].coder_feedback
    rec = result.tasks[0].attempts[-1]
    receipt = await engine.record_feedback(
        "demo", str(worktree), feedback(backend=rec.backend, model=rec.model, attempt_uid=rec.attempt_uid)
    )
    assert receipt.feedback_id.startswith("coder-feedback:")


async def test_feedback_outage_is_visible_without_breaking_dispatch(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unavailable ledger is distinguishable from a clean model history."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    monkeypatch.setattr(CoderFeedbackStore, "context", AsyncMock(side_effect=OSError("ledger unavailable")))
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    assert "Feedback unavailable:" in prep.coder_feedback


@pytest.mark.parametrize("overrides", [{"source": "lint"}, {"lesson_scope": "repo"}])
def test_lint_and_repo_lessons_are_not_model_feedback(overrides: dict) -> None:
    """Only reviewer-confirmed model lessons enter this plane."""
    with pytest.raises(ValidationError):
        feedback(**overrides)


async def test_expired_patterns_do_not_return_until_a_new_occurrence(store: CoderFeedbackStore) -> None:
    """Expiry removes injected context, not durable evidence or future recurrence."""
    await store.record(feedback())
    event, _ = next(store.log.iter_events())
    aged_log = LedgerLog(store.log.path + ".aged")
    aged_log.append(event.model_copy(update={"ts": (datetime.now(timezone.utc) - timedelta(days=91)).isoformat()}))
    aged = CoderFeedbackStore(aged_log)
    assert await aged.context("nova", "qwen", ["pkg/t1.py"]) == ""
    # Re-recording the same delivery must not reset the expiry clock.
    await aged.record(feedback())
    assert await aged.context("nova", "qwen", ["pkg/t1.py"]) == ""
    await aged.record(feedback(attempt_uid="new-occurrence"))
    assert "fail-open-authorization" in await aged.context("nova", "qwen", ["pkg/t1.py"])


async def test_review_metrics_include_clean_deliveries_and_deduplicate_commits(store: CoderFeedbackStore) -> None:
    """One fix in two tasks is 0.5 commits/task; missing cohorts are not zero."""
    reviews = CoderReviewStore(store.log)
    base = dict(
        task_id="TASK-0001",
        attempt_uid="a",
        backend="nova",
        model="qwen",
        fix_commits=["a" * 40, "a" * 40],
        review_evidence="review R1 completed",
        exposure="without_feedback",
        feedback_tokens=0,
    )
    review = CoderReviewMeasurement(**base)
    await reviews.record(review)
    await reviews.record(review)
    await reviews.record(review.model_copy(update={"task_id": "TASK-0002", "attempt_uid": "b", "fix_commits": []}))
    await reviews.record(
        review.model_copy(
            update={
                "task_id": "TASK-0003",
                "attempt_uid": "c",
                "fix_commits": [],
                "exposure": "with_feedback",
                "feedback_tokens": 400,
            }
        )
    )
    report = await CoderReviewStore(LedgerLog(store.log.path)).report()
    before = next(row for row in report.rows if row.exposure == "without_feedback")
    after = next(row for row in report.rows if row.exposure == "with_feedback")
    assert before.reviewed_tasks == before.reviewed_attempts == 2
    assert before.correction_commits_per_task == 0.5
    assert before.task_correction_commits == {"TASK-0001": 1, "TASK-0002": 0}
    assert after.correction_commits_per_task == 0
    assert after.mean_feedback_tokens == 400
    assert len(report.rows) == 2


async def test_review_commit_validation_and_zero_fix_baseline(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """Engine checks git review-fix provenance and records clean baseline deliveries."""
    from .conftest import _run_git
    from .test_engine_dispatch import _git

    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Review completed, pytest passed",
    )
    await engine.record_review("demo", str(worktree), review)
    report = await engine.feedback_report("demo", str(worktree))
    assert report.rows[0].exposure == "without_feedback"
    assert report.rows[0].correction_commits == 0
    await _run_git("commit", "--allow-empty", "-m", "style(demo): engine lint", cwd=worktree)
    _, sha, _ = await _git("rev-parse", "HEAD", cwd=str(worktree))
    with pytest.raises(CoderFailure, match="review fixes commit"):
        await engine.record_review("demo", str(worktree), review.model_copy(update={"fix_commits": [sha.strip()]}))
    await _run_git("commit", "--allow-empty", "-m", "fix(demo): TASK-0001 review fixes", cwd=worktree)
    _, sha, _ = await _git("rev-parse", "HEAD", cwd=str(worktree))
    await engine.record_review("demo", str(worktree), review.model_copy(update={"fix_commits": [sha.strip()]}))
    report = await engine.feedback_report("demo", str(worktree))
    assert report.rows[0].reviewed_tasks == 1
    assert report.rows[0].correction_commits == 1


async def test_record_review_publishes_review_artifact(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """A review with execution identity publishes a resolvable content-addressed artifact."""
    from .test_engine_dispatch import _git

    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    execution_id = "550e0000-0000-4000-8000-000000000072"
    await engine.begin_execution("demo", str(worktree), execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Semantic review completed; task validation passed.",
    )

    receipt = await engine.record_review("demo", str(worktree), review, execution_id)

    assert receipt.review_ref is not None
    assert engine._evidence_store is not None
    artifact_path = engine._evidence_store.root / receipt.review_ref.relative_path
    encoded = artifact_path.read_bytes()
    assert receipt.review_ref.sha256 == hashlib.sha256(encoded).hexdigest()
    assert receipt.review_ref.size_bytes == len(encoded)
    artifact = ReviewArtifact.model_validate_json(encoded)
    _rc, head_sha, _error = await _git("rev-parse", "HEAD", cwd=str(worktree))
    assert artifact.kind == "task_review"
    assert artifact.source == "coder_review"
    assert artifact.task_id == prep.task_id
    assert artifact.execution_id == execution_id
    assert artifact.head_sha == head_sha.strip()
    assert artifact.feature_slug == "demo"


async def test_restart_authenticates_native_review_and_feedback(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """Durable attribution survives restart and does not bind review to the delivery execution."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    delivery = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    delivery_execution = "550e0000-0000-4000-8000-000000000076"
    await delivery.begin_execution("demo", str(worktree), delivery_execution)
    prep = await delivery.prepare_native("demo", str(worktree), "TASK-0001", delivery_execution)

    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    reviewing_execution = "550e0000-0000-4000-8000-000000000077"
    await restarted.begin_execution("demo", str(worktree), reviewing_execution)
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Fresh-engine review passed without redispatch.",
    )
    review_receipt = await restarted.record_review("demo", str(worktree), review, reviewing_execution)
    assert review_receipt.review_ref is not None

    correction = feedback(attempt_uid=prep.attempt_uid, backend="native", model=prep.model)
    feedback_receipt = await restarted.record_feedback(
        "demo", str(worktree), correction, execution_id=reviewing_execution
    )
    assert feedback_receipt.feedback_id.startswith("coder-feedback:")


async def test_restart_authenticates_mcp_actual_model_review(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """Settled MCP identity uses the actual model and survives a new engine instance."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="q", backend="nova", model="qwen")], feedback={"enabled": False})
    delivery = SddCoderEngine(
        roster=roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    delivery_execution = "550e0000-0000-4000-8000-000000000078"
    await delivery.begin_execution("demo", str(worktree), delivery_execution)
    job = await delivery.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=delivery_execution)
    result = await delivery.wait(job.job_id, 10)
    record = result.tasks[0].attempts[-1]

    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    reviewing_execution = "550e0000-0000-4000-8000-000000000079"
    await restarted.begin_execution("demo", str(worktree), reviewing_execution)
    review = CoderReview(
        task_id="TASK-0001",
        attempt_uid=record.attempt_uid,
        backend=record.backend,
        model=record.resolved_model or record.model,
        fix_commits=[],
        review_evidence="Fresh-engine MCP review passed without redispatch.",
    )
    receipt = await restarted.record_review("demo", str(worktree), review, reviewing_execution)
    assert receipt.review_ref is not None


async def test_mcp_attempt_is_registered_before_identity_persistence(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel during the durable write must still find the attempt record (FEAT-1050 M5)."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="q", backend="nova", model="qwen")], feedback={"enabled": False})
    engine = SddCoderEngine(
        roster=roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )
    registered: list[bool] = []
    persist = engine._persist_attempt_identity

    async def _spy(*args: object, **kwargs: object) -> None:
        latest = engine._latest_attempt.get(kwargs["task_id"])
        registered.append(latest is not None and latest.attempt_uid == kwargs["attempt_uid"])
        await persist(*args, **kwargs)

    monkeypatch.setattr(engine, "_persist_attempt_identity", _spy)
    execution_id = "550e0000-0000-4000-8000-000000000080"
    await engine.begin_execution("demo", str(worktree), execution_id)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
    await engine.wait(job.job_id, 10)

    assert registered == [True]


async def test_cached_attribution_rejects_another_feature(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """The in-memory fast path must not authorize a second feature indexed in the same worktree."""
    worktree, _branch, base_path, index = git_sandbox_feature
    other = json.loads(index.read_text(encoding="utf-8"))
    other.update(feature="other", feature_id="FEAT-999")
    (index.parent / "other.json").write_text(json.dumps(other), encoding="utf-8")
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Belongs to demo, not to other.",
    )

    with pytest.raises(CoderFailure, match="review must match"):
        await engine.record_review("other", str(worktree), review)


async def test_failed_identity_write_leaves_native_prepare_retryable(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write failure allocates nothing, so the same task can be prepared again."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = "550e0000-0000-4000-8000-000000000081"
    await engine.begin_execution("demo", str(worktree), execution_id)
    assert engine._evidence_store is not None

    async def _fail(**_kwargs: object) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(engine._evidence_store, "record_attempt_identity", _fail)
        with pytest.raises(CoderFailure, match="disk full"):
            await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)

    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    assert prep.attempt_uid


async def test_native_prepare_works_without_durable_store(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """Degraded mode keeps dispatching; attribution is then in-process only."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    engine._evidence_store = None

    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")

    assert prep.attempt_uid in engine._feedback_sources


async def test_durable_identity_conflicts_and_corruption_fail_closed(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """Immutable identities reject conflicts and corrupted records never authorize callers."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    assert engine._evidence_store is not None
    with pytest.raises(EvidenceConflictError):
        await engine._evidence_store.record_attempt_identity(
            attempt_uid=prep.attempt_uid,
            feature_id="FEAT-549",
            worktree=str(worktree),
            task_id="TASK-0002",
            backend="native",
            model=prep.model,
            execution_id="",
        )

    identity_path = engine._evidence_store.root / "attempt-identities" / f"{prep.attempt_uid}.json"
    identity_path.write_text("{broken", encoding="utf-8")
    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Must not be accepted from corrupt attribution.",
    )
    with pytest.raises(CoderFailure, match="review must match"):
        await restarted.record_review("demo", str(worktree), review)


async def test_historical_telemetry_authenticates_only_exact_unambiguous_identity(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """Pre-attribution telemetry is a typed fallback and resolved model has precedence."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    assert engine._evidence_store is not None
    attempt_uid = "historical-attempt-1"
    row = AttemptUsageRow(
        ts="2026-12-21T00:00:00+00:00",
        attempt_uid=attempt_uid,
        feature_id="FEAT-549",
        task_id="TASK-0001",
        attempt=1,
        backend="nova",
        configured_model="configured-model",
        resolved_model="actual-model",
    )
    telemetry_path = engine._evidence_store.root / feature_file_name("FEAT-549")
    telemetry_path.parent.mkdir(parents=True, exist_ok=True)
    telemetry_path.write_text(row.model_dump_json() + "\n", encoding="utf-8")
    review = CoderReview(
        task_id="TASK-0001",
        attempt_uid=attempt_uid,
        backend="nova",
        model="actual-model",
        fix_commits=[],
        review_evidence="Historical telemetry identity verified.",
    )
    receipt = await engine.record_review("demo", str(worktree), review)
    assert receipt.feedback_id.startswith("coder-review:")

    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    with pytest.raises(CoderFailure, match="review must match"):
        await restarted.record_review("demo", str(worktree), review.model_copy(update={"model": "configured-model"}))


def _telemetry_row(attempt_uid: str, **overrides: object) -> str:
    """One serialized `attempt` telemetry line."""
    data = dict(
        ts="2026-12-21T00:00:00+00:00",
        attempt_uid=attempt_uid,
        feature_id="FEAT-549",
        task_id="TASK-0001",
        attempt=1,
        backend="nova",
        configured_model="qwen",
    )
    data.update(overrides)
    return AttemptUsageRow(**data).model_dump_json() + "\n"


def test_telemetry_lookup_ignores_damage_to_unrelated_rows(tmp_path: Path) -> None:
    """A torn, oversized or invalid row of another attempt does not disable the fallback."""
    damage = (
        '{"kind": "attempt", "attempt_uid": "other-att\n'
        + "x" * 9000
        + '\n{"kind": "attempt", "attempt_uid": "other-attempt"}\n'
        + _telemetry_row("foreign-attempt", feature_id="FEAT-1")
    )
    (tmp_path / feature_file_name("FEAT-549")).write_text(damage + _telemetry_row("wanted-attempt"), encoding="utf-8")

    row = read_attempt_usage(tmp_path, "FEAT-549", "wanted-attempt")

    assert row is not None and row.attempt_uid == "wanted-attempt"


@pytest.mark.parametrize(
    "bad_row",
    [
        '{"kind": "attempt", "attempt_uid": "wanted-attempt", "ts"\n',
        '{"kind": "attempt", "attempt_uid": "wanted-attempt"}\n',
        _telemetry_row("wanted-attempt", task_id="TASK-0002"),
        _telemetry_row("wanted-attempt", feature_id="FEAT-1"),
    ],
    ids=["torn", "invalid", "conflicting", "foreign-feature"],
)
def test_telemetry_lookup_fails_closed_on_damage_to_the_requested_uid(tmp_path: Path, bad_row: str) -> None:
    """A bad row concerning the requested attempt still rejects the lookup."""
    content = _telemetry_row("wanted-attempt") + bad_row
    (tmp_path / feature_file_name("FEAT-549")).write_text(content, encoding="utf-8")

    with pytest.raises(ValueError):
        read_attempt_usage(tmp_path, "FEAT-549", "wanted-attempt")


async def test_restart_rejects_unknown_uid_and_wrong_durable_scope(
    git_sandbox_feature: tuple, noop_probe: object, tmp_path: Path
) -> None:
    """Every durable scope field is compared; an unknown UID has no evidence at all."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    delivery = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    prep = await delivery.prepare_native("demo", str(worktree), "TASK-0001")
    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    good = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Scope check.",
    )

    for wrong in ({"attempt_uid": "f" * 32}, {"task_id": "TASK-0002"}, {"backend": "nova"}, {"model": "other"}):
        with pytest.raises(CoderFailure, match="review must match"):
            await restarted.record_review("demo", str(worktree), good.model_copy(update=wrong))

    # Same identity presented from another worktree path.
    assert restarted._evidence_store is not None
    identity = await restarted._evidence_store.read_attempt_identity(prep.attempt_uid)
    assert identity is not None
    other_uid = "a" * 32
    await restarted._evidence_store.record_attempt_identity(
        **{**identity, "attempt_uid": other_uid, "worktree": str(tmp_path.resolve())}
    )
    with pytest.raises(CoderFailure, match="review must match"):
        await restarted.record_review("demo", str(worktree), good.model_copy(update={"attempt_uid": other_uid}))


async def test_recovery_cause_still_refuses_feedback_after_restart(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """Restart authentication does not bypass the recovery-cause restriction."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    delivery = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = "550e0000-0000-4000-8000-000000000082"
    await delivery.begin_execution("demo", str(worktree), execution_id)
    prep = await delivery.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    await delivery._recovery.annotate(prep.attempt_uid, cause="infrastructure")

    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    with pytest.raises(CoderFailure) as raised:
        await restarted.record_feedback(
            "demo", str(worktree), feedback(attempt_uid=prep.attempt_uid, backend="native", model=prep.model)
        )

    assert raised.value.code == "feedback_ineligible"


async def test_mcp_identity_write_failure_keeps_delivery_reviewable_in_process(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delivery still merges and is reviewable here; a restarted engine rejects it."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="q", backend="nova", model="qwen")], feedback={"enabled": False})
    engine = SddCoderEngine(
        roster=roster,
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=fake_builder_factory({}),
    )

    async def _fail(**_kwargs: object) -> None:
        raise OSError("disk full")

    assert engine._evidence_store is not None
    monkeypatch.setattr(engine._evidence_store, "record_attempt_identity", _fail)
    execution_id = "550e0000-0000-4000-8000-000000000083"
    await engine.begin_execution("demo", str(worktree), execution_id)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=execution_id)
    result = await engine.wait(job.job_id, 30)
    record = result.tasks[0].attempts[-1]
    review = CoderReview(
        task_id="TASK-0001",
        attempt_uid=record.attempt_uid,
        backend=record.backend,
        model=record.resolved_model or record.model,
        fix_commits=[],
        review_evidence="Reviewed despite the lost durable record.",
    )

    assert result.tasks[0].outcome == "merged"
    assert (await engine.record_review("demo", str(worktree), review, execution_id)).review_ref is not None
    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    with pytest.raises(CoderFailure, match="review must match"):
        await restarted.record_review("demo", str(worktree), review)


async def test_duplicate_prepare_with_another_model_fails_and_keeps_the_reservation(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reused reservation cannot be re-attributed; the first identity stays usable."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = "550e0000-0000-4000-8000-000000000084"
    await engine.begin_execution("demo", str(worktree), execution_id)
    first = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)

    async def _other_seat(*_args: object) -> RosterSeat:
        return RosterSeat(label="h", kind="native", model="sonnet")

    with monkeypatch.context() as patch:
        patch.setattr(engine, "_reviewed_seat", _other_seat)
        with pytest.raises(CoderFailure) as raised:
            await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)

    assert raised.value.code == "evidence_persistence_failed"
    again = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    assert (again.attempt_uid, again.model) == (first.attempt_uid, first.model)


@pytest.mark.parametrize(
    ("index_path", "slug"),
    [
        ("/wt/sdd/tasks/index/FEAT-156.json", "FEAT-156"),
        ("/wt/sdd/tasks/index/lyria-toolkit.json", "lyria-toolkit"),
        ("/wt/sdd/briefs/agy-permission-hook.index.json", "agy-permission-hook"),
    ],
)
def test_index_slug_inverts_resolve_index_path(index_path: str, slug: str) -> None:
    """Per-spec indexes yield their file stem, brief indexes their name minus `.index.json`."""
    from parrot.flows.dev_loop.sdd_coder.engine import _index_slug

    assert _index_slug(index_path) == slug


async def test_record_review_writes_index_file_slug(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """The stored feature_slug is the index file's slug, not its header `feature` (issue:b9ff30bf709e).

    Legacy indexes such as FEAT-213-telegram-voice-reply-tts.json carry a header `feature` without the FEAT
    prefix; finalize_task opens sdd/tasks/index/<feature_slug>.json, so only the file slug can finalize.
    """
    from .conftest import _run_git

    worktree, _branch, base_path, _index = git_sandbox_feature
    await _run_git("mv", "sdd/tasks/index/demo.json", "sdd/tasks/index/FEAT-549-demo.json", cwd=worktree)
    await _run_git("commit", "-m", "rename index to a legacy file name", cwd=worktree)
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    execution_id = "550e0000-0000-4000-8000-000000000075"
    await engine.begin_execution("demo", str(worktree), execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Semantic review completed; task validation passed.",
    )

    receipt = await engine.record_review("demo", str(worktree), review, execution_id)

    assert receipt.review_ref is not None
    assert engine._evidence_store is not None
    encoded = (engine._evidence_store.root / receipt.review_ref.relative_path).read_bytes()
    assert ReviewArtifact.model_validate_json(encoded).feature_slug == "FEAT-549-demo"


async def test_record_review_without_store_fails_before_ledger_write(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """Execution-scoped review recording fails closed before appending its ledger row."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    execution_id = "550e0000-0000-4000-8000-000000000073"
    await engine.begin_execution("demo", str(worktree), execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Semantic review completed.",
    )
    ledger = CoderFeedbackStore.from_root(Path(worktree)).log
    before = list(ledger.iter_events())
    engine._evidence_store = None

    with pytest.raises(CoderFailure) as exc_info:
        await engine.record_review("demo", str(worktree), review, execution_id)

    assert exc_info.value.code == "evidence_persistence_failed"
    assert list(ledger.iter_events()) == before


async def test_record_review_without_execution_id_is_ledger_only(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """Historical callers retain ledger-only behavior without an execution identity."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Semantic review completed.",
    )

    receipt = await engine.record_review("demo", str(worktree), review)

    assert receipt.feedback_id.startswith("coder-review:")
    assert receipt.review_ref is None


async def test_record_review_invalid_artifact_raises_coder_failure(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """A review that cannot form a ReviewArtifact is a CoderFailure, before any ledger write (issue:f64fd3bb663f)."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False}),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    execution_id = "550e0000-0000-4000-8000-000000000074"
    await engine.begin_execution("demo", str(worktree), execution_id)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    review = CoderReview(
        task_id=prep.task_id,
        attempt_uid=prep.attempt_uid,
        backend="native",
        model=prep.model,
        fix_commits=[],
        review_evidence="Semantic review completed.",
    )
    ledger = CoderFeedbackStore.from_root(Path(worktree)).log
    before = list(ledger.iter_events())

    with pytest.raises(CoderFailure) as exc_info:
        await engine.record_review("demo", str(worktree), review, "not-a-uuid")

    assert exc_info.value.code == "invalid_arguments"
    assert list(ledger.iter_events()) == before


def test_coder_review_accepts_brief_task_ids() -> None:
    """Review measurements accept both formal and brief-local task identifiers."""
    common = {
        "attempt_uid": "attempt-1",
        "backend": "native",
        "model": "codex",
        "fix_commits": [],
        "review_evidence": "Semantic review completed.",
    }

    assert CoderReview(task_id="HOTFIX-review-evidence-producer-1", **common).task_id.startswith("HOTFIX-")
    assert CoderReview(task_id="TASK-12345", **common).task_id == "TASK-12345"


async def test_feedback_tool_validates_source_through_mcp_adapter(
    three_seat_roster: RosterConfig,
) -> None:
    """MCP validation rejects lint sources before reaching the recording engine."""
    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit
    from parrot.mcp.adapter import MCPToolAdapter

    toolkit = SddCoderToolkit(roster=three_seat_roster)
    tool = next(tool for tool in toolkit.get_tools() if tool.name == "coder_record_feedback")
    data = feedback().model_dump()
    data["source"] = "lint"
    result = await MCPToolAdapter(tool).execute({"feature": "demo", "worktree": "/abs", "feedback": data})
    assert result["isError"] is True


def test_real_codex_prompt_contains_injected_feedback(tmp_path: Path) -> None:
    """Ensure the additional brief field reaches a real dispatcher prompt builder."""
    from parrot.flows.dev_loop.dispatchers.codex import CodexCodeDispatcher
    from parrot.flows.dev_loop.models import DevelopmentOutput, ResearchOutput, TaskScopedBrief
    from parrot.flows.dev_loop.models.codex import CodexCodeDispatchProfile

    brief = TaskScopedBrief(
        research=ResearchOutput(
            jira_issue_key="",
            spec_path="sdd/specs/demo.spec.md",
            feat_id="FEAT-549",
            branch_name="feature",
            worktree_path=str(tmp_path),
        ),
        task_id="TASK-0001",
        coder_feedback="You previously delivered a confirmed fail-open bug.",
    )
    dispatcher = CodexCodeDispatcher(redis_url="redis://localhost/0", max_concurrent=1, stream_ttl_seconds=60)
    prompt = dispatcher._build_codex_prompt(
        CodexCodeDispatchProfile(subagent="sdd-coder"), brief, DevelopmentOutput, cwd=str(tmp_path)
    )
    assert brief.coder_feedback in prompt


class TestExecutionAttribution:
    """FEAT-559: execution attribution for feedback and review records."""

    async def test_feedback_identity_is_stable_with_execution_attribution(self, store: CoderFeedbackStore) -> None:
        """Adding execution_id preserves feedback_id and review cohort totals."""
        # Record feedback without execution_id (legacy)
        legacy = feedback()
        legacy_receipt = await store.record(legacy)
        legacy_id = legacy.feedback_id()

        # Record same feedback with execution_id
        with_exec = feedback(execution_id="550e8400-e29b-41d4-a716-446655440000")
        with_exec_receipt = await store.record(with_exec)

        # feedback_id must be stable (based on backend/model/task/attempt/pattern, not execution_id)
        assert legacy_receipt.feedback_id == with_exec_receipt.feedback_id
        assert legacy_id == with_exec.feedback_id()

        # Verify context retrieval works for both
        context = await store.context("nova", "qwen", ["pkg/t1.py"])
        assert "fail-open-authorization" in context
        assert "confirmed deliveries: 1" in context

    async def test_legacy_feedback_record_round_trip(self, store: CoderFeedbackStore) -> None:
        """Old feedback records parse without rewriting history."""
        # Create a legacy feedback JSON without execution_id
        legacy_json = json.dumps(
            {
                "task_id": "TASK-0001",
                "attempt_uid": "attempt-1",
                "backend": "nova",
                "model": "qwen",
                "source": "code_review",
                "lesson_scope": "model",
                "pattern": "fail-open-authorization",
                "files": ["pkg/t1.py"],
                "defect": "Exception handler allowed access when authorization failed.",
                "evidence": "commit abc123, pkg/t1.py:authorize; failing exception-path test.",
                "correction": "Reject the operation when authorization cannot be verified.",
                "verification": "pytest test_auth.py::test_lookup_failure_denies: passed after fix.",
            }
        )

        # Parse and verify execution_id defaults to empty
        parsed = CoderFeedback.model_validate_json(legacy_json)
        assert parsed.execution_id == ""
        assert parsed.pattern == "fail-open-authorization"

        # Record and verify it round-trips
        receipt = await store.record(parsed)
        assert receipt.feedback_id.startswith("coder-feedback:")

        # Verify context still works
        context = await store.context("nova", "qwen", ["pkg/t1.py"])
        assert "fail-open-authorization" in context

    async def test_review_with_execution_attribution(self, store: CoderFeedbackStore) -> None:
        """Review records accept execution_id without changing cohort totals."""
        reviews = CoderReviewStore(store.log)

        # Record review without execution_id
        base = dict(
            task_id="TASK-0001",
            attempt_uid="a",
            backend="nova",
            model="qwen",
            fix_commits=["a" * 40],
            review_evidence="review R1 completed",
            exposure="without_feedback",
            feedback_tokens=0,
        )
        legacy_review = CoderReviewMeasurement(**base)
        await reviews.record(legacy_review)

        # Record review with execution_id
        with_exec_review = CoderReviewMeasurement(
            **base
            | {
                "attempt_uid": "b",
                "execution_id": "550e8400-e29b-41d4-a716-446655440000",
            }
        )
        await reviews.record(with_exec_review)

        # Verify report aggregates both correctly
        report = await reviews.report()
        assert len(report.rows) == 1
        row = report.rows[0]
        assert row.reviewed_tasks == 1
        assert row.reviewed_attempts == 2
        assert row.correction_commits == 1

    async def test_legacy_review_record_round_trip(self, store: CoderFeedbackStore) -> None:
        """Old review records parse without rewriting history."""
        reviews = CoderReviewStore(store.log)

        # Create a legacy review JSON without execution_id
        legacy_json = json.dumps(
            {
                "task_id": "TASK-0001",
                "attempt_uid": "attempt-legacy",
                "backend": "nova",
                "model": "qwen",
                "fix_commits": [],
                "review_evidence": "Review completed, pytest passed",
                "exposure": "without_feedback",
                "feedback_tokens": 0,
            }
        )

        # Parse and verify execution_id defaults to empty
        parsed = CoderReviewMeasurement.model_validate_json(legacy_json)
        assert parsed.execution_id == ""
        assert parsed.task_id == "TASK-0001"

        # Record and verify it round-trips
        await reviews.record(parsed)

        # Verify report includes it
        report = await reviews.report()
        assert report.rows[0].reviewed_attempts == 1


async def test_review_and_feedback_coexist(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """A critical reviewed code defect produces both a suspension and a valid code lesson;
    a timeout produces a suspension only -- it is never itself a fabricated code lesson (FEAT-559 TASK-3281)."""
    from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine
    from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat

    worktree, _branch, base_path, _index = git_sandbox_feature
    # Two distinct native models so suspending one (timeout) never blocks admitting the other.
    roster = RosterConfig(
        seats=[
            RosterSeat(label="h1", kind="native", model="haiku"),
            RosterSeat(label="h2", kind="native", model="haiku-b"),
        ]
    )
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = "550e0000-0000-0000-0000-000000000061"
    await engine.begin_execution("demo", str(worktree), execution_id)

    # --- Timeout: suspension only, no code lesson.
    prep1 = await engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    receipt_timeout = await engine.suspend_model(execution_id, prep1.attempt_uid, "timeout", "log:timeout")
    assert receipt_timeout.persisted is True

    # --- A critical reviewed defect on a DIFFERENT (still-eligible) model: suspension AND a code lesson.
    prep2 = await engine.prepare_native("demo", str(worktree), "TASK-0002", execution_id)
    assert prep2.model != prep1.model  # distinct seats -- confirms the timeout above did not block this one
    receipt_critical = await engine.suspend_model(execution_id, prep2.attempt_uid, "review_critical", "commit:abc123")
    assert receipt_critical.persisted is True

    feedback = CoderFeedback(
        task_id="TASK-0002",
        attempt_uid=prep2.attempt_uid,
        backend="native",
        model=prep2.model,
        source="code_review",
        pattern="fail-open-authorization",
        files=["pkg/t2.py"],
        defect="Exception handler allowed access when authorization failed.",
        evidence="commit abc123, pkg/t2.py:authorize; failing exception-path test.",
        correction="Reject the operation when authorization cannot be verified.",
        verification="pytest test_auth.py::test_lookup_failure_denies: passed after fix.",
    )
    fb_receipt = await engine.record_feedback("demo", str(worktree), feedback, execution_id=execution_id)
    assert fb_receipt.feedback_id.startswith("coder-feedback:")

    # Both models are now suspended (one from the timeout report, one from the critical review) --
    # but ONLY the critical-review incident also produced a code lesson.
    pool = engine._executions[execution_id]
    assert all(seat.suspended for seat in pool.view().seats)
    store = CoderFeedbackStore.from_root(Path(worktree))
    context_h2 = await store.context("native", prep2.model, ["pkg/t2.py"])
    assert "fail-open-authorization" in context_h2
    context_h1 = await store.context("native", prep1.model, ["pkg/t1.py"])
    assert context_h1 == ""  # the timeout never fabricated a lesson for the OTHER model


async def test_retracted_feedback_is_dropped_from_replay(store: CoderFeedbackStore) -> None:
    """A misattributed correction can be withdrawn without rewriting the append-only log.

    FEAT-589 recorded four "forgot `git add -f`" defects against a codex model whose
    sandbox cannot commit at all (the engine's extraction was the bug). Retraction
    appends an `insight.superseded` tombstone; replay drops the record, other
    patterns and other models are untouched, and a later re-recording of the same
    occurrence is a fresh confirmation again.
    """
    wrong = feedback(pattern="gitignored-file-not-force-added", files=["artifacts/x.py"], model="gpt-5.6-terra")
    real = feedback(pattern="unverified-fixture-schema-drift", model="gpt-5.6-terra")
    await store.record(wrong)
    await store.record(real)

    assert await store.retract(wrong.feedback_id(), reason="engine extraction bug, not the model", actor="human:t")
    assert not await store.retract("coder-feedback:000000000000000000000000", reason="unknown", actor="human:t")
    assert not await store.retract(wrong.feedback_id(), reason="already gone", actor="human:t")

    restarted = CoderFeedbackStore(LedgerLog(store.log.path))
    context = await restarted.context("nova", "gpt-5.6-terra", ["artifacts/x.py"])
    assert "gitignored-file-not-force-added" not in context
    assert "unverified-fixture-schema-drift" in context
    kinds = [event.kind for event, _offset in restarted.log.iter_events()]
    assert kinds.count("insight.recorded") == 2 and kinds.count("insight.superseded") == 1

    await restarted.record(wrong)
    context = await restarted.context("nova", "gpt-5.6-terra", ["artifacts/x.py"])
    assert "gitignored-file-not-force-added" in context and "confirmed deliveries: 1" in context


@pytest.mark.parametrize("as_model", [True, False])
async def test_record_review_and_feedback_accept_model_or_mapping(
    three_seat_roster: RosterConfig, monkeypatch: pytest.MonkeyPatch, as_model: bool
) -> None:
    """Regression: the MCP layer passes validated models; ``Model(**instance)`` used to raise TypeError."""
    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit
    from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview

    toolkit = SddCoderToolkit(roster=three_seat_roster)
    seen: dict[str, object] = {}

    async def fake_record_review(feature, worktree, review, execution_id=None):
        seen["review"] = review
        return {"ok": True}

    async def fake_record_feedback(feature, worktree, item, execution_id=None):
        seen["feedback"] = item
        return {"ok": True}

    monkeypatch.setattr(toolkit._engine, "record_review", fake_record_review)
    monkeypatch.setattr(toolkit._engine, "record_feedback", fake_record_feedback)

    review = CoderReview(
        task_id="TASK-0001",
        attempt_uid="attempt-1",
        backend="nova",
        model="qwen",
        fix_commits=[],
        review_evidence="orchestrator diff review, no fixes",
    )
    fb = feedback()
    review_arg = review if as_model else review.model_dump()
    feedback_arg = fb if as_model else fb.model_dump()
    # _run wraps the engine result; only the argument coercion is under test, so call the coroutine bodies directly.
    await toolkit.coder_record_review("demo", "/abs", review_arg, "3f2b8c1e-5d4a-4e7b-9a6c-1d2e3f4a5b6c")
    await toolkit.coder_record_feedback("demo", "/abs", feedback_arg, "3f2b8c1e-5d4a-4e7b-9a6c-1d2e3f4a5b6c")
    assert isinstance(seen["review"], CoderReview) and seen["review"].task_id == "TASK-0001"
    assert isinstance(seen["feedback"], CoderFeedback) and seen["feedback"].pattern == "fail-open-authorization"


async def test_record_tools_store_a_valid_payload_through_mcp_adapter(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """A valid review/feedback sent over MCP is recorded, not rejected by its own schema.

    The advertised arg schema validates the nested payload into a model before the
    toolkit method runs, so the method receives ``CoderReview``/``CoderFeedback``
    instances rather than the raw dict a direct caller passes.
    """
    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit
    from parrot.mcp.adapter import MCPToolAdapter

    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    toolkit = SddCoderToolkit(roster=roster, worktree_base_path=str(base_path))
    toolkit._engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = "550e0000-0000-4000-8000-000000000071"
    await toolkit._engine.begin_execution("demo", str(worktree), execution_id)
    prep = await toolkit._engine.prepare_native("demo", str(worktree), "TASK-0001", execution_id)
    tools = {tool.name: tool for tool in toolkit.get_tools()}
    scope = {"feature": "demo", "worktree": str(worktree), "execution_id": execution_id}

    review = {
        "task_id": prep.task_id,
        "attempt_uid": prep.attempt_uid,
        "backend": "native",
        "model": prep.model,
        "fix_commits": [],
        "review_evidence": "Orchestrator read the diff; task tests passed.",
    }
    result = await MCPToolAdapter(tools["coder_record_review"]).execute({**scope, "review": review})
    payload = json.loads(result["content"][0]["text"])
    assert payload["status"] == "ok", payload
    assert payload["data"]["feedback_id"].startswith("coder-review:")
    assert payload["data"]["review_ref"]["artifact_id"]

    lesson = feedback(
        task_id=prep.task_id, attempt_uid=prep.attempt_uid, backend="native", model=prep.model
    ).model_dump(mode="json")
    result = await MCPToolAdapter(tools["coder_record_feedback"]).execute({**scope, "feedback": lesson})
    payload = json.loads(result["content"][0]["text"])
    assert payload["status"] == "ok", payload

    report = await toolkit._engine.feedback_report("demo", str(worktree))
    assert report.rows[0].reviewed_tasks == 1

# --- Candidate-only rollout and ledger isolation (FEAT-1048 TASK-6780) -----------------------------------------


def _uuid(n: int) -> str:
    """Deterministic canonical UUID so every fixture identity is reproducible."""
    return str(uuid.UUID(int=n))


def _candidate(**overrides: object) -> UtilityCandidate:
    """Build one valid utility candidate; overrides exercise individual fields."""
    data: dict[str, object] = dict(
        feature="demo",
        execution_id=_uuid(1),
        action_id=_uuid(2),
        action="lint_fix",
        origin="self",
    )
    data.update(overrides)
    return UtilityCandidate.model_validate(data)


def _raw_candidate_event(subject: str, fact: str) -> LedgerEvent:
    """Write a raw candidate-category row, as a corrupt or foreign writer would."""
    payload = dict(
        title="raw",
        category=UTILITY_CANDIDATE_CATEGORY,
        fact=fact,
        derived_from=f"execution:{_uuid(1)}",
        about=["feature:demo"],
    )
    return LedgerEvent(kind="insight.recorded", subject=subject, actor="agent:sdd-worker", payload=payload)


@pytest.mark.parametrize(
    "override",
    [
        {"extra": "x"},
        {"execution_id": "not-a-uuid"},
        {"execution_id": ""},
        {"action_id": "12345"},
        {"action": "Lint Fix"},
        {"action": "lint fix"},
        {"action": "1lint"},
        {"action": ""},
        {"action": "a" * 49},
        {"origin": "primary"},
        {"feature": "../demo"},
        {"feature": "demo/../x"},
        {"feature": ""},
        {"feature": "x" * 121},
    ],
)
def test_utility_candidate_rejects_extras_and_malformed_fields(override: dict) -> None:
    """Every candidate field is validated; an unknown key or a malformed identifier is refused."""
    with pytest.raises(ValidationError):
        _candidate(**override)


def test_utility_candidate_accepts_longest_action_and_canonicalizes_uuid_spelling() -> None:
    """Boundary values are accepted; the UUID spelling never changes identity."""
    upper = _uuid(1).upper()
    candidate = _candidate(execution_id=upper, action="a" * 48)
    assert candidate.execution_id == _uuid(1)
    assert candidate.subject() == _candidate().subject()
    assert _candidate(action=" lint_fix ").action == "lint_fix"


async def test_candidate_identical_retry_returns_same_receipt_without_new_event(store: CoderFeedbackStore) -> None:
    """An identical retry replays the first receipt and appends nothing new."""
    candidate = _candidate()
    first = await store.record_candidate(candidate)
    second = await store.record_candidate(_candidate(execution_id=_uuid(1).upper()))
    assert first.feedback_id == second.feedback_id == candidate.subject()
    rows = [
        event for event, _ in store.log.iter_events() if event.payload.get("category") == UTILITY_CANDIDATE_CATEGORY
    ]
    assert len(rows) == 1


@pytest.mark.parametrize(
    "override",
    [{"action": "run_tests"}, {"origin": "fallback"}, {"feature": "other"}],
)
async def test_candidate_reused_action_id_with_other_content_is_a_conflict(
    store: CoderFeedbackStore, override: dict
) -> None:
    """The feature is not part of the key, so a reused action ID with any other content conflicts."""
    await store.record_candidate(_candidate())
    with pytest.raises(UtilityCandidateError) as info:
        await store.record_candidate(_candidate(**override))
    assert info.value.code == "observation_conflict"
    assert len(store._read_candidates()) == 1


async def test_candidate_first_valid_occurrence_wins_on_replay(store: CoderFeedbackStore) -> None:
    """A later row with the same subject but other content is ignored by replay."""
    first = _candidate()
    await append_durably(store.log, _raw_candidate_event(first.subject(), first.model_dump_json()))
    later = first.model_copy(update={"action": "run_tests"})
    await append_durably(store.log, _raw_candidate_event(first.subject(), later.model_dump_json()))
    assert store._read_candidates() == {first.subject(): first}


async def test_corrupt_and_mismatched_candidate_rows_are_skipped_without_leaking_content(
    store: CoderFeedbackStore, caplog: pytest.LogCaptureFixture
) -> None:
    """Malformed and mismatched rows are dropped; warnings name only the event and never the stored fact."""
    valid = _candidate()
    await store.record_candidate(valid)
    secret = "SECRET-PAYLOAD-7f3a"
    await append_durably(store.log, _raw_candidate_event("utility-candidate:corrupt", "{not json " + secret))
    await append_durably(store.log, _raw_candidate_event("utility-candidate:wrong", valid.model_dump_json()))
    with caplog.at_level(logging.WARNING):
        records = store._read_candidates()
    assert list(records.values()) == [valid]
    assert "invalid utility candidate row" in caplog.text
    assert "mismatched subject" in caplog.text
    assert secret not in caplog.text
    assert valid.model_dump_json() not in caplog.text


async def test_candidate_append_failure_is_scoped_and_writes_nothing(
    store: CoderFeedbackStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed append surfaces as evidence_persistence_failed and leaves no partial row."""

    async def fail(log: LedgerLog, event: LedgerEvent) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.coder_feedback.append_durably", fail)
    with pytest.raises(UtilityCandidateError) as info:
        await store.record_candidate(_candidate())
    assert info.value.code == "evidence_persistence_failed"
    assert store._read_candidates() == {}


async def test_candidate_read_failure_is_never_an_empty_report(
    store: CoderFeedbackStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable ledger fails both the write and the report; it is not reported as zero candidates."""

    def unreadable(self: CoderFeedbackStore) -> dict:
        raise OSError("ledger unreadable")

    monkeypatch.setattr(CoderFeedbackStore, "_read_candidates", unreadable)
    with pytest.raises(UtilityCandidateError) as info:
        await store.record_candidate(_candidate())
    assert info.value.code == "evidence_persistence_failed"
    with pytest.raises(OSError):
        await CoderReviewStore(store.log).report()


async def test_fresh_ledger_reports_missing_candidates_as_empty_lists_not_errors(store: CoderFeedbackStore) -> None:
    """A readable ledger with no candidates is an honest empty report with the limitation text intact."""
    report = await CoderReviewStore(store.log).report()
    assert report.utility_candidates == []
    assert report.rows == []
    assert "Only recorded completed reviews are counted" in report.limitation


async def test_candidate_frequencies_sort_by_count_then_action_and_count_features(store: CoderFeedbackStore) -> None:
    """Ordering is by descending frequency, then action name, never by insertion order."""
    rows = [
        ("zeta_action", "self", "f3"),
        ("lint_fix", "self", "f1"),
        ("lint_fix", "fallback", "f1"),
        ("run_tests", "self", "f1"),
        ("lint_fix", "self", "f2"),
        ("alpha_action", "self", "f3"),
        ("run_tests", "self", "f2"),
    ]
    for n, (action, origin, feature) in enumerate(rows, start=1):
        await store.record_candidate(
            _candidate(
                feature=feature, execution_id=_uuid(100 + n), action_id=_uuid(200 + n), action=action, origin=origin
            )
        )
    report = await CoderReviewStore(store.log).report()
    observed = [(m.action, m.self_count, m.fallback_count, m.distinct_feature_count) for m in report.utility_candidates]
    assert observed == [
        ("lint_fix", 2, 1, 2),
        ("run_tests", 2, 0, 2),
        ("alpha_action", 1, 0, 1),
        ("zeta_action", 1, 0, 1),
    ]


async def test_candidates_leave_review_rows_and_defect_denominators_unchanged(store: CoderFeedbackStore) -> None:
    """Candidate counts are a separate measure: defects and review rows keep their own denominators."""
    reviews = CoderReviewStore(store.log)
    review = CoderReviewMeasurement(
        task_id="TASK-0001",
        attempt_uid="a",
        backend="nova",
        model="qwen",
        fix_commits=["b" * 40],
        review_evidence="review R1 completed",
        exposure="without_feedback",
        feedback_tokens=0,
    )
    await reviews.record(review)
    await store.record(feedback())
    before = (await CoderReviewStore(store.log).report()).rows
    await store.record_candidate(_candidate())
    await store.record_candidate(_candidate(action_id=_uuid(3), action="run_tests", origin="fallback"))
    report = await CoderReviewStore(store.log).report()
    assert report.rows == before
    assert report.rows[0].reviewed_tasks == 1 and report.rows[0].correction_commits == 1
    assert sum(m.self_count + m.fallback_count for m in report.utility_candidates) == 2


async def test_candidate_only_rollout_makes_no_provider_calls(
    git_sandbox_feature: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recording and reporting candidates reaches no provider: any smoke or model call is a failure."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    provider_calls: list[tuple[str, str]] = []

    async def forbidden_smoke(seat: RosterSeat, model: str) -> bool:
        provider_calls.append((seat.label, model))
        raise AssertionError("provider access is forbidden in the candidate-only rollout")

    probe = RosterProbe(smoke=forbidden_smoke, which=lambda b: "/usr/bin/" + b, config_getter=lambda k, f=None: "x")
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=probe, worktree_base_path=str(base_path))
    execution_id = _uuid(50)
    await engine.begin_execution("demo", str(worktree), execution_id)
    provider_calls.clear()
    await engine.record_candidate("demo", str(worktree), execution_id, _uuid(51), "lint_fix", "self")
    await engine.record_candidate("demo", str(worktree), execution_id, _uuid(52), "run_tests", "fallback")
    report = await engine.feedback_report("demo", str(worktree))
    assert provider_calls == []
    assert [m.action for m in report.utility_candidates] == ["lint_fix", "run_tests"]


async def test_two_worktrees_share_one_candidate_ledger_and_reject_foreign_scope(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """Two worktrees of one repository share one ledger; each execution is bound to its own worktree."""
    worktree_a, branch, base_path, _index = git_sandbox_feature
    worktree_b = base_path / "second-worktree"
    await _run_git("worktree", "add", "-b", "feat-second-worktree", str(worktree_b), branch, cwd=worktree_a)
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    exec_a, exec_b = _uuid(60), _uuid(61)
    await engine.begin_execution("demo", str(worktree_a), exec_a)
    await engine.begin_execution("demo", str(worktree_b), exec_b)

    first = await engine.record_candidate("demo", str(worktree_a), exec_a, _uuid(62), "lint_fix", "self")
    await engine.record_candidate("demo", str(worktree_b), exec_b, _uuid(63), "lint_fix", "fallback")

    with pytest.raises(CoderFailure) as foreign:
        await engine.record_candidate("demo", str(worktree_b), exec_a, _uuid(64), "lint_fix", "self")
    assert foreign.value.code == "execution_scope_mismatch"
    with pytest.raises(CoderFailure) as unknown:
        await engine.record_candidate("demo", str(worktree_a), _uuid(99), _uuid(65), "lint_fix", "self")
    assert unknown.value.code == "execution_not_found"

    retry = await engine.record_candidate("demo", str(worktree_a), exec_a, _uuid(62), "lint_fix", "self")
    assert retry.feedback_id == first.feedback_id
    with pytest.raises(CoderFailure) as conflict:
        await engine.record_candidate("demo", str(worktree_a), exec_a, _uuid(62), "run_tests", "self")
    assert conflict.value.code == "observation_conflict"

    for path in (worktree_a, worktree_b):
        report = await engine.feedback_report("demo", str(path))
        observed = [(m.action, m.self_count, m.fallback_count) for m in report.utility_candidates]
        assert observed == [("lint_fix", 1, 1)]


async def test_candidate_identity_survives_engine_restart_without_duplicates(
    git_sandbox_feature: tuple, noop_probe: object
) -> None:
    """A restarted engine that resumes the execution replays the identical receipt, not a second row."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    execution_id = _uuid(70)
    first_engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    await first_engine.begin_execution("demo", str(worktree), execution_id)
    first = await first_engine.record_candidate("demo", str(worktree), execution_id, _uuid(71), "lint_fix", "self")

    restarted = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    await restarted.begin_execution("demo", str(worktree), execution_id)
    again = await restarted.record_candidate("demo", str(worktree), execution_id, _uuid(71), "lint_fix", "self")
    assert again.feedback_id == first.feedback_id
    report = await restarted.feedback_report("demo", str(worktree))
    assert [(m.action, m.self_count) for m in report.utility_candidates] == [("lint_fix", 1)]


@pytest.mark.parametrize(
    ("action", "origin"),
    [("Bad Action", "self"), ("lint_fix", "primary"), ("", "self")],
)
async def test_engine_rejects_invalid_candidate_without_echoing_the_value(
    git_sandbox_feature: tuple, noop_probe: object, action: str, origin: str
) -> None:
    """Schema failures are evidence_invalid, and the rejected free text never appears in the error."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = _uuid(80)
    await engine.begin_execution("demo", str(worktree), execution_id)
    with pytest.raises(CoderFailure) as info:
        await engine.record_candidate("demo", str(worktree), execution_id, _uuid(81), action, origin)
    assert info.value.code == "evidence_invalid"
    assert info.value.details["errors"]
    assert info.value.message == "candidate failed schema validation"
    assert action not in repr(info.value.details) or not action
    report = await engine.feedback_report("demo", str(worktree))
    assert report.utility_candidates == []


async def test_engine_append_failure_maps_to_evidence_persistence_failed(
    git_sandbox_feature: tuple, noop_probe: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ledger append failure is a scoped engine failure, not a silent success."""
    worktree, _branch, base_path, _index = git_sandbox_feature
    roster = RosterConfig(seats=[RosterSeat(label="h", kind="native")], feedback={"enabled": False})
    engine = SddCoderEngine(roster=roster, probe=noop_probe, worktree_base_path=str(base_path))
    execution_id = _uuid(90)
    await engine.begin_execution("demo", str(worktree), execution_id)

    async def fail(log: LedgerLog, event: LedgerEvent) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.coder_feedback.append_durably", fail)
    with pytest.raises(CoderFailure) as info:
        await engine.record_candidate("demo", str(worktree), execution_id, _uuid(91), "lint_fix", "self")
    assert info.value.code == "evidence_persistence_failed"


def _candidate_paragraph(text: str) -> str:
    """Extract the candidate-recording instruction and collapse wrapping, so variants compare on content."""
    start = text.index("generate one new worker-owned UUID")
    end = text.index("or model calls.", start) + len("or model calls.")
    return " ".join(text[start:end].split())


def test_worker_instruction_variants_agree_on_candidate_recording() -> None:
    """Every packaged sdd-worker variant carries the same candidate-only instruction and call signature."""
    assets = Path(__file__).parents[4] / "src" / "parrot" / "sdd" / "_assets"
    variants = {
        "claude": assets / "claude" / "agents" / "sdd-worker.md",
        "agents": assets / "agents" / "agents" / "sdd-worker" / "agent.md",
        "codex": assets / "codex" / "agents" / "sdd-worker.toml",
    }
    paragraphs = {}
    for name, path in variants.items():
        text = path.read_text(encoding="utf-8")
        assert 'coder_record_candidate(feature, worktree, execution_id, action_id, action, origin="self")' in text, name
        paragraphs[name] = _candidate_paragraph(text)
        assert "makes no provider or model calls." in paragraphs[name], name
    assert len(set(paragraphs.values())) == 1


# --- Utility-call receipts and priced baseline comparisons (FEAT-1048 TASK-6787) -----------------------------


def _utility_call(**overrides: object) -> UtilityCall:
    """Build one valid terminal utility receipt with deterministic identities."""
    data: dict[str, object] = dict(
        feature="demo",
        execution_id=_uuid(301),
        action_id=_uuid(302),
        operation="condense_validation_log",
        backend="nova",
        model="zai.glm-4.7-flash",
        input_tokens=120,
        output_tokens=80,
        outcome="ok",
        reason=None,
    )
    data.update(overrides)
    return UtilityCall.model_validate(data)


def _utility_call_start(**overrides: object) -> UtilityCallStart:
    """Build one valid pre-provider utility start receipt."""
    data: dict[str, object] = dict(
        feature="demo",
        execution_id=_uuid(301),
        action_id=_uuid(302),
        operation="condense_validation_log",
    )
    data.update(overrides)
    return UtilityCallStart.model_validate(data)


def _raw_utility_call_event(subject: str, fact: str) -> LedgerEvent:
    """Write a malformed utility row without putting its untrusted fact in the event subject."""
    payload = dict(
        title="raw utility call",
        category=UTILITY_CALL_CATEGORY,
        fact=fact,
        derived_from=f"execution:{_uuid(301)}",
        about=["feature:demo"],
    )
    return LedgerEvent(kind="insight.recorded", subject=subject, actor="agent:sdd-worker", payload=payload)


async def test_utility_call_replay_counts_terminals_not_starts_and_preserves_unknown_usage(
    store: CoderFeedbackStore, caplog: pytest.LogCaptureFixture
) -> None:
    """Replay deduplicates terminal receipts, ignores corrupt rows, and leaves started usage unknown."""
    started = _utility_call_start()
    await store.start_utility_call(started)
    terminal = _utility_call()
    await store.record_utility_call(terminal)
    await store.record_utility_call(terminal)
    await store.start_utility_call(_utility_call_start(action_id=_uuid(303)))
    await store.record_utility_call(
        _utility_call(
            action_id=_uuid(304),
            backend=None,
            model=None,
            input_tokens=None,
            output_tokens=None,
            outcome="fallback",
            reason="unavailable",
        )
    )
    await store.record_utility_call(
        _utility_call(
            action_id=_uuid(305),
            backend=None,
            model=None,
            input_tokens=None,
            output_tokens=None,
            outcome="fallback",
            reason="already_started",
        )
    )
    secret = "UNTRUSTED-UTILITY-ROW"
    await append_durably(store.log, _raw_utility_call_event("utility-call:corrupt", "{bad " + secret))
    await append_durably(store.log, _raw_utility_call_event("utility-call:wrong", terminal.model_dump_json()))

    with caplog.at_level(logging.WARNING):
        report = await CoderReviewStore(store.log).report()

    observed = [
        (
            row.model,
            row.outcome,
            row.reason,
            row.count,
            row.input_tokens_known,
            row.input_tokens_missing,
            row.output_tokens_known,
            row.output_tokens_missing,
        )
        for row in report.utility_calls
    ]
    assert observed == [
        ("zai.glm-4.7-flash", "ok", None, 1, 120, 0, 80, 0),
        (None, "fallback", "already_started", 1, 0, 1, 0, 1),
        (None, "fallback", "unavailable", 1, 0, 1, 0, 1),
    ]
    assert await store.utility_call_state(_uuid(301), _uuid(303)) == "started"
    assert "invalid utility call row" in caplog.text
    assert "mismatched subject" in caplog.text
    assert secret not in caplog.text


async def test_utility_call_start_replay_and_storage_failures_are_explicit(
    store: CoderFeedbackStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An interrupted start cannot spend again, and append/read failures are not reported as empty data."""
    start = _utility_call_start(action_id=_uuid(306))
    await store.start_utility_call(start)
    assert await store.utility_call_state(_uuid(301), _uuid(306)) == "started"
    with pytest.raises(UtilityCallError) as duplicate:
        await store.start_utility_call(start)
    assert duplicate.value.code == "already_started"

    async def fail_append(log: LedgerLog, event: LedgerEvent) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.coder_feedback.append_durably", fail_append)
    with pytest.raises(UtilityCallError) as append_error:
        await store.start_utility_call(_utility_call_start(action_id=_uuid(307)))
    assert append_error.value.code == "evidence_persistence_failed"

    def fail_read() -> object:
        raise OSError("ledger unavailable")

    monkeypatch.setattr(store.log, "iter_events", fail_read)
    with pytest.raises(UtilityCallError) as read_error:
        await store.utility_call_state(_uuid(301), _uuid(306))
    assert read_error.value.code == "evidence_persistence_failed"


def _reservation(**overrides: object) -> UtilityReservation:
    """Build one deterministic exposure reservation."""
    data: dict[str, object] = dict(
        feature="demo",
        execution_id=_uuid(401),
        action_id=_uuid(402),
        exposure_microusd=60,
        allowance_microusd=100,
    )
    data.update(overrides)
    return UtilityReservation.model_validate(data)


async def test_competing_utility_reservations_debit_one_feature_once(store: CoderFeedbackStore) -> None:
    """Zero, exhausted, and concurrent allowances independently refuse unbudgeted exposure."""
    with pytest.raises(UtilityCallError, match="remaining allowance") as zero:
        await store.reserve_utility_exposure(_reservation(exposure_microusd=1, allowance_microusd=0))
    assert zero.value.code == "budget_unverified"

    first = await store.reserve_utility_exposure(_reservation(exposure_microusd=100, allowance_microusd=100))
    assert first.feedback_id.startswith("utility-call-reserved:")
    with pytest.raises(UtilityCallError) as exhausted:
        await store.reserve_utility_exposure(
            _reservation(action_id=_uuid(403), exposure_microusd=1, allowance_microusd=100)
        )
    assert exhausted.value.code == "budget_unverified"

    competing_log = LedgerLog(store.log.path + ".competing")
    stores = [CoderFeedbackStore(competing_log), CoderFeedbackStore(competing_log)]
    results = await asyncio.gather(
        *(
            store_item.reserve_utility_exposure(_reservation(action_id=_uuid(410 + index)))
            for index, store_item in enumerate(stores)
        ),
        return_exceptions=True,
    )
    assert sum(not isinstance(result, Exception) for result in results) == 1
    assert [result.code for result in results if isinstance(result, UtilityCallError)] == ["budget_unverified"]


def _write_baseline(path: Path, *, comparable: bool = True, **overrides: object) -> Path:
    """Write a measured baseline fixture in the same format as the host producer."""
    data: dict[str, object] = dict(
        schema_version=1,
        feature="FEAT-1048",
        comparable=comparable,
        baseline=[
            UtilityUsageRow(
                role="worker",
                provider="anthropic",
                model="claude-3-5-sonnet",
                input_tokens=1_000,
                output_tokens=500,
                cache_read_tokens=100,
                cache_creation_tokens=20,
            ),
            UtilityUsageRow(
                role="coder_subagent",
                provider="anthropic",
                model="claude-3-5-sonnet",
                input_tokens=9_000_000,
                output_tokens=9_000_000,
                cache_read_tokens=0,
                cache_creation_tokens=0,
            ),
        ],
        overhead=[
            UtilityUsageRow(
                role="worker",
                provider="anthropic",
                model="claude-3-5-sonnet",
                input_tokens=200,
                output_tokens=100,
                cache_read_tokens=50,
                cache_creation_tokens=10,
            )
        ],
        fallback=[
            UtilityUsageRow(
                role="worker",
                provider="anthropic",
                model="claude-3-5-sonnet",
                input_tokens=300,
                output_tokens=150,
                cache_read_tokens=40,
                cache_creation_tokens=5,
            )
        ],
    )
    data.update(overrides)
    baseline = UtilityBaseline.model_validate(data)
    path.write_text(baseline.model_dump_json(), encoding="utf-8")
    return path


def test_priced_baseline_uses_worker_categories_once_and_blocks_unknown_measurements(tmp_path: Path) -> None:
    """Exposure includes overhead and fallback, reprices cache categories, and excludes coder subagents."""
    baseline_dir = tmp_path / "baselines"
    baseline_dir.mkdir()
    _write_baseline(baseline_dir / "FEAT-1048.json")
    exposure, allowance = _price_utility_exposure(baseline_dir, "FEAT-1048", "nova", "zai.glm-4.7-flash", "abc")

    calculator = CostCalculator()
    expected_allowance = round(
        calculator.price_call(
            provider="anthropic",
            model="claude-3-5-sonnet",
            input_tokens=1_100,
            output_tokens=500,
            cached_input_tokens=100,
            cache_creation_tokens=20,
        ).usd
        * 1_000_000
    )
    expected_overhead = round(
        calculator.price_call(
            provider="anthropic",
            model="claude-3-5-sonnet",
            input_tokens=250,
            output_tokens=100,
            cached_input_tokens=50,
            cache_creation_tokens=10,
        ).usd
        * 1_000_000
    )
    expected_fallback = round(
        calculator.price_call(
            provider="anthropic",
            model="claude-3-5-sonnet",
            input_tokens=340,
            output_tokens=150,
            cached_input_tokens=40,
            cache_creation_tokens=5,
        ).usd
        * 1_000_000
    )
    delegated = calculator.price_call(
        provider="aws.bedrock", model="zai.glm-4.7-flash", input_tokens=1_027, output_tokens=1_500
    )
    assert allowance == expected_allowance == 10_605
    assert exposure == expected_overhead + expected_fallback + round(delegated.usd * 1_000_000) == 6_005

    cases = (
        {"comparable": False},
        {"baseline": []},
        {
            "baseline": [
                UtilityUsageRow(
                    role="worker",
                    provider="anthropic",
                    model="missing-model",
                    input_tokens=1,
                    output_tokens=1,
                    cache_read_tokens=0,
                    cache_creation_tokens=0,
                )
            ]
        },
        {
            "baseline": [
                UtilityUsageRow(
                    role="worker",
                    provider="anthropic",
                    model="claude-3-5-sonnet",
                    input_tokens=None,
                    output_tokens=1,
                    cache_read_tokens=0,
                    cache_creation_tokens=0,
                )
            ]
        },
    )
    for index, overrides in enumerate(cases):
        case_dir = tmp_path / f"case-{index}"
        case_dir.mkdir()
        _write_baseline(case_dir / "FEAT-1048.json", **overrides)
        with pytest.raises(_UtilityFallback) as error:
            _price_utility_exposure(case_dir, "FEAT-1048", "nova", "zai.glm-4.7-flash", "abc")
        assert error.value.reason == "budget_unverified"
