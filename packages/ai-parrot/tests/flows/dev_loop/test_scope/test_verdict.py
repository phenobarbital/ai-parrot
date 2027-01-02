"""Tests for the language-agnostic validation verdict builder."""

from __future__ import annotations

from parrot.flows.dev_loop.test_scope.datatypes import BaselineVerdict, RunReport
from parrot.flows.dev_loop.test_scope.verdict import (
    PROMPT_MAX_BYTES,
    build_verdict,
    excerpt_of,
    render_for_prompt,
    verdict_from_json,
    verdict_to_json,
)


def _failed_report(*, runner: str = "pytest", status: str = "failed") -> RunReport:
    """Return one normalized failed report for builder tests."""
    nodeid = "packages/ai-parrot/tests/test_example.py::test_failure"
    return RunReport(
        runner=runner,
        suite="ai-parrot",
        tests=1,
        passed=0,
        failed=1,
        errors=0,
        skipped=0,
        duration_s=0.25,
        exit_code=1,
        status=status,
        nodes=((nodeid, "failed"),),
        failure_text={nodeid: "\n".join(f"line {number}" for number in range(40))},
    )


def test_excerpt_of_is_bounded_to_thirty_lines() -> None:
    """Only the assertion-bearing tail is retained in a failure excerpt."""
    excerpt = excerpt_of("\n".join(f"line {number}" for number in range(40)))

    assert excerpt.splitlines() == [f"line {number}" for number in range(10, 40)]


def test_build_verdict_status_rules_and_baseline_red_pass() -> None:
    """Timeouts dominate and a fully classified baseline-red report passes."""
    report = _failed_report()
    nodeid = report.nodes[0][0]

    baseline_red = build_verdict(
        tier="task",
        reports=(report,),
        baseline=(BaselineVerdict(nodeid=nodeid, status="baseline_red"),),
    )
    new_red = build_verdict(
        tier="task",
        reports=(report,),
        baseline=(BaselineVerdict(nodeid=nodeid, status="new_red"),),
    )
    timed_out = build_verdict(
        tier="task",
        reports=(
            RunReport("pytest", "ai-parrot", 0, 0, 0, 0, 0, 1.0, 124, "timed_out"),
            report,
        ),
        baseline=(BaselineVerdict(nodeid=nodeid, status="baseline_red"),),
    )

    assert baseline_red.status == "passed"
    assert new_red.status == "failed"
    assert timed_out.status == "timed_out"
    assert len(baseline_red.failures[0].excerpt.splitlines()) == 30


def test_non_pytest_failure_is_unknown_and_noted() -> None:
    """Runners without baseline support stay red and explain the limitation."""
    verdict = build_verdict(tier="merge", reports=(_failed_report(runner="vitest"),))

    assert verdict.status == "failed"
    assert verdict.failures[0].verdict == "unknown"
    assert verdict.notes == ("no baseline for vitest",)


def test_environment_error_blocks_and_preserves_mixed_run_evidence() -> None:
    """Unavailable Vitest blocks while retaining real failures and report evidence."""
    environment_error = RunReport(
        "vitest",
        "admin-ui",
        0,
        0,
        0,
        0,
        0,
        0.1,
        127,
        "environment_error",
        diagnostic="Vitest could not start; report missing at /tmp/vitest.xml",
    )
    failed = _failed_report()

    verdict = build_verdict(
        tier="task",
        reports=(environment_error, failed),
        evidence=("artifacts/logs/validation/00-vitest.xml", "artifacts/logs/validation/validation.log"),
    )

    assert verdict.status == "blocked"
    assert [runner.status for runner in verdict.runners] == ["environment_error", "failed"]
    assert verdict.failures[0].nodeid == failed.nodes[0][0]
    assert verdict.evidence == (
        "artifacts/logs/validation/00-vitest.xml",
        "artifacts/logs/validation/validation.log",
    )
    assert any("Vitest could not start" in note for note in verdict.notes)


def test_timeout_precedes_environment_error_verdict() -> None:
    """A mixed infrastructure failure still reports timed_out when any runner timed out."""
    verdict = build_verdict(
        tier="task",
        reports=(
            RunReport("vitest", "admin-ui", 0, 0, 0, 0, 0, 0.1, 127, "environment_error", diagnostic="missing"),
            RunReport("pytest", "ai-parrot", 0, 0, 0, 0, 0, 60.0, 124, "timed_out"),
        ),
    )

    assert verdict.status == "timed_out"


def test_verdict_json_roundtrip_and_prompt_rendering() -> None:
    """The JSON codec is lossless and prompt rendering has its fixed heading."""
    verdict = build_verdict(
        tier="task",
        reports=(_failed_report(),),
        cached=("packages/ai-parrot/tests/test_cached.py",),
        notes=("repair the assertion",),
        evidence=("artifacts/logs/validation/00-pytest.xml",),
    )

    restored = verdict_from_json(verdict_to_json(verdict))

    assert restored == verdict
    assert restored.runners[0].cached == 1
    assert render_for_prompt(restored).startswith("## Validation verdict\n")


def _no_tests_report(suite: str = "ai-parrot[contract]") -> RunReport:
    return RunReport("pytest", suite, 0, 0, 0, 0, 0, 0.5, 5, "no_tests")


def test_only_no_tests_reports_are_unavailable_with_notes() -> None:
    """Nothing collected anywhere: no signal, fail closed as unavailable -- never failed (issue:8c423c5612c2)."""
    verdict = build_verdict(tier="task", reports=(_no_tests_report(), _no_tests_report("ai-parrot")))

    assert verdict.status == "unavailable"
    assert verdict.failures == ()
    assert "ai-parrot[contract]: pytest collected no tests (exit 5)" in verdict.notes
    assert "no runner collected any test; the gate has no signal" in verdict.notes


def test_no_tests_report_beside_passing_report_passes() -> None:
    passing = RunReport("pytest", "ai-parrot[contract]", 3, 3, 0, 0, 0, 0.5, 0, "ok")
    verdict = build_verdict(tier="task", reports=(passing, _no_tests_report("ai-parrot")))

    assert verdict.status == "passed"
    assert verdict.notes == ("ai-parrot: pytest collected no tests (exit 5)",)


def _unmapped_report(*, unmapped: int, outside_rootdir: int) -> RunReport:
    """A green pytest run whose junit testcases could not all be mapped to node ids."""
    return RunReport(
        "pytest",
        "ai-parrot-client-anthropic[contract]",
        12,
        12,
        0,
        0,
        0,
        8.4,
        0,
        "ok",
        unmapped=unmapped,
        unmapped_outside_rootdir=outside_rootdir,
    )


def test_unmapped_passing_report_fails_with_note() -> None:
    """issue:14262fe241fd: still fail closed, but say why instead of 'failed' with no failure."""
    verdict = build_verdict(tier="task", reports=(_unmapped_report(unmapped=12, outside_rootdir=12),))

    assert verdict.status == "failed"
    assert verdict.failures == ()
    assert verdict.notes == (
        "ai-parrot-client-anthropic[contract]: 12 junit testcase(s) could not be mapped to a pytest node id; "
        "their outcome cannot be attributed, so the gate fails closed; 12 of them were collected outside the "
        "pytest rootdir (another checkout's test files, e.g. xdist workers started from a different directory)",
    )
    assert verdict.notes[0] in render_for_prompt(verdict)


def test_unmapped_note_without_rootdir_clause() -> None:
    verdict = build_verdict(tier="task", reports=(_unmapped_report(unmapped=1, outside_rootdir=0),))

    assert verdict.status == "failed"
    assert verdict.notes == (
        "ai-parrot-client-anthropic[contract]: 1 junit testcase(s) could not be mapped to a pytest node id; "
        "their outcome cannot be attributed, so the gate fails closed",
    )


def test_runner_error_note_names_exit_and_output() -> None:
    """issue:df61dfc19c1e: a red exit with 19 passing tests says why instead of 'failed' with nothing."""
    report = RunReport(
        "pytest",
        "ai-parrot",
        19,
        19,
        0,
        0,
        0,
        1.0,
        1,
        "failed",
        diagnostic="INTERNALERROR> x",
    )

    verdict = build_verdict(tier="task", reports=(report,))

    assert verdict.status == "failed"
    assert verdict.failures == ()
    assert len(verdict.notes) == 1
    assert "ai-parrot: runner error, not a test failure" in verdict.notes[0]
    assert "exited 1" in verdict.notes[0]
    assert "19 passed" in verdict.notes[0]
    assert "INTERNALERROR> x" in verdict.notes[0]


def test_no_report_runner_error_note() -> None:
    """A missing report identifies the runner error without inventing output."""
    report = RunReport("pytest", "ai-parrot[contract]", 0, 0, 0, 0, 0, 1.0, 3, "no_report")

    verdict = build_verdict(tier="task", reports=(report,))

    assert len(verdict.notes) == 1
    assert "exited 3 (status no_report)" in verdict.notes[0]
    assert "; output:" not in verdict.notes[0]


def test_failing_node_adds_no_runner_error_note() -> None:
    """A real test failure retains existing failure reporting without a runner-error note."""
    verdict = build_verdict(tier="task", reports=(_failed_report(),))

    assert not any("runner error" in note for note in verdict.notes)


def _mass_failure(
    count: int, *, line: str = "E   OSError: connection refused ñ"
) -> RunReport:
    nodes = tuple(
        (f"packages/ai-parrot/tests/test_db.py::test_case_{number}", "error")
        for number in range(count)
    )
    return RunReport(
        "pytest",
        "ai-parrot",
        count,
        0,
        0,
        count,
        0,
        1.0,
        1,
        "failed",
        nodes=nodes,
        failure_text={nodeid: "\n".join([line] * 30) for nodeid, _status in nodes},
    )


def test_prompt_rendering_keeps_every_failure_when_it_fits() -> None:
    """A normal verdict is rendered whole, with no truncation marker."""
    rendered = render_for_prompt(
        build_verdict(tier="task", reports=(_mass_failure(3),))
    )

    assert rendered.count("```text") == 3
    assert "truncated" not in rendered


def test_prompt_rendering_bounds_a_mass_failure() -> None:
    """issue:012e76421277: 136 setup errors stay within budget, all named, evidence kept."""
    first = "packages/ai-parrot/tests/test_db.py::test_case_0"
    verdict = build_verdict(
        tier="task",
        reports=(_mass_failure(136),),
        baseline=(BaselineVerdict(nodeid=first, status="baseline_red"),),
        evidence=("artifacts/logs/validation/00-pytest.xml",),
    )

    rendered = render_for_prompt(verdict)

    assert len(rendered.encode("utf-8")) <= PROMPT_MAX_BYTES
    assert all(f"`{failure.nodeid}`" in rendered for failure in verdict.failures)
    assert rendered.index("test_case_1`") < rendered.index(
        "test_case_0`"
    )  # baseline-red goes last
    assert "136 failures in total: 0 not listed" in rendered
    assert rendered.endswith("- `artifacts/logs/validation/00-pytest.xml`")


def test_prompt_rendering_bounds_ids_excerpts_and_notes() -> None:
    """Thousands of ids, huge lines and a huge note cannot exceed the budget either."""
    verdict = build_verdict(
        tier="task",
        reports=(_mass_failure(3000, line="ñ" * 5000),),
        notes=("ñ" * 100_000,),
        evidence=("artifacts/logs/validation/00-pytest.xml",),
    )

    rendered = render_for_prompt(verdict)

    assert len(rendered.encode("utf-8")) <= PROMPT_MAX_BYTES
    assert "3000 failures in total" in rendered
    assert rendered.endswith("- `artifacts/logs/validation/00-pytest.xml`")
