"""Focused runner contract tests (TASK-3533)."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.e2e.live import LIVE_BUDGET_ENV
from parrot.e2e.models import (
    E2EPlan,
    LiveBudget,
    ProcessIdentity,
    RunState,
    ScenarioSpec,
    SourceIdentity,
    TargetConfig,
)
from parrot.e2e import runner


def _plan(*scenarios: ScenarioSpec) -> E2EPlan:
    """Create a minimal valid plan for pure runner decision tests."""
    return E2EPlan(
        feature_id="FEAT-581",
        spec_path="sdd/specs/agentic-e2e-testing.spec.md",
        policy="required",
        scenarios=list(scenarios),
    )


def _scenario(**changes: object) -> ScenarioSpec:
    """Create one valid deterministic scenario with simple override support."""
    values: dict[str, object] = {
        "id": "scenario-a",
        "tier": "deterministic",
        "required": True,
        "node_ids": ["tests/e2e/test_runner.py::test_case"],
    }
    values.update(changes)
    return ScenarioSpec(**values)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("passed", ("PASS", 0, True)),
        ("failed", ("FAIL", 1, False)),
        ("xfailed", ("FAIL", 1, False)),
        ("xpassed", ("FAIL", 1, False)),
        ("skipped", ("FAIL", 1, False)),
        ("blocked", ("BLOCKED", 3, False)),
        ("missing", ("FAIL", 1, False)),
        (None, ("BLOCKED", 3, False)),
    ],
)
def test_optional_live_plan_requires_successful_proof(outcome: str | None, expected: tuple[str, int, bool]) -> None:
    """Optional plans reject missing/skipped/failed required live nodes."""
    scenario = _scenario(id="scenario-live", tier="live", node_ids=["tests/e2e/test_live.py::test_recall"])
    plan = _plan(scenario).model_copy(update={"policy": "optional"})
    results = [] if outcome is None else runner._results_for_nodes(scenario, outcome, "")

    status, exit_code, gate_satisfied = runner._verdict_status(plan, results, {}, True, None)

    assert (status, exit_code, gate_satisfied) == expected
    assert gate_satisfied is (status == "PASS")


def test_optional_live_plan_unsatisfied_cleanup_never_passes() -> None:
    """A fully passed required live node still fails when target cleanup was incomplete."""
    scenario = _scenario(id="scenario-live", tier="live", node_ids=["tests/e2e/test_live.py::test_recall"])
    plan = _plan(scenario).model_copy(update={"policy": "optional"})
    passed = runner._results_for_nodes(scenario, "passed", "")

    status, _exit_code, gate_satisfied = runner._verdict_status(plan, passed, {"run-a": False}, True, None)

    assert (status, gate_satisfied) == ("FAIL", False)


def test_required_missing_or_blocked_coverage_is_blocked() -> None:
    """Required nodes that never execute must map to the documented blocked exit."""
    scenario = _scenario()
    status, exit_code, gate_satisfied = runner._verdict_status(_plan(scenario), [], {}, True, None)

    assert (status, exit_code, gate_satisfied) == ("BLOCKED", 3, False)


def test_source_mutation_overrides_an_apparent_pass() -> None:
    """A source change during execution is evidence-invalid, never a pass."""
    scenario = _scenario()
    passed = runner._results_for_nodes(scenario, "passed", "")

    status, exit_code, gate_satisfied = runner._verdict_status(_plan(scenario), passed, {}, False, None)

    assert (status, exit_code, gate_satisfied) == ("FAIL", 4, False)


def test_live_lane_requires_opt_in_and_provider_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """No paid/live lane starts from ambient credentials or flag alone."""
    monkeypatch.delenv("PARROT_TEST_REAL_LLM", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert runner._live_enabled() is False

    monkeypatch.setenv("PARROT_TEST_REAL_LLM", "1")
    assert runner._live_enabled() is False

    monkeypatch.setenv("GOOGLE_API_KEY", "configured")
    assert runner._live_enabled() is True


def test_live_budget_context_child_env_carries_plan_budget() -> None:
    """The run context hands the validated plan budget to children through one env var (spec AC2)."""
    plan = _plan(_scenario()).model_copy(update={"budget": LiveBudget(timeout_s=90)})

    env = runner._LiveBudgetContext(plan=plan).child_env()

    assert set(env) == {LIVE_BUDGET_ENV}
    assert env[LIVE_BUDGET_ENV] == plan.budget.model_dump_json()
    assert LiveBudget.model_validate_json(env[LIVE_BUDGET_ENV]) == plan.budget
    assert LiveBudget.model_validate_json(env[LIVE_BUDGET_ENV]).timeout_s == 90


def test_unmet_prerequisite_is_recorded_as_blocked() -> None:
    """Coverage is retained as BLOCKED instead of silently dropping a scenario."""
    scenario = _scenario(prerequisites=["setup"])

    assert runner._scenario_block_reason(scenario, []) == "prerequisite_not_passed:setup"
    blocked = runner._results_for_nodes(scenario, "blocked", "prerequisite_not_passed:setup")
    assert blocked[0].outcome == "blocked"


def test_atomic_writer_creates_private_evidence_file(tmp_path: Path) -> None:
    """Evidence writes are atomically replaced and restricted to the owner."""
    evidence = tmp_path / "run" / "e2e-verdict.json"

    runner._write_json(evidence, {"run_id": "run-1"})

    assert evidence.read_text(encoding="utf-8") == '{"run_id":"run-1"}'
    assert evidence.stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_run_plan_executes_declared_nodes_and_cleans_targets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The orchestration boundary starts only selected targets and records cleanup."""
    scenario = _scenario(target_ids=["target-a"])
    plan = E2EPlan(
        feature_id="FEAT-581",
        spec_path="sdd/specs/agentic-e2e-testing.spec.md",
        policy="required",
        targets={"target-a": TargetConfig(kind="mcp-toolkit")},
        scenarios=[scenario],
    )
    identity = SourceIdentity(
        commit="a" * 40,
        manifest_sha256="a" * 64,
        spec_sha256="b" * 64,
        plan_sha256="c" * 64,
        environment_sha256="d" * 64,
        worktree=str(tmp_path.resolve()),
    )
    stopped: list[str] = []
    recorded_env: list[dict[str, str]] = []

    def fake_create_subprocess_exec(*_args: object, **kwargs: object) -> object:
        """Record the pytest child's env instead of spawning it."""
        recorded_env.append(dict(kwargs["env"]))  # type: ignore[arg-type]
        return _process_async()

    class FakeSupervisor:
        """Minimal lifecycle fake with observable start/stop calls."""

        def __init__(self, **_kwargs: object) -> None:
            self._runs: dict[str, object] = {}

        async def start(self, target_id: str, _config: TargetConfig) -> RunState:
            run_id = f"run-{target_id}"
            self._runs[run_id] = object()
            process = ProcessIdentity(pid=1, pgid=1, create_time=identity_capture_time(), boot_id="boot", owned=True)
            return RunState(
                feature_id="FEAT-581",
                run_id=run_id,
                worktree=str(tmp_path.resolve()),
                owner_id="owner-1",
                controller_identity=process,
                supervisor_identity=process,
                process_identity=process,
                target_id=target_id,
                status="ready",
                control_socket="/tmp/control",
                started_at=identity_capture_time(),
                deadline=identity_capture_time(),
                log_path="/tmp/log",
            )

        async def stop(self, run_id: str) -> RunState:
            stopped.append(run_id)
            self._runs.pop(run_id, None)
            process = ProcessIdentity(pid=1, pgid=1, create_time=identity_capture_time(), boot_id="boot", owned=True)
            return RunState(
                feature_id="FEAT-581",
                run_id=run_id,
                worktree=str(tmp_path.resolve()),
                owner_id="owner-1",
                controller_identity=process,
                supervisor_identity=process,
                process_identity=process,
                target_id="target-a",
                status="stopped",
                control_socket="/tmp/control",
                started_at=identity_capture_time(),
                deadline=identity_capture_time(),
                log_path="/tmp/log",
                cleanup_complete=True,
            )

    monkeypatch.setattr(runner, "load_plan", lambda *_args, **_kwargs: plan)
    monkeypatch.setattr(runner, "capture_identity", lambda *_args, **_kwargs: _identity_async(identity))
    monkeypatch.setattr(runner, "E2ESupervisor", FakeSupervisor)
    monkeypatch.setattr(runner.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    monkeypatch.setattr(
        runner,
        "_load_bridge",
        lambda _path: {
            "collected_node_ids": scenario.node_ids,
            "exit_status": 0,
            "results": [
                {
                    "node_id": scenario.node_ids[0],
                    "outcome": "passed",
                    "setup_outcome": "passed",
                    "call_outcome": "passed",
                    "teardown_outcome": "passed",
                    "duration_s": 0.1,
                }
            ],
        },
    )
    monkeypatch.setattr(runner, "_sha256", lambda _path: "e" * 64)

    verdict = await runner.run_plan(tmp_path / "e2e-plan.md", worktree=tmp_path, owner_id="owner-1")

    assert verdict.status == "PASS"
    assert verdict.selected_node_ids == scenario.node_ids
    assert verdict.cleanup_results == {"run-target-a": True}
    assert stopped == ["run-target-a"]
    assert (tmp_path / "sdd/state/FEAT-581/e2e/latest.json").is_file()
    assert len(recorded_env) == 1
    assert recorded_env[0][LIVE_BUDGET_ENV] == plan.budget.model_dump_json()
    assert recorded_env[0]["PARROT_TEST_E2E"] == "1"


async def _identity_async(identity: SourceIdentity) -> SourceIdentity:
    """Return a stable identity from an async collaborator fake."""
    return identity


async def _process_async() -> object:
    """Return a process-shaped fake for the runner subprocess seam."""

    class Process:
        """A completed child process."""

        async def wait(self) -> None:
            return None

    return Process()


def identity_capture_time():
    """Return a timezone-aware timestamp for synthetic process state."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


def test_collected_node_ids_use_plan_relative_form_for_nested_rootdir() -> None:
    """A node pytest reports relative to a nested package rootdir is recorded under its plan ID."""
    plan_node = "packages/ai-parrot/tests/e2e/test_live.py::test_recall"
    scenario = _scenario(id="scenario-live", tier="live", node_ids=[plan_node])

    assert runner._plan_relative_node_ids(scenario, ["tests/e2e/test_live.py::test_recall"]) == [plan_node]
    assert runner._plan_relative_node_ids(scenario, [plan_node]) == [plan_node]


def test_collected_node_ids_keep_unplanned_nodes_as_reported() -> None:
    """A collected node that is no path-boundary suffix of a plan node stays visible to evidence validation."""
    scenario = _scenario(node_ids=["packages/ai-parrot/tests/e2e/test_live.py::test_recall"])
    unplanned = ["tests/e2e/test_live.py::test_other", "e2e/other_tests/e2e/test_live.py::test_recall", ""]

    assert runner._plan_relative_node_ids(scenario, unplanned) == unplanned


def test_bridge_results_match_enumerated_parametrized_cases() -> None:
    """Each enumerated parameter case maps to its own pytest result; an unreported case stays missing."""
    azure = "tests/test_flow.py::test_flow[azure]"
    adfs = "tests/test_flow.py::test_flow[adfs]"
    scenario = _scenario(node_ids=[azure, adfs])
    bridge = {
        "exit_status": 0,
        "results": [
            {
                "node_id": azure,
                "outcome": "passed",
                "setup_outcome": "passed",
                "call_outcome": "passed",
                "teardown_outcome": "passed",
                "duration_s": 0.1,
            }
        ],
    }

    results = runner._bridge_results(scenario, bridge, [])

    assert [(result.node_id, result.outcome) for result in results] == [(azure, "passed"), (adfs, "missing")]
    assert results[1].reason_code == "node_not_collected"
