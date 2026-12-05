"""Tests for the FEAT-709 pytest runner adapter."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.flows.dev_loop.test_scope.datatypes import TestContract, TestTarget
from parrot.flows.dev_loop.test_scope.planner import build_plan
from parrot.flows.dev_loop.test_scope.policy import AGENT_FLAGS, AGENT_MARKER_EXPRESSION, ScopePolicy
from parrot.flows.dev_loop.test_scope.runners.pytest import (
    ADAPTER,
    RUNNER_OUTPUT_MAX_CHARS,
    RUNNER_OUTPUT_STDOUT_LINES,
    runner_output_excerpt,
)


def _target(path: str, reason: str = "declared") -> TestTarget:
    """Build one pytest target in the root test distribution."""
    return TestTarget(path, "root", reason)


def _argv(worktree: Path, marker: str, *paths: str) -> tuple[str, ...]:
    """Return pytest argv with a stable repository root for baseline node IDs."""
    return ("pytest", *AGENT_FLAGS, "-m", marker, "--confcutdir", str(worktree), "--rootdir", str(worktree), *paths)


def test_pytest_only_plans_preserve_historical_argv_tuples(tmp_path: Path) -> None:
    """Contract and contract-marker plans keep their argv; declared targets use the override marker.

    Declared targets are the task's own Validation Commands, so the agent marker no longer
    deselects them (issue:8c423c5612c2).
    """
    declared = build_plan([_target("tests/test_declared.py")], tier="task", worktree=tmp_path, policy=ScopePolicy())
    contract = TestContract(schema=1, tests=("tests/test_contract.py",), markers=(), digest="sha256:test")
    contract_plan = build_plan(
        [_target("tests/test_contract.py", "contract")],
        tier="merge",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=contract,
    )
    marked = TestContract(schema=1, tests=("tests/test_contract.py",), markers=("integration",), digest="sha256:test")
    marked_plan = build_plan(
        [_target("tests/test_contract.py", "contract")],
        tier="feature",
        worktree=tmp_path,
        policy=ScopePolicy(),
        contract=marked,
    )

    assert [invocation.argv for invocation in declared.invocations] == [
        _argv(tmp_path, "not real_llm", "tests/test_declared.py")
    ]
    assert [invocation.argv for invocation in contract_plan.invocations] == [
        _argv(tmp_path, "not real_llm", "tests/test_contract.py")
    ]
    assert [invocation.argv for invocation in marked_plan.invocations] == [
        _argv(tmp_path, "not real_llm", "tests/test_contract.py"),
        _argv(tmp_path, "(integration) and not real_llm", "tests"),
    ]


def test_pytest_adapter_delegates_invocation_and_handles_missing_report(tmp_path: Path) -> None:
    """The adapter retains planner argv construction and missing-report semantics."""
    invocation = ADAPTER.invocation(
        [_target("tests/test_adapter.py")],
        distribution="root",
        worktree=tmp_path,
        settings={},
        policy=ScopePolicy(),
        report_path="reports/pytest.xml",
    )
    report = ADAPTER.parse_report(
        report_path=None,
        exit_code=1,
        stdout="",
        stderr="failure",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )

    assert invocation.argv == _argv(tmp_path, AGENT_MARKER_EXPRESSION, "tests/test_adapter.py")
    assert invocation.runner == "pytest"
    assert invocation.report_path == "reports/pytest.xml"
    assert report.status == "no_report"


@pytest.mark.parametrize("with_report", [True, False])
def test_exit_five_without_tests_is_no_tests(tmp_path: Path, with_report: bool) -> None:
    """pytest exit 5 ("no tests collected") is reported as no_tests, junit file or not."""
    report_path = None
    if with_report:
        report_path = tmp_path / "pytest.xml"
        report_path.write_text(
            '<?xml version="1.0" encoding="utf-8"?><testsuites>'
            '<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="0" time="0.1"/>'
            "</testsuites>",
            encoding="utf-8",
        )
    report = ADAPTER.parse_report(
        report_path=report_path,
        exit_code=5,
        stdout="",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="root[contract]",
    )

    assert report.status == "no_tests"
    assert report.tests == 0
    assert report.exit_code == 5


def test_exit_five_with_executed_tests_keeps_failed(tmp_path: Path) -> None:
    """Exit 5 never masks a run that actually executed tests."""
    report_path = tmp_path / "pytest.xml"
    report_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites>'
        '<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="1" time="0.1">'
        '<testcase classname="tests.test_a" name="test_ok" file="tests/test_a.py" time="0.01"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    report = ADAPTER.parse_report(
        report_path=report_path,
        exit_code=5,
        stdout="",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )

    assert report.status == "failed"
    assert report.tests == 1


def test_parse_report_exit_1_without_failures_keeps_runner_output(tmp_path: Path) -> None:
    """issue:df61dfc19c1e: exit 1 with every test passing keeps the runner's stderr."""
    report_path = tmp_path / "passing.xml"
    testcases = "".join(
        f'<testcase classname="tests.test_a" name="test_{index}" file="tests/test_a.py" time="0.01"/>'
        for index in range(19)
    )
    report_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites>'
        f'<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="19" time="0.1">{testcases}'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    report = ADAPTER.parse_report(
        report_path=report_path,
        exit_code=1,
        stdout="",
        stderr="boom on teardown\n",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )

    assert report.status != "no_tests"
    assert "boom on teardown" in report.diagnostic


def test_parse_report_no_report_keeps_runner_output() -> None:
    """A pytest internal error is retained when no report was written."""
    report = ADAPTER.parse_report(
        report_path=None,
        exit_code=3,
        stdout="...\nINTERNALERROR> KeyError: 'x'\n",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )

    assert report.status == "no_report"
    assert "INTERNALERROR> KeyError: 'x'" in report.diagnostic


def test_parse_report_failed_node_or_clean_run_has_no_diagnostic(tmp_path: Path) -> None:
    """Ordinary passing, failing-test, and no-tests reports need no runner diagnostic."""
    passing_path = tmp_path / "passing.xml"
    passing_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites>'
        '<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="1" time="0.1">'
        '<testcase classname="tests.test_a" name="test_ok" file="tests/test_a.py" time="0.01"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    failing_path = tmp_path / "failing.xml"
    failing_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites>'
        '<testsuite name="pytest" errors="0" failures="1" skipped="0" tests="1" time="0.1">'
        '<testcase classname="tests.test_a" name="test_bad" file="tests/test_a.py" time="0.01">'
        '<failure message="assert false">assert false</failure></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    no_tests_path = tmp_path / "no-tests.xml"
    no_tests_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><testsuites>'
        '<testsuite name="pytest" errors="0" failures="0" skipped="0" tests="0" time="0.1"/>'
        "</testsuites>",
        encoding="utf-8",
    )

    passing = ADAPTER.parse_report(
        report_path=passing_path,
        exit_code=0,
        stdout="passing output",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )
    failing = ADAPTER.parse_report(
        report_path=failing_path,
        exit_code=1,
        stdout="failing output",
        stderr="failure",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )
    no_tests = ADAPTER.parse_report(
        report_path=no_tests_path,
        exit_code=5,
        stdout="no tests ran",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="root",
    )

    assert passing.diagnostic == ""
    assert failing.diagnostic == ""
    assert no_tests.status == "no_tests"
    assert no_tests.diagnostic == ""


def test_runner_output_excerpt_is_bounded() -> None:
    """Runner output keeps only the configured stderr and stdout tails."""
    stderr = "\n".join(f"stderr {index}" for index in range(200))
    stdout = "\n".join(f"stdout {index}" for index in range(50))

    excerpt = runner_output_excerpt(stdout, stderr)

    assert len(excerpt.splitlines()) <= 30 + RUNNER_OUTPUT_STDOUT_LINES
    assert len(excerpt) <= RUNNER_OUTPUT_MAX_CHARS
    assert "stderr 199" in excerpt
    assert "stdout 49" in excerpt
    assert runner_output_excerpt("", "") == ""
