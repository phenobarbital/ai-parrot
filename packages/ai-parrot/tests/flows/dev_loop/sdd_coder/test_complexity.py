"""Tests for deterministic complexity evaluation."""

import json
from typing import Dict, List, Optional

import pytest
from pydantic import ValidationError

from parrot.flows.dev_loop.sdd_coder.complexity import (
    ComplexityContractError,
    _canonical_hash,
    _normalize_path,
    evaluate_complexity,
    parse_complexity_contract,
)
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityContract,
    ComplexityEvidence,
    ComplexityPolicy,
    ComplexityTarget,
    MetricEvidence,
)


class TestPathNormalization:
    """Test path normalization functionality."""

    def test_normalize_simple_path(self):
        """Test normalizing a simple path."""
        assert _normalize_path("packages/ai-parrot/src/file.py") == "packages/ai-parrot/src/file.py"

    def test_normalize_with_current_dir(self):
        """Test normalizing path with current directory components."""
        assert _normalize_path("./packages/ai-parrot/src/file.py") == "packages/ai-parrot/src/file.py"
        assert _normalize_path("././packages/ai-parrot/src/file.py") == "packages/ai-parrot/src/file.py"

    def test_normalize_with_multiple_slashes(self):
        """Test normalizing path with multiple slashes."""
        assert _normalize_path("packages//ai-parrot///src/file.py") == "packages/ai-parrot/src/file.py"

    def test_normalize_remove_trailing_slash(self):
        """Test removing trailing slash."""
        assert _normalize_path("packages/ai-parrot/src/") == "packages/ai-parrot/src"

    def test_reject_absolute_paths(self):
        """Test rejecting absolute paths."""
        with pytest.raises(ComplexityContractError):
            _normalize_path("/absolute/path/file.py")

        with pytest.raises(ComplexityContractError):
            _normalize_path("C:/windows/path/file.py")

    def test_reject_escape_sequences(self):
        """Test rejecting escape sequences."""
        with pytest.raises(ComplexityContractError):
            _normalize_path("../escape/path/file.py")

    def test_reject_glob_patterns(self):
        """Test rejecting glob patterns."""
        with pytest.raises(ComplexityContractError):
            _normalize_path("packages/*/file.py")

        with pytest.raises(ComplexityContractError):
            _normalize_path("packages/file?.py")

        with pytest.raises(ComplexityContractError):
            _normalize_path("packages/file[0-9].py")


class TestContractParsing:
    """Test complexity contract parsing."""

    def test_parse_valid_contract(self):
        """Test parsing a valid complexity contract."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py",
      "action": "CREATE"
    },
    {
      "path": "./packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py",
      "action": "create"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterConfig",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/task_scheduler.py#TaskRef"
  ]
}
```
"""
        contract = parse_complexity_contract(task_text)
        assert contract.schema_version == 1
        assert len(contract.targets) == 2
        assert contract.targets[0].path == "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py"
        assert contract.targets[0].action == "CREATE"
        assert contract.targets[1].path == "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py"
        assert contract.targets[1].action == "CREATE"
        assert len(contract.contract_symbols) == 2

    def test_parse_contract_missing_section_is_legacy_not_invalid(self):
        """A missing '## Complexity Contract' section is a LEGACY task, not an
        invalid one (spec §2/AC12: "Legacy tasks without this section remain
        parseable ... yield unknown symbol coverage"). No exception; targets
        empty (no Files to Create/Modify table either here), contract_symbols
        is explicitly None (legacy/unknown coverage), not an empty tuple."""
        task_text = """
## Some Other Section

This is not a complexity contract.
"""
        contract = parse_complexity_contract(task_text)
        assert contract.targets == ()
        assert contract.contract_symbols is None

    def test_parse_contract_missing_section_falls_back_to_files_table(self):
        """A legacy task's targets come from its '## Files to Create / Modify'
        table (every task, old or new, has one) when no Complexity Contract
        section exists."""
        task_text = """
## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `pkg/new_module.py` | CREATE | New module |
| `pkg/existing.py` | MODIFY | Add import |

## Acceptance Criteria

- [ ] Something
"""
        contract = parse_complexity_contract(task_text)
        assert contract.contract_symbols is None
        targets_by_path = {t.path: t.action for t in contract.targets}
        assert targets_by_path == {
            "pkg/new_module.py": "CREATE",
            "pkg/existing.py": "MODIFY",
        }

    def test_parse_contract_invalid_json(self):
        """Test parsing contract with invalid JSON."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "file.py",
      "action": "CREATE"
    ,
  ]
}
```
"""
        with pytest.raises(ComplexityContractError, match="Invalid JSON"):
            parse_complexity_contract(task_text)

    def test_parse_contract_wrong_schema_version(self):
        """Test parsing contract with wrong schema version."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 2,
  "targets": []
}
```
"""
        with pytest.raises(ComplexityContractError, match="Unsupported schema version"):
            parse_complexity_contract(task_text)

    def test_parse_contract_missing_targets(self):
        """Test parsing contract missing targets."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1
}
```
"""
        with pytest.raises(ComplexityContractError, match="Missing targets"):
            parse_complexity_contract(task_text)

    def test_parse_contract_target_missing_fields(self):
        """Test parsing contract with target missing required fields."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "file.py"
    }
  ]
}
```
"""
        with pytest.raises(ComplexityContractError, match="Target missing path or action"):
            parse_complexity_contract(task_text)

    def test_parse_contract_invalid_action(self):
        """Test parsing contract with invalid action."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "file.py",
      "action": "DELETE"
    }
  ]
}
```
"""
        with pytest.raises(ComplexityContractError, match="Invalid action"):
            parse_complexity_contract(task_text)

    def test_parse_contract_invalid_path(self):
        """Test parsing contract with invalid path."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "../invalid/path.py",
      "action": "CREATE"
    }
  ]
}
```
"""
        with pytest.raises(ComplexityContractError, match="Invalid path components"):
            parse_complexity_contract(task_text)

    def test_parse_contract_null_symbols(self):
        """Test parsing contract with null contract_symbols."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "file.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": null
}
```
"""
        contract = parse_complexity_contract(task_text)
        assert contract.contract_symbols is None

    def test_parse_contract_empty_symbols(self):
        """Test parsing contract with empty contract_symbols."""
        task_text = """
## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "file.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```
"""
        contract = parse_complexity_contract(task_text)
        assert contract.contract_symbols == ()


class TestCanonicalHash:
    """Test canonical hash functionality."""

    def test_canonical_hash_dict(self):
        """Test canonical hash of dictionary."""
        data1 = {"b": 2, "a": 1}
        data2 = {"a": 1, "b": 2}
        # Should produce same hash regardless of key order
        assert _canonical_hash(data1) == _canonical_hash(data2)

    def test_canonical_hash_nested(self):
        """Test canonical hash of nested structure."""
        data1 = {"a": {"c": 3, "b": 2}, "d": 4}
        data2 = {"d": 4, "a": {"b": 2, "c": 3}}
        # Should produce same hash regardless of key order
        assert _canonical_hash(data1) == _canonical_hash(data2)


class TestComplexityEvaluation:
    """Test complexity evaluation."""

    @pytest.fixture
    def sample_policy(self) -> ComplexityPolicy:
        """Create a sample complexity policy."""
        return ComplexityPolicy()

    @pytest.fixture
    def sample_contract(self) -> ComplexityContract:
        """Create a sample complexity contract."""
        return ComplexityContract(
            schema_version=1,
            targets=(
                ComplexityTarget(
                    path="packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py", action="CREATE"
                ),
            ),
            contract_symbols=None,
        )

    @pytest.fixture
    def base_evidence(self, sample_contract: ComplexityContract) -> ComplexityEvidence:
        """Create base evidence fixture."""
        return ComplexityEvidence(
            task_id="TASK-1234",
            contract=sample_contract,
            metrics={},
            head_sha="abc123",
            task_sha256="task_hash",
            index_sha256="index_hash",
            policy_sha256="policy_hash",
            target_hashes={"packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py": None},
            wiki_evidence_hashes={},
            collector_versions={},
            details={},
        )

    def test_evaluate_standard_task(self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy):
        """Test evaluating a standard complexity task."""
        # All metrics below threshold
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(state="ok", value=5, reason="Low complexity", source="ruff"),
            "blast_symbols": MetricEvidence(state="ok", value=10, reason="Moderate symbols", source="wikitoolkit"),
            "weighted_files": MetricEvidence(state="ok", value=2, reason="Few files", source="task_parser"),
            "modules": MetricEvidence(state="ok", value=1, reason="Single module", source="task_parser"),
            "acceptance_criteria": MetricEvidence(state="ok", value=3, reason="Few criteria", source="task_parser"),
            "downstream_tasks": MetricEvidence(state="ok", value=1, reason="Few dependencies", source="task_parser"),
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "standard"
        assert assessment.total_points < sample_policy.score_threshold
        assert "score_below_threshold" in assessment.reason_codes

    def test_evaluate_complex_task_score_threshold(
        self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy
    ):
        """Test evaluating a complex task based on score threshold."""
        # Metrics that sum to meet or exceed threshold
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(
                state="ok", value=15, reason="High complexity", source="ruff"
            ),  # 2 points (above band 11-21)
            "blast_symbols": MetricEvidence(
                state="ok", value=20, reason="Many symbols", source="wikitoolkit"
            ),  # 2 points (above band 10-30)
            "weighted_files": MetricEvidence(
                state="ok", value=6, reason="Many files", source="task_parser"
            ),  # 2 points (above band 4-8)
            "modules": MetricEvidence(
                state="ok", value=2, reason="Multiple modules", source="task_parser"
            ),  # 1 point (above band 2-3)
            "acceptance_criteria": MetricEvidence(
                state="ok", value=7, reason="Many criteria", source="task_parser"
            ),  # 2 points (above band 5-8)
            # downstream_tasks is evidence-only under the default v2 policy
            # (FEAT-1040 G2): collected but never scored, so it contributes
            # nothing to this sum.
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "complex"
        assert assessment.total_points >= sample_policy.score_threshold
        assert "score_threshold_met" in assessment.reason_codes

    def test_evaluate_complex_task_hard_limit_cyclomatic(
        self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy
    ):
        """Test evaluating a complex task based on cyclomatic hard limit."""
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(
                state="ok", value=25, reason="Very high complexity", source="ruff"
            ),  # Exceeds hard limit of 21
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "complex"
        assert "hard_limit_cyclomatic_max" in assessment.reason_codes

    def test_evaluate_complex_task_hard_limit_blast(
        self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy
    ):
        """Test evaluating a complex task based on blast symbols hard limit."""
        metrics: Dict[str, MetricEvidence] = {
            "blast_symbols": MetricEvidence(
                state="ok", value=35, reason="Very many symbols", source="wikitoolkit"
            ),  # Exceeds hard limit of 30
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "complex"
        assert "hard_limit_blast_symbols" in assessment.reason_codes

    def test_custom_policy_can_still_score_downstream(
        self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy
    ):
        """A custom policy that still declares the downstream band, hard limit
        and two-point threshold keeps the old behaviour (FEAT-1040 G2: leaving
        the key out of `bands` is the opt-out mechanism, not a policy flag)."""
        custom_policy = ComplexityPolicy(
            bands={
                "cyclomatic_max": (0, 10),
                "blast_symbols": (0, 9),
                "weighted_files": (0, 3),
                "modules": (0, 1),
                "acceptance_criteria": (0, 4),
                "downstream_tasks": (0, 1),
            },
            hard_limits={
                "cyclomatic_max": 21,
                "blast_symbols": 30,
                "downstream_tasks": 5,
            },
            two_point_thresholds={
                "cyclomatic_max": 21,
                "blast_symbols": 30,
                "weighted_files": 8,
                "modules": 3,
                "acceptance_criteria": 8,
                "downstream_tasks": 5,
            },
        )
        metrics: Dict[str, MetricEvidence] = {
            "downstream_tasks": MetricEvidence(
                state="ok", value=7, reason="Many dependencies", source="task_parser"
            ),  # Exceeds hard limit of 5
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, custom_policy)

        assert assessment.classification == "complex"
        assert "hard_limit_downstream_tasks" in assessment.reason_codes

    @pytest.mark.parametrize("state", ["ok", "unknown", "missing"])
    def test_downstream_never_changes_classification(
        self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy, state: str
    ):
        """AC5: under the default (v2) policy no `downstream_tasks` value or
        state changes the classification -- a high value, an `unknown` state
        and a missing key each leave a low-score task `standard`, because the
        metric is evidence-only (not in `policy.bands`)."""
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(state="ok", value=5, reason="Low complexity", source="ruff"),
            "blast_symbols": MetricEvidence(state="ok", value=10, reason="Moderate symbols", source="wikitoolkit"),
            "weighted_files": MetricEvidence(state="ok", value=2, reason="Few files", source="task_parser"),
            "modules": MetricEvidence(state="ok", value=1, reason="Single module", source="task_parser"),
            "acceptance_criteria": MetricEvidence(state="ok", value=3, reason="Few criteria", source="task_parser"),
        }
        if state == "ok":
            metrics["downstream_tasks"] = MetricEvidence(
                state="ok", value=22, reason="Many dependencies", source="dependency_collector"
            )
        elif state == "unknown":
            metrics["downstream_tasks"] = MetricEvidence(
                state="unknown", value=None, reason="Dependency graph invalid", source="dependency_collector"
            )
        # state == "missing": no downstream_tasks key at all.

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "standard"
        assert "downstream_tasks" not in assessment.component_points
        # AC6: the evidence still records the collected value.
        if state != "missing":
            assert "downstream_tasks" in assessment.evidence.metrics

    def test_evaluate_unknown_task(self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy):
        """Test evaluating a task with unknown metrics."""
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(state="unknown", value=None, reason="Tool failed", source="ruff"),
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "unknown"
        assert "metric_unknown" in assessment.reason_codes

    def test_evaluate_not_applicable_metrics(self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy):
        """A task where every metric is explicitly recorded (not_applicable
        where genuinely inapplicable, ok/0 elsewhere) is standard, not
        unknown. A metric ABSENT from evidence.metrics entirely -- which a
        correctly-run collector never produces -- is a distinct, defensive
        "cannot determine" case that evaluate_complexity treats as unknown
        (see test_evaluate_missing_metric_key_is_unknown_not_zero below)."""
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(
                state="not_applicable", value=None, reason="Not a code task", source="ruff"
            ),
            "blast_symbols": MetricEvidence(
                state="not_applicable", value=None, reason="No contract symbols", source="wiki_collector"
            ),
            "weighted_files": MetricEvidence(state="ok", value=0, reason="No targets", source="scope_collector"),
            "modules": MetricEvidence(state="ok", value=0, reason="No targets", source="scope_collector"),
            "acceptance_criteria": MetricEvidence(state="ok", value=0, reason="No criteria", source="scope_collector"),
            "downstream_tasks": MetricEvidence(
                state="ok", value=0, reason="No dependents", source="dependency_collector"
            ),
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "standard"
        assert assessment.component_points["cyclomatic_max"] == 0
        assert assessment.component_points["blast_symbols"] == 0

    def test_evaluate_missing_metric_key_is_unknown_not_zero(
        self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy
    ):
        """A metric key entirely absent from evidence.metrics (never produced
        by a correctly-run collect_complexity, but defended against anyway)
        must route to unknown, not silently score 0 and classify standard --
        the spec's "never fabricate a zero for missing evidence" applies to
        a missing key exactly as much as an explicit unknown state."""
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(state="ok", value=5, reason="measured", source="ruff"),
            # blast_symbols, weighted_files, modules and acceptance_criteria
            # are all absent from this dict entirely.
        }

        evidence = base_evidence.model_copy(update={"metrics": metrics})
        assessment = evaluate_complexity(evidence, sample_policy)

        assert assessment.classification == "unknown"

    def test_evaluate_boundary_values(self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy):
        """Test evaluating tasks with boundary metric values."""
        # Test boundary values for cyclomatic complexity band (11-21)
        metrics_low: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(
                state="ok", value=10, reason="Below band", source="ruff"
            ),  # 0 points (below 11)
        }

        evidence_low = base_evidence.model_copy(update={"metrics": metrics_low})
        assessment_low = evaluate_complexity(evidence_low, sample_policy)
        assert assessment_low.component_points["cyclomatic_max"] == 0

        metrics_in_band: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(state="ok", value=15, reason="In band", source="ruff"),  # 1 point (11-21)
        }

        evidence_in_band = base_evidence.model_copy(update={"metrics": metrics_in_band})
        assessment_in_band = evaluate_complexity(evidence_in_band, sample_policy)
        assert assessment_in_band.component_points["cyclomatic_max"] == 1

        metrics_high: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(
                state="ok", value=25, reason="Above band", source="ruff"
            ),  # 2 points (above 21)
        }

        evidence_high = base_evidence.model_copy(update={"metrics": metrics_high})
        assessment_high = evaluate_complexity(evidence_high, sample_policy)
        assert assessment_high.component_points["cyclomatic_max"] == 2

    @pytest.mark.parametrize(
        "metric_name,zero_value,one_value,two_value",
        [
            ("weighted_files", 3, 7, 8),  # spec band 0-3/4-7/>=8
            ("modules", 1, 2, 3),  # spec band 0-1/2/>=3
            ("acceptance_criteria", 4, 7, 8),  # spec band 0-4/5-7/>=8
        ],
    )
    def test_evaluate_reaches_two_points_for_non_hard_limit_metrics(
        self,
        base_evidence: ComplexityEvidence,
        sample_policy: ComplexityPolicy,
        metric_name: str,
        zero_value: int,
        one_value: int,
        two_value: int,
    ):
        """weighted_files/modules/acceptance_criteria have no policy.hard_limits
        entry (only cyclomatic_max/blast_symbols force an auto-complex hard
        trigger under the default v2 policy), but the spec's own table still
        requires every scored metric to reach 2 points at its own boundary
        (policy.two_point_thresholds) -- a value at the two-point threshold
        must score 2, not get silently capped at 1 forever."""
        for value, expected_points in ((zero_value, 0), (one_value, 1), (two_value, 2)):
            metrics: Dict[str, MetricEvidence] = {
                metric_name: MetricEvidence(state="ok", value=value, reason="boundary test", source="test"),
            }
            evidence = base_evidence.model_copy(update={"metrics": metrics})
            assessment = evaluate_complexity(evidence, sample_policy)
            assert assessment.component_points[metric_name] == expected_points, (
                f"{metric_name}={value} expected {expected_points} points, got "
                f"{assessment.component_points[metric_name]}"
            )

    def test_assessment_id_consistency(self, base_evidence: ComplexityEvidence, sample_policy: ComplexityPolicy):
        """Test that identical inputs produce identical assessment IDs."""
        metrics: Dict[str, MetricEvidence] = {
            "cyclomatic_max": MetricEvidence(state="ok", value=15, reason="High complexity", source="ruff"),
        }

        evidence1 = base_evidence.model_copy(update={"metrics": metrics})
        evidence2 = base_evidence.model_copy(update={"metrics": metrics})

        assessment1 = evaluate_complexity(evidence1, sample_policy)
        assessment2 = evaluate_complexity(evidence2, sample_policy)

        assert assessment1.assessment_id == assessment2.assessment_id
