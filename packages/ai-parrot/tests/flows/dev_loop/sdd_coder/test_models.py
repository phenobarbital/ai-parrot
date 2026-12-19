import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from parrot.flows.dev_loop.sdd_coder import (
    ERROR_CODES,
    CoderError,
    CoderRunChunkArgs,
    CoderWaitArgs,
    RosterSeat,
)
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    COMPLEXITY_ERROR_CODES,
    ComplexityAssessment,
    ComplexityBlock,
    ComplexityContract,
    ComplexityEvidence,
    ComplexityPolicy,
    ComplexityTarget,
    MetricEvidence,
    StrongModelIdentity,
)
from parrot.flows.dev_loop.sdd_coder.models import (
    AttemptRecord,
    CoderFeedbackReportArgs,
    CoderPlan,
    CoderPlanArgs,
    CoderPrepareNativeArgs,
    CoderRunValidationArgs,
    ExecutionPoolView,
    ExecutionSnapshot,
    NativeObservation,
    NativePrep,
    PlannedTask,
    PoolSeatView,
    RosterConfig,
    SeatProbeResult,
    SuspendModelArgs,
    TaskResult,
    _check_uuid_optional,
)
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey, SuspensionPolicy

VALID_UUID = "11111111-1111-4111-8111-111111111111"


def test_roster_config_requires_backend_for_mcp():
    with pytest.raises(ValidationError):
        RosterSeat(label="x", kind="mcp")
    assert RosterSeat(label="h", kind="native").backend is None
    assert RosterSeat(label="q", backend="nova").kind == "mcp"


def test_roster_native_rejects_backend():
    with pytest.raises(ValidationError):
        RosterSeat(label="h", kind="native", backend="nova")


def test_recovery_resolution_new_fields_default_empty():
    from parrot.flows.dev_loop.sdd_coder.models import RecoveryPathDisposition, RecoveryResolution

    res = RecoveryResolution(
        report_ref="a" * 64,
        snapshot_digest="b" * 64,
        revision=1,
        request_id="req-00000001",
        decision="discard",
        reason="not wanted",
        review_evidence="read every page",
        paths=[RecoveryPathDisposition(path="f.py", layer="untracked", action="exclude", reason="not wanted")],
    )
    assert res.repair_unsuitable == "" and res.remaining_work == ""
    assert "recovery_route_unavailable" in ERROR_CODES
    assert "recovery_budget_exhausted" in ERROR_CODES
    CoderError(code="recovery_route_unavailable", message="m")
    CoderError(code="recovery_budget_exhausted", message="m")


def test_coder_result_error_codes_closed_set():
    with pytest.raises(ValidationError):
        CoderError(code="bogus", message="m")
    for code in ERROR_CODES:
        assert CoderError(code=code, message="m").code == code


def test_feedback_ineligible_is_a_known_error_code():
    """FEAT-1050 M3: the feedback gate's code is in the closed set."""
    assert "feedback_ineligible" in ERROR_CODES
    assert CoderError(code="feedback_ineligible", message="m").code == "feedback_ineligible"


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(feature="f", worktree="rel/path", task_ids=["TASK-1"], execution_id=VALID_UUID),
        dict(feature="f", worktree="/abs", task_ids=["nope"], execution_id=VALID_UUID),
        dict(feature="f", worktree="/abs", task_ids=["TASK-1"], execution_id=VALID_UUID, extra=1),
        dict(feature="f", worktree="/abs", task_ids=["TASK-1"], execution_id="not-a-uuid"),
    ],
)
def test_run_chunk_args_reject_bad_input(kwargs):
    with pytest.raises(ValidationError):
        CoderRunChunkArgs(**kwargs)


def test_run_chunk_args_accepts_good_input():
    args = CoderRunChunkArgs(feature="f", worktree="/abs/path", task_ids=["TASK-1", "TASK-22"], execution_id=VALID_UUID)
    assert args.task_ids == ["TASK-1", "TASK-22"]
    assert args.execution_id == VALID_UUID


def test_wait_args_cap():
    with pytest.raises(ValidationError):
        CoderWaitArgs(job_id="j", timeout_seconds=900)
    assert CoderWaitArgs(job_id="j").timeout_seconds == 120


class TestAttemptRecordTelemetryFields:
    def test_pre_feat554_kwargs_still_validate(self):
        rec = AttemptRecord(attempt=1, seat_label="qwen", started_at="2026-09-12T00:00:00+00:00")
        assert rec.attempt_uid == ""
        assert rec.turn_series == []
        assert rec.budget_report == {}
        assert rec.declared_files is None
        assert rec.declared_files_known is False
        assert rec.terminal == "completed"
        assert rec.execution_id == ""  # FEAT-559: pre-existing records still parse without one.

    def test_turn_series_accepts_unknown_usage(self):
        rec = AttemptRecord(attempt=1, seat_label="qwen", started_at="t", turn_series=[(7, None, None)])
        assert rec.turn_series[0] == (7, None, None)

    def test_nested_in_task_result(self):
        rec = AttemptRecord(attempt=1, seat_label="qwen", started_at="t")
        assert TaskResult(task_id="TASK-1", outcome="merged", attempts=[rec]).attempts[0] is rec


class TestComplexityModels:
    """Tests for complexity models (spec §2-§4)."""

    def test_metric_evidence_ok_requires_value(self):
        with pytest.raises(ValidationError, match="state 'ok' requires a value"):
            MetricEvidence(state="ok", reason="measured", source="test")
        # Valid ok state
        ev = MetricEvidence(state="ok", value=10, reason="measured", source="test")
        assert ev.value == 10

    def test_metric_evidence_not_applicable_rejects_value(self):
        with pytest.raises(ValidationError, match="state .* requires value to be None"):
            MetricEvidence(state="not_applicable", value=0, reason="not applicable", source="test")

    def test_metric_evidence_unknown_with_lower_bound(self):
        # Unknown can carry an observed lower bound via value
        ev = MetricEvidence(state="unknown", value=5, reason="tool timeout, saw at least 5", source="test")
        assert ev.state == "unknown"
        assert ev.value == 5

    def test_complexity_target_extra_fields_forbidden(self):
        with pytest.raises(ValidationError):
            ComplexityTarget(path="x.py", action="CREATE", extra="forbidden")

    def test_complexity_contract_schema_version_must_be_1(self):
        contract = ComplexityContract(
            targets=(ComplexityTarget(path="x.py", action="CREATE"),),
            contract_symbols=("sym:x#Y",),
        )
        assert contract.schema_version == 1
        # Cannot set other schema versions
        with pytest.raises(ValidationError):
            ComplexityContract(schema_version=2, targets=())

    def test_complexity_contract_symbols_none_vs_empty(self):
        # None means legacy missing coverage
        contract_none = ComplexityContract(targets=(), contract_symbols=None)
        assert contract_none.contract_symbols is None
        # Empty tuple is explicit declaration
        contract_empty = ComplexityContract(targets=(), contract_symbols=())
        assert contract_empty.contract_symbols == ()

    def test_complexity_policy_default_bands_match_spec(self):
        policy = ComplexityPolicy()
        # Verify spec §2 default bands (v2: downstream_tasks is evidence-only,
        # no longer a scored metric -- FEAT-1040 G2/AC5-AC6).
        assert policy.bands["cyclomatic_max"] == (0, 10)
        assert policy.bands["blast_symbols"] == (0, 9)
        assert policy.bands["weighted_files"] == (0, 3)
        assert policy.bands["modules"] == (0, 1)
        assert policy.bands["acceptance_criteria"] == (0, 4)
        assert "downstream_tasks" not in policy.bands
        assert "downstream_tasks" not in policy.two_point_thresholds
        assert policy.version == "v2"

    def test_complexity_policy_default_hard_limits_match_spec(self):
        policy = ComplexityPolicy()
        # Verify spec §2 hard limits (v2: no downstream hard trigger).
        assert policy.hard_limits["cyclomatic_max"] == 21
        assert policy.hard_limits["blast_symbols"] == 30
        assert "downstream_tasks" not in policy.hard_limits

    def test_complexity_policy_rejects_negative_bands(self):
        with pytest.raises(ValidationError, match="negative bound"):
            ComplexityPolicy(bands={"cyclomatic_max": (-1, 10)})

    def test_complexity_policy_rejects_non_ascending_bands(self):
        with pytest.raises(ValidationError, match="non-ascending"):
            ComplexityPolicy(bands={"cyclomatic_max": (15, 10)})

    def test_complexity_policy_rejects_unknown_hard_limit_key(self):
        with pytest.raises(ValidationError, match="unknown metric"):
            ComplexityPolicy(hard_limits={"unknown_metric": 10})

    def test_complexity_policy_rejects_non_positive_hard_limit(self):
        with pytest.raises(ValidationError, match="must be positive"):
            ComplexityPolicy(hard_limits={"cyclomatic_max": 0})

    def test_complexity_policy_rejects_ambiguous_model_mapping(self):
        with pytest.raises(ValidationError, match="ambiguous model mapping"):
            ComplexityPolicy(
                strong_models=(
                    StrongModelIdentity(canonical_model="gpt-5.6-terra", backend="codex", model="gpt-5.6-terra"),
                    StrongModelIdentity(canonical_model="other", backend="codex", model="gpt-5.6-terra"),
                )
            )

    def test_complexity_policy_accepts_valid_model_mapping(self):
        policy = ComplexityPolicy(
            strong_models=(
                StrongModelIdentity(canonical_model="gpt-5.6-terra", backend="codex", model="gpt-5.6-terra"),
                StrongModelIdentity(canonical_model="sonnet-5", backend="claude", model="sonnet-5"),
            )
        )
        assert len(policy.strong_models) == 2

    def test_complexity_evidence_validates_create_hashes(self):
        contract = ComplexityContract(targets=(ComplexityTarget(path="new.py", action="CREATE"),))
        # Missing CREATE hash should fail
        with pytest.raises(ValidationError, match="CREATE target .* missing"):
            ComplexityEvidence(
                task_id="TASK-1",
                contract=contract,
                metrics={},
                head_sha="abc",
                task_sha256="abc",
                index_sha256="abc",
                policy_sha256="abc",
                target_hashes={},  # Missing for CREATE
                wiki_evidence_hashes={},
                collector_versions={},
                details={},
            )
        # None is explicit absence for CREATE
        evidence = ComplexityEvidence(
            task_id="TASK-1",
            contract=contract,
            metrics={},
            head_sha="abc",
            task_sha256="abc",
            index_sha256="abc",
            policy_sha256="abc",
            target_hashes={"new.py": None},
            wiki_evidence_hashes={},
            collector_versions={},
            details={},
        )
        assert evidence.target_hashes["new.py"] is None

    def test_complexity_assessment_freezes_evidence(self):
        """Mutation of caller-owned input cannot change an assessment snapshot."""
        contract = ComplexityContract(targets=())
        evidence = ComplexityEvidence(
            task_id="TASK-1",
            contract=contract,
            metrics={},
            head_sha="abc",
            task_sha256="abc",
            index_sha256="abc",
            policy_sha256="abc",
            target_hashes={},
            wiki_evidence_hashes={},
            collector_versions={},
            details={},
        )
        assessment = ComplexityAssessment(
            policy_version="v1",
            task_id="TASK-1",
            classification="standard",
            total_points=0,
            component_points={},
            reason_codes=(),
            evidence=evidence,
            assessment_id="test-id",
        )
        # Mutate original evidence
        evidence.metrics["test"] = MetricEvidence(state="ok", value=1, reason="x", source="y")
        # Assessment's evidence should be unchanged (frozen)
        assert "test" not in assessment.evidence.metrics

    def test_complexity_assessment_is_frozen(self):
        """issue:7fb9a3a2edb4 — immutability is the model config, not a validator."""
        contract = ComplexityContract(targets=())
        evidence = ComplexityEvidence(
            task_id="TASK-1",
            contract=contract,
            metrics={},
            head_sha="abc",
            task_sha256="abc",
            index_sha256="abc",
            policy_sha256="abc",
            target_hashes={},
            wiki_evidence_hashes={},
            collector_versions={},
            details={},
        )
        assessment = ComplexityAssessment(
            policy_version="v1",
            task_id="TASK-1",
            classification="standard",
            total_points=0,
            component_points={},
            reason_codes=(),
            evidence=evidence,
            assessment_id="test-id",
        )
        assert ComplexityAssessment.model_config["frozen"] is True
        with pytest.raises(ValidationError):
            assessment.assessment_id = "other"
        with pytest.raises(ValidationError):
            assessment.evidence = evidence
        # A derived copy is still the supported way to change one field.
        assert assessment.model_copy(update={"assessment_id": "x"}).assessment_id == "x"

    def test_complexity_error_codes_subset_of_error_codes(self):
        """issue:acaba20fe760 — the two sets can never drift apart silently."""
        assert COMPLEXITY_ERROR_CODES <= ERROR_CODES
        # And the union is the real source, not a hand-copied list.
        for code in COMPLEXITY_ERROR_CODES:
            assert CoderError(code=code, message="m").code == code

    def test_complexity_block_error_codes_in_error_codes_set(self):
        """Every new complexity error code validates and unknown codes remain rejected."""
        new_codes = [
            "complexity_contract_invalid",
            "complexity_plan_stale",
            "complex_model_unavailable",
            "complexity_audit_failed",
        ]
        for code in new_codes:
            assert code in ERROR_CODES
            block = ComplexityBlock(
                task_id="TASK-1",
                assessment_id="assess-1",
                code=code,
                message="test",
            )
            assert block.code == code
        # Unknown code should still be rejected
        with pytest.raises(ValidationError, match="unknown error code"):
            ComplexityBlock(task_id="TASK-1", code="unknown_code", message="test")


class TestBackwardCompatibility:
    """Backward compatibility tests for old payloads."""

    def test_roster_config_without_complexity_field(self):
        """Old roster config without complexity field should deserialize."""
        # Simulate old JSON without complexity field
        old_json = '{"seats": [{"label": "test", "kind": "native"}]}'
        config = RosterConfig.model_validate_json(old_json)
        assert config.complexity is not None  # Gets default
        assert config.complexity.version == "v2"

    def test_planned_task_without_assessment_id(self):
        """Old planned task without assessment_id should deserialize."""
        old_json = '{"task_id": "TASK-1", "task_file": "x.md", "seat_label": "s1"}'
        task = PlannedTask.model_validate_json(old_json)
        assert task.assessment_id == ""

    def test_attempt_record_without_assessment_id(self):
        """Old attempt record without assessment_id should deserialize."""
        old_json = '{"attempt": 1, "seat_label": "s1", "started_at": "2026-01-01T00:00:00Z"}'
        rec = AttemptRecord.model_validate_json(old_json)
        assert rec.assessment_id == ""

    def test_native_prep_without_assessment_id(self):
        """Old native prep without assessment_id should deserialize."""
        old_json = (
            '{"task_id": "TASK-1", "task_file": "x.md", "branch": "b", "worktree_path": "/tmp/wt", "seat_label": "s1"}'
        )
        prep = NativePrep.model_validate_json(old_json)
        assert prep.assessment_id == ""

    def test_coder_plan_without_assessments_and_blocks(self):
        """Old coder plan without assessments/routing_blocks should deserialize."""
        old_json = '{"feature_id": "F1", "feature": "feat", "feature_branch": "feat-F1", "index_path": "idx.json", "pending": [], "blocked": [], "chunks": [], "roster": [], "orphan_branches": []}'
        plan = CoderPlan.model_validate_json(old_json)
        assert plan.assessments == {}
        assert plan.routing_blocks == []

    def test_new_fields_survive_json_round_trip(self):
        """New fields survive JSON serialization/deserialization."""
        config = RosterConfig(seats=[RosterSeat(label="s1", kind="native")])
        json_str = config.model_dump_json()
        restored = RosterConfig.model_validate_json(json_str)
        assert restored.complexity.version == "v2"
        assert restored.complexity.score_threshold == 5

        task = PlannedTask(task_id="TASK-1", task_file="x.md", seat_label="s1", assessment_id="assess-1")
        json_str = task.model_dump_json()
        restored = PlannedTask.model_validate_json(json_str)
        assert restored.assessment_id == "assess-1"

        rec = AttemptRecord(attempt=1, seat_label="s1", started_at="t", assessment_id="assess-1")
        json_str = rec.model_dump_json()
        restored = AttemptRecord.model_validate_json(json_str)
        assert restored.assessment_id == "assess-1"

        prep = NativePrep(
            task_id="TASK-1",
            task_file="x.md",
            branch="b",
            worktree_path="/tmp/wt",
            seat_label="s1",
            assessment_id="assess-1",
        )
        json_str = prep.model_dump_json()
        restored = NativePrep.model_validate_json(json_str)
        assert restored.assessment_id == "assess-1"


def test_task_result_accepts_not_dispatched_with_no_synthetic_attempt():
    """FEAT-559: a task that lost its seat before admission is `not_dispatched`, never a fake attempt."""
    result = TaskResult(
        task_id="TASK-1", outcome="not_dispatched", diagnostics="not_dispatched: seat suspended before admission"
    )
    assert result.outcome == "not_dispatched"
    assert result.attempts == []


def test_roster_config_default_suspension_policy():
    """FEAT-559: every roster carries a usable default cooldown/summary-budget policy."""
    cfg = RosterConfig(seats=[RosterSeat(label="q", backend="nova")])
    assert cfg.suspension_policy == SuspensionPolicy()


def test_seat_probe_result_records_failed_primary_probe_metadata():
    """A primary probe can fail (structured metadata) while a configured fallback still succeeds."""
    result = SeatProbeResult(
        label="q",
        kind="mcp",
        backend="nova",
        available=True,
        model_used="qwen-fallback",
        fallback_used=True,
        probe_uid="probe-1",
        probe_observed_at="2026-09-16T00:00:00+00:00",
        probe_duration_s=1.2,
        probe_exception_class="TimeoutError",
    )
    assert result.available is True
    assert result.fallback_used is True
    assert result.probe_exception_class == "TimeoutError"


class TestExecutionModels:
    """FEAT-559 `ExecutionPoolView`/`PoolSeatView`/`ExecutionSnapshot` contracts."""

    def test_execution_models_reject_invalid_uuid_and_extra_fields(self):
        with pytest.raises(ValidationError):
            ExecutionPoolView(
                execution_id="not-a-uuid", feature_id="FEAT-559", worktree_path="/abs", status="active", generation=0
            )
        with pytest.raises(ValidationError):
            ExecutionSnapshot(
                execution_id="not-a-uuid",
                feature_id="FEAT-559",
                worktree_path="/abs",
                roster_fingerprint="fp",
                status="active",
                generation=0,
            )
        with pytest.raises(ValidationError):
            ExecutionPoolView(
                execution_id=VALID_UUID,
                feature_id="FEAT-559",
                worktree_path="/abs",
                status="active",
                generation=0,
                extra_field="nope",
            )
        with pytest.raises(ValidationError):
            PoolSeatView(label="q", kind="mcp", extra_field="nope")

        seat = PoolSeatView(
            label="q",
            kind="mcp",
            backend="nova",
            configured_model="qwen",
            resolved_key=ModelKey(backend="nova", model="qwen"),
            available=True,
        )
        view = ExecutionPoolView(
            execution_id=VALID_UUID,
            feature_id="FEAT-559",
            worktree_path="/abs",
            status="active",
            generation=0,
            seats=[seat],
        )
        assert view.seats[0].resolved_key.model == "qwen"

    def test_missing_execution_rejected_by_scoped_args(self):
        """Seven scoped tool schemas require execution_id; feedback_report never does (AC-1, AC-15)."""
        with pytest.raises(ValidationError):
            CoderPlanArgs(feature="f", worktree="/abs")
        with pytest.raises(ValidationError):
            CoderRunChunkArgs(feature="f", worktree="/abs", task_ids=["TASK-1"])
        with pytest.raises(ValidationError):
            CoderPrepareNativeArgs(feature="f", worktree="/abs", task_id="TASK-1")
        with pytest.raises(ValidationError):
            SuspendModelArgs(attempt_uid="a1", reason="timeout")
        with pytest.raises(ValidationError):
            CoderPlanArgs(feature="f", worktree="/abs", execution_id="not-a-uuid")

        good = CoderPlanArgs(feature="f", worktree="/abs", execution_id=VALID_UUID)
        assert good.execution_id == VALID_UUID

        # A repository-wide feedback report never starts or requires an execution.
        report_args = CoderFeedbackReportArgs(feature="f", worktree="/abs")
        assert report_args.feature == "f"
        assert not hasattr(report_args, "execution_id")


class TestValidationVerdictModels:
    """FEAT-709 TASK-4531: verdict mirror, outcome and defaulted fields."""

    def test_from_kernel_round_trips(self):
        from parrot.flows.dev_loop.sdd_coder.models import ValidationVerdictModel
        from parrot.flows.dev_loop.test_scope.datatypes import Failure, RunnerSummary, ValidationVerdict
        from parrot.flows.dev_loop.test_scope.verdict import verdict_to_json

        kernel = ValidationVerdict(
            schema=1,
            status="failed",
            tier="task",
            runners=(RunnerSummary("pytest", "s", 3, 2, 1, 0, 0, 0, 1.5, 1, "failed"),),
            failures=(Failure("pytest", "t.py::x", "new_red", "boom"),),
            notes=("n",),
        )
        model = ValidationVerdictModel.from_kernel(kernel)
        assert model.schema_version == 1
        assert model.failures[0].verdict == "new_red"
        assert model.model_dump(by_alias=True) == verdict_to_json(kernel)

    def test_new_fields_default(self):
        from parrot.flows.dev_loop.models import TaskScopedBrief
        from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord, RunnerConfig, TaskResult

        result = TaskResult(task_id="TASK-1", outcome="validation_failed")
        assert result.validation is None
        assert AttemptRecord(attempt=1, seat_label="s", started_at="t").validation_status == ""
        assert RunnerConfig().gate_overall_timeout_s == 600
        assert RunnerConfig().same_seat_repair is True
        assert "validation_verdict" in TaskScopedBrief.model_fields


# ---------------------------------------------------------------------------
# FEAT-736 / TASK-4673 -- brief task ids and tier='task' (issue:0ea4f0acaefd,
# issue:146f4be4ee6d). A brief's tasks carry local, unreserved ids
# `HOTFIX-<KEY>-<n>` (scripts/sdd/brief_meta.brief_task_id); the key 'CS-228'
# below ends in digits on purpose -- that is the regex-backtracking case.
# ---------------------------------------------------------------------------

BRIEF_TASK_ID = "HOTFIX-CS-228-1"

_BAD_TASK_IDS = [
    "nope",
    "HOTFIX-1",
    "HOTFIX--1",
    "HOTFIX-CS-228-",
    "HOTFIX-CS-228-123456",
    "TASK-123456",
    "hotfix-cs-228-1",
    "BRIEF-CS-228",
]


def _validation_args(**overrides):
    """Build a minimal valid CoderRunValidationArgs payload, overridable per test."""
    payload = dict(
        feature="BRIEF-CS-228",
        worktree="/abs/path",
        execution_id=VALID_UUID,
        task_ids=[BRIEF_TASK_ID],
        tier="merge",
        timeout_seconds=600,
        request_id="req-1",
    )
    payload.update(overrides)
    return payload


def test_chunk_args_accept_brief_task_ids():
    args = CoderRunChunkArgs(
        feature="BRIEF-CS-228", worktree="/abs/path", task_ids=[BRIEF_TASK_ID], execution_id=VALID_UUID
    )
    assert args.task_ids == [BRIEF_TASK_ID]


def test_prepare_native_accepts_brief_task_id():
    args = CoderPrepareNativeArgs(
        feature="BRIEF-CS-228", worktree="/abs/path", task_id="HOTFIX-CS-228-12", execution_id=VALID_UUID
    )
    assert args.task_id == "HOTFIX-CS-228-12"


@pytest.mark.parametrize("task_id", ["HOTFIX-CS-228-1", "HOTFIX-CS-228-99999", "HOTFIX-a-1", "TASK-1"])
def test_brief_key_ending_in_digits(task_id):
    """A brief key may itself end in digits; the trailing -<n> anchor must still bind."""
    args = CoderRunChunkArgs(feature="BRIEF-CS-228", worktree="/abs/path", task_ids=[task_id], execution_id=VALID_UUID)
    assert args.task_ids == [task_id]


@pytest.mark.parametrize("bad", _BAD_TASK_IDS)
def test_task_id_still_rejects_foreign_ids(bad):
    with pytest.raises(ValidationError):
        CoderRunChunkArgs(feature="f", worktree="/abs", task_ids=[bad], execution_id=VALID_UUID)


def test_native_observation_accepts_brief_task_id():
    from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef

    evidence = EvidenceRef(
        artifact_id="a1",
        sha256="0" * 64,
        relative_path="x.json",
        size_bytes=1,
        media_type="application/json",
    )
    obs = NativeObservation(
        event_id="e1",
        task_id=BRIEF_TASK_ID,
        attempt_uid=VALID_UUID,
        agent_id="seat-1",
        observed_at=datetime(2026, 10, 24, tzinfo=timezone.utc),
        kind="dispatched",
        evidence_ref=evidence,
    )
    assert obs.task_id == BRIEF_TASK_ID


def test_run_validation_args_accept_task_tier():
    args = CoderRunValidationArgs(**_validation_args(tier="task", attempt_uid=VALID_UUID))
    assert args.tier == "task"
    assert args.attempt_uid == VALID_UUID


def test_run_validation_args_tier_task_without_attempt_uid_parses():
    """The schema must NOT duplicate the engine's rule: background.py owns it."""
    args = CoderRunValidationArgs(**_validation_args(tier="task"))
    assert args.attempt_uid is None


def test_run_validation_args_reject_bad_attempt_uid():
    with pytest.raises(ValidationError):
        CoderRunValidationArgs(**_validation_args(tier="task", attempt_uid="not-a-uuid"))


def test_run_validation_args_reject_unknown_tier():
    with pytest.raises(ValidationError):
        CoderRunValidationArgs(**_validation_args(tier="whatever"))


def test_check_uuid_optional_passes_none_through():
    assert _check_uuid_optional(None) is None
    assert _check_uuid_optional(VALID_UUID) == VALID_UUID


def test_roster_seat_effort_default_none():
    assert RosterSeat(label="a", backend="codex", model="m").effort is None


@pytest.mark.parametrize("effort", ["none", "minimal", "low", "medium", "high", "xhigh", "max"])
def test_roster_seat_effort_accepts_vocabulary(effort):
    assert RosterSeat(label="a", backend="codex", model="m", effort=effort).effort == effort


def test_roster_seat_effort_rejects_unknown():
    with pytest.raises(ValidationError):
        RosterSeat(label="a", backend="codex", model="m", effort="ultra")


def test_native_seat_effort_validates_silently(caplog):
    """Native seats apply effort through NativePrep now, so configuring it is no longer a warning."""
    with caplog.at_level("WARNING"):
        seat = RosterSeat(label="h", kind="native", effort="high")
    assert seat.effort == "high" and not caplog.records


def test_native_prep_effort_defaults_none():
    from parrot.flows.dev_loop.sdd_coder.models import NativePrep

    prep = NativePrep(task_id="TASK-1", task_file="t.md", branch="b", worktree_path="/w", seat_label="h")
    assert prep.effort is None


def test_strong_model_identity_effort():
    from parrot.flows.dev_loop.sdd_coder.complexity_models import StrongModelIdentity

    ident = StrongModelIdentity(canonical_model="x", backend="codex", model="m", effort="high")
    assert ident.effort == "high"
    with pytest.raises(ValidationError):
        StrongModelIdentity(canonical_model="x", backend="codex", model="m", bogus=1)


def test_standard_seat_unavailable_is_a_known_error_code():
    """FEAT-987: the code is in both closed sets."""
    assert "standard_seat_unavailable" in ERROR_CODES
    assert "standard_seat_unavailable" in COMPLEXITY_ERROR_CODES


def test_complexity_block_accepts_standard_seat_unavailable():
    """FEAT-987: a routing block may carry the new code."""
    block = ComplexityBlock(task_id="TASK-1", code="standard_seat_unavailable", message="no plain seat")
    assert block.code == "standard_seat_unavailable"
