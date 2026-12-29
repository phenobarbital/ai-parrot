"""Planner/policy unit tests (FEAT-563 M1)."""

from pathlib import Path
import os
import re
import subprocess
import sys

import pytest

from parrot.flows.dev_loop.test_scope import TestContract, TestTarget
from parrot.flows.dev_loop.test_scope.datatypes import Invocation, RunnerContract
from parrot.flows.dev_loop.test_scope.planner import OVERRIDE_MARKER_EXPRESSION, build_plan, marker_expression_for
from parrot.flows.dev_loop.test_scope.policy import AGENT_FLAGS, AGENT_MARKER_EXPRESSION, ScopePolicy
from parrot.flows.dev_loop.test_scope.runners.registry import RunnerRegistry
from parrot.flows.dev_loop.test_scope.select import plan_tests
from parrot.flows.dev_loop.test_scope.report import parse_junit, with_report


def test_nested_config_preserves_repository_relative_junit_nodes(tmp_path: Path) -> None:
    """Package configuration must not shorten paths consumed by the baseline checker.

    The package's ``--strict-markers`` proves its own ini is loaded. pytest 9 validates every ``-m`` name when
    strict markers are on, so a strict-markers package must register each marker the planner's expression names
    (issue:8ed3f0d117f7); the fixture derives them from the emitted argv so it follows the expression.
    """
    package = tmp_path / "packages" / "a"
    tests = package / "tests"
    tests.mkdir(parents=True)
    (tests / "test_example.py").write_text(
        "def test_example(pytestconfig):\n" "    assert pytestconfig.getini('addopts') == ['--strict-markers']\n",
        encoding="utf-8",
    )
    node = "packages/a/tests/test_example.py"
    plan = build_plan([_t(node, "a")], tier="feature", worktree=tmp_path, policy=ScopePolicy())
    junit = tmp_path / "result.xml"
    argv = with_report(plan.invocations[0], junit)
    expression = argv[argv.index("-m") + 1]
    markers = sorted(set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expression)) - {"not", "and", "or"})
    assert markers, expression
    registered = "".join(
        f"    {name}: registered by the fixture (named in the planner's -m expression)\n" for name in markers
    )
    (package / "pytest.ini").write_text(
        f"[pytest]\naddopts = --strict-markers\nmarkers =\n{registered}", encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *argv[1:]],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    parsed = parse_junit(junit, suite="a", argv=argv, exit_code=result.returncode, duration_s=0)
    assert parsed.nodes == ((f"{node}::test_example", "passed"),)


def _t(path, dist, reason="mirror"):
    return TestTarget(path=path, distribution=dist, reason=reason)


class FakeAdapter:
    """Minimal non-pytest adapter used to exercise runner-aware grouping."""

    kind = "fake"
    binaries = ("fake-test",)
    default_tiers = frozenset({"task", "merge", "feature"})
    report_format = "exit-code"

    def matches(self, argv):
        return bool(argv) and argv[0] == "fake-test"

    def operands(self, argv):
        return list(argv[1:]) if self.matches(argv) else None

    def is_broad(self, argv, *, worktree):
        return False

    def mirror_targets(self, changed, *, worktree, settings):
        return []

    def distribution_of(self, target, *, settings):
        return "root"

    def invocation(self, targets, *, distribution, worktree, settings, policy, report_path):
        return Invocation(
            distribution=distribution,
            argv=("fake-test", *(target.path for target in targets)),
            targets=tuple(targets),
            runner=self.kind,
            report_format=self.report_format,
        )

    def parse_report(self, *, report_path, exit_code, stdout, stderr, duration_s, timed_out, suite):
        raise AssertionError("not exercised")

    def validate_settings(self, settings, *, worktree):
        return []


def test_plan_groups_per_distribution(tmp_path: Path):
    plan = build_plan(
        [_t("packages/a/tests/x", "a"), _t("packages/b/tests/test_y.py", "b"), _t("tests/test_r.py", "root")],
        tier="merge",
        worktree=tmp_path,
        policy=ScopePolicy(),
    )
    assert [i.distribution for i in plan.invocations] == ["a", "b", "root"]
    for inv in plan.invocations:
        assert all(t.distribution == inv.distribution for t in inv.targets)


def test_plan_flags_and_marker_expression(tmp_path: Path):
    plan = build_plan([_t("packages/a/tests/x", "a")], tier="task", worktree=tmp_path, policy=ScopePolicy())
    argv = plan.invocations[0].argv
    assert argv[0] == "pytest"
    assert tuple(argv[1 : 1 + len(AGENT_FLAGS)]) == AGENT_FLAGS
    assert argv[argv.index("-m") + 1] == AGENT_MARKER_EXPRESSION


def test_xdist_only_for_allowlisted_dist(tmp_path: Path):
    policy = ScopePolicy(xdist_safe=frozenset({"a"}))
    plan = build_plan(
        [_t("packages/a/tests/x", "a"), _t("packages/b/tests/y", "b")], tier="merge", worktree=tmp_path, policy=policy
    )
    by = {i.distribution: i.argv for i in plan.invocations}
    assert "-n" in by["a"] and "-n" not in by["b"]


def test_nested_targets_pruned(tmp_path: Path):
    plan = build_plan(
        [_t("packages/a/tests", "a", "escalated"), _t("packages/a/tests/flows/test_z.py", "a")],
        tier="feature",
        worktree=tmp_path,
        policy=ScopePolicy(),
    )
    assert plan.invocations[0].argv[-1] == "packages/a/tests"
    assert len(plan.invocations[0].targets) == 1


def test_empty_targets_and_unknown_tier(tmp_path: Path):
    assert build_plan([], tier="task", worktree=tmp_path, policy=ScopePolicy()).invocations == ()
    with pytest.raises(ValueError):
        build_plan([], tier="nightly", worktree=tmp_path, policy=ScopePolicy())


def test_contract_targets_get_override_invocation(tmp_path: Path):
    contract = TestContract(schema=1, tests=("packages/a/tests/test_x.py",), markers=(), digest="sha256:test")
    plan = build_plan(
        [
            _t("packages/a/tests/test_y.py", "a", "mirror"),
            _t("packages/a/tests/test_x.py", "a", "contract"),
        ],
        tier="merge",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=contract,
        mode="contract",
    )

    assert len(plan.invocations) == 2
    assert plan.invocations[0].argv[plan.invocations[0].argv.index("-m") + 1] == AGENT_MARKER_EXPRESSION
    assert plan.invocations[1].argv[plan.invocations[1].argv.index("-m") + 1] == OVERRIDE_MARKER_EXPRESSION
    assert plan.mode == "contract"


def test_contract_reason_wins_duplicate_path(tmp_path: Path):
    contract = TestContract(schema=1, tests=("packages/a/tests/test_x.py",), markers=(), digest="sha256:test")
    plan = build_plan(
        [
            _t("packages/a/tests/test_x.py", "a", "declared"),
            _t("packages/a/tests/test_x.py", "a", "contract"),
        ],
        tier="merge",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=contract,
    )

    assert len(plan.invocations) == 1
    assert plan.invocations[0].targets[0].reason == "contract"
    assert plan.invocations[0].argv[plan.invocations[0].argv.index("-m") + 1] == OVERRIDE_MARKER_EXPRESSION


def test_contract_markers_add_distribution_sweep(tmp_path: Path):
    contract = TestContract(
        schema=1,
        tests=("packages/a/tests/test_x.py",),
        markers=("integration", "e2e"),
        digest="sha256:test",
    )
    plan = build_plan(
        [_t("packages/a/tests/test_x.py", "a", "contract")],
        tier="feature",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=contract,
    )

    assert len(plan.invocations) == 2
    sweep = plan.invocations[1]
    assert sweep.targets == (_t("packages/a/tests", "a", "contract"),)
    assert sweep.argv[sweep.argv.index("-m") + 1] == "(e2e or integration) and not real_llm"


def test_marker_expression_requires_all_contract_targets():
    policy = ScopePolicy()
    contract = TestContract(schema=1, tests=("tests/test_x.py",), markers=(), digest="sha256:test")

    assert marker_expression_for([_t("tests/test_x.py", "root", "contract")], contract=contract, policy=policy) == (
        OVERRIDE_MARKER_EXPRESSION
    )
    assert marker_expression_for([_t("tests/test_x.py", "root", "mirror")], contract=contract, policy=policy) == (
        AGENT_MARKER_EXPRESSION
    )


def test_plan_groups_contract_targets_by_runner_and_distribution(tmp_path: Path):
    registry = RunnerRegistry({"fake": FakeAdapter()}, {})
    contract = TestContract(
        schema=2,
        runners=(
            RunnerContract(kind="pytest", targets=("tests/test_pytest.py",)),
            RunnerContract(kind="fake", targets=("tests/test_fake.py",)),
        ),
        digest="sha256:test",
    )
    for path in ("tests/test_pytest.py", "tests/test_fake.py"):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("")

    plan = plan_tests(worktree=tmp_path, changed_files=[], tier="merge", contract=contract, registry=registry)

    assert [(invocation.runner, invocation.distribution) for invocation in plan.invocations] == [
        ("fake", "root"),
        ("pytest", "root"),
    ]


def test_non_pytest_declared_command_produces_runner_target(tmp_path: Path):
    registry = RunnerRegistry({"fake": FakeAdapter()}, {})

    plan = plan_tests(
        worktree=tmp_path,
        changed_files=[],
        tier="task",
        declared=(("fake-test", "tests/test_fake.py"),),
        registry=registry,
    )

    assert plan.invocations[0].runner == "fake"
    assert plan.invocations[0].targets == (TestTarget("tests/test_fake.py", "root", "declared", runner="fake"),)


def _marker(invocation) -> str:
    return invocation.argv[invocation.argv.index("-m") + 1]


def test_declared_target_runs_under_override_marker(tmp_path: Path):
    """A task's own declared tests (e.g. tests/integration) are not deselected (issue:8c423c5612c2)."""
    plan = build_plan(
        [_t("packages/a/tests/integration/test_x.py", "a", "declared")],
        tier="task",
        worktree=tmp_path,
        policy=ScopePolicy(),
    )

    assert len(plan.invocations) == 1
    assert _marker(plan.invocations[0]) == OVERRIDE_MARKER_EXPRESSION


def test_declared_and_contract_share_one_permissive_invocation(tmp_path: Path):
    contract = TestContract(schema=1, tests=("packages/a/tests/test_c.py",), markers=(), digest="sha256:test")
    plan = build_plan(
        [
            _t("packages/a/tests/test_d.py", "a", "declared"),
            _t("packages/a/tests/test_c.py", "a", "contract"),
        ],
        tier="task",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=contract,
    )

    assert len(plan.invocations) == 1
    assert {t.path for t in plan.invocations[0].targets} == {
        "packages/a/tests/test_d.py",
        "packages/a/tests/test_c.py",
    }
    assert _marker(plan.invocations[0]) == OVERRIDE_MARKER_EXPRESSION


def test_mirror_target_keeps_agent_marker(tmp_path: Path):
    plan = build_plan(
        [
            _t("packages/a/tests/test_m.py", "a", "mirror"),
            _t("packages/a/tests/test_d.py", "a", "declared"),
        ],
        tier="task",
        worktree=tmp_path,
        policy=ScopePolicy(),
    )

    markers = {invocation.targets[0].reason: _marker(invocation) for invocation in plan.invocations}
    assert markers == {"mirror": AGENT_MARKER_EXPRESSION, "declared": OVERRIDE_MARKER_EXPRESSION}


def _e2e_block(plan: str) -> RunnerContract:
    return RunnerContract(kind="parrot-e2e", targets=(), settings={"plan": plan}, tiers=("merge", "feature"))


def _pytest_block(tmp_path: Path, path: str = "tests/test_pytest.py") -> RunnerContract:
    target = tmp_path / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("")
    return RunnerContract(kind="pytest", targets=(path,))


def _e2e_invocations(plan) -> list:
    return [invocation for invocation in plan.invocations if invocation.runner == "parrot-e2e"]


def test_contract_e2e_block_settings_reach_invocation(tmp_path: Path):
    """A parrot-e2e block's own ``plan`` reaches the invocation with an empty registry (issue:a3aebc40ef48)."""
    contract = TestContract(
        schema=2,
        runners=(_pytest_block(tmp_path), _e2e_block("sdd/tasks/e2e/agentic-e2e-testing.md")),
        digest="sha256:test",
    )

    plan = plan_tests(
        worktree=tmp_path, changed_files=[], tier="merge", contract=contract, registry=RunnerRegistry({}, {})
    )

    (e2e,) = _e2e_invocations(plan)
    assert e2e.argv == (
        "parrot",
        "e2e",
        "run",
        "--plan",
        "sdd/tasks/e2e/agentic-e2e-testing.md",
        "--owner-id",
        "sdd-coder",
    )
    assert e2e.distribution == "agentic-e2e-testing"
    assert [invocation.runner for invocation in plan.invocations if invocation.runner == "pytest"] == ["pytest"]


def test_contract_block_settings_override_registry_settings(tmp_path: Path):
    """Contract block keys win over `.parrot/test_runners.toml`; registry keys the block omits are kept."""
    registry = RunnerRegistry({}, {"parrot-e2e": {"plan": "sdd/tasks/e2e/old.md", "owner_id": "toml-owner"}})
    contract = TestContract(
        schema=2, runners=(_e2e_block("sdd/tasks/e2e/agentic-e2e-testing.md"),), digest="sha256:test"
    )

    plan = plan_tests(worktree=tmp_path, changed_files=[], tier="merge", contract=contract, registry=registry)

    (e2e,) = _e2e_invocations(plan)
    assert e2e.argv == (
        "parrot",
        "e2e",
        "run",
        "--plan",
        "sdd/tasks/e2e/agentic-e2e-testing.md",
        "--owner-id",
        "toml-owner",
    )


def test_two_e2e_blocks_keep_their_own_plan(tmp_path: Path):
    """Two blocks of one kind are matched to their group by distribution, never by document order."""
    contract = TestContract(
        schema=2,
        runners=(
            _e2e_block("sdd/tasks/e2e/agentic-e2e-testing.md"),
            _e2e_block("sdd/tasks/e2e/contracts-pilot-signoff-e2e.md"),
        ),
        digest="sha256:test",
    )

    plan = plan_tests(
        worktree=tmp_path, changed_files=[], tier="merge", contract=contract, registry=RunnerRegistry({}, {})
    )

    assert sorted((invocation.distribution, invocation.argv[4]) for invocation in _e2e_invocations(plan)) == [
        ("agentic-e2e-testing", "sdd/tasks/e2e/agentic-e2e-testing.md"),
        ("contracts-pilot-signoff-e2e", "sdd/tasks/e2e/contracts-pilot-signoff-e2e.md"),
    ]


def test_fallback_mode_uses_registry_settings(tmp_path: Path):
    """No contract, or a contract without a block of the kind, leaves the registry settings untouched."""
    registry = RunnerRegistry({}, {"parrot-e2e": {"plan": "sdd/tasks/e2e/agentic-e2e-testing.md"}})
    target = TestTarget("", "agentic-e2e-testing", "declared", runner="parrot-e2e")
    pytest_only = TestContract(schema=2, runners=(_pytest_block(tmp_path),), digest="sha256:test")

    for contract in (None, pytest_only):
        plan = build_plan(
            [target], tier="merge", worktree=tmp_path, policy=ScopePolicy(), contract=contract, registry=registry
        )
        (e2e,) = _e2e_invocations(plan)
        assert e2e.argv[4] == "sdd/tasks/e2e/agentic-e2e-testing.md"


def test_declared_e2e_command_is_planned_at_merge_tier(tmp_path: Path):
    """A task-declared `parrot e2e run --plan …` is planned at merge tier, reported at task tier (issue:3ae0b2ae0ef4)."""
    declared = (("parrot", "e2e", "run", "--plan", "sdd/tasks/e2e/agentic-e2e-testing.md"),)
    registry = RunnerRegistry({}, {})

    plan = plan_tests(worktree=tmp_path, changed_files=[], tier="merge", declared=declared, registry=registry)

    (e2e,) = _e2e_invocations(plan)
    assert e2e.argv == (
        "parrot",
        "e2e",
        "run",
        "--plan",
        "sdd/tasks/e2e/agentic-e2e-testing.md",
        "--owner-id",
        "sdd-coder",
    )
    assert e2e.distribution == "agentic-e2e-testing"
    assert e2e.targets == (
        TestTarget("sdd/tasks/e2e/agentic-e2e-testing.md", "agentic-e2e-testing", "declared", runner="parrot-e2e"),
    )

    task_plan = plan_tests(worktree=tmp_path, changed_files=[], tier="task", declared=declared, registry=registry)

    assert _e2e_invocations(task_plan) == []
    assert "parrot-e2e: not eligible for tier task" in task_plan.notes


def test_declared_e2e_without_plan_is_reported(tmp_path: Path):
    """An operand-less declared command is dropped with a note, never silently."""
    plan = plan_tests(
        worktree=tmp_path,
        changed_files=[],
        tier="merge",
        declared=(("parrot", "e2e", "run"),),
        registry=RunnerRegistry({}, {}),
    )

    assert _e2e_invocations(plan) == []
    assert "declared command has no operands, dropped: parrot e2e run" in plan.notes


def test_declared_plan_and_contract_plan_keep_their_own_invocation(tmp_path: Path):
    """A declared plan and a contract block's plan are two groups, each run with its own --plan."""
    contract = TestContract(
        schema=2, runners=(_e2e_block("sdd/tasks/e2e/agentic-e2e-testing.md"),), digest="sha256:test"
    )

    plan = plan_tests(
        worktree=tmp_path,
        changed_files=[],
        tier="merge",
        declared=(("parrot", "e2e", "run", "--plan", "sdd/tasks/e2e/contracts-pilot-signoff-e2e.md"),),
        contract=contract,
        registry=RunnerRegistry({}, {}),
    )

    assert sorted((invocation.distribution, invocation.argv[4]) for invocation in _e2e_invocations(plan)) == [
        ("agentic-e2e-testing", "sdd/tasks/e2e/agentic-e2e-testing.md"),
        ("contracts-pilot-signoff-e2e", "sdd/tasks/e2e/contracts-pilot-signoff-e2e.md"),
    ]


def test_declared_only_with_marked_contract_adds_no_sweep(tmp_path: Path):
    """The contract marker sweep still requires a contract target in the distribution."""
    contract = TestContract(
        schema=1, tests=("packages/b/tests/test_c.py",), markers=("integration",), digest="sha256:t"
    )
    plan = build_plan(
        [_t("packages/a/tests/test_d.py", "a", "declared")],
        tier="task",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=contract,
    )

    assert len(plan.invocations) == 1
