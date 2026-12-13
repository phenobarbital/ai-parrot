"""Tests for the FEAT-695 test-report kernel."""

from __future__ import annotations

import json
import multiprocessing
from pathlib import Path

import pytest

from parrot.flows.dev_loop.test_scope import report
from parrot.flows.dev_loop.test_scope.datatypes import Invocation, RunReport

XUNIT1 = """<testsuites><testsuite tests="2" failures="1" errors="0" skipped="0">
<testcase file="packages/a/tests/test_x.py" classname="packages.a.tests.test_x.TestC" name="test_ok"/>
<testcase file="packages/a/tests/test_x.py" classname="packages.a.tests.test_x" name="test_bad[1]"><failure/></testcase>
</testsuite></testsuites>"""
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv(report.REPORT_ROOT_ENV, str(tmp_path / "root"))


def _result(suite="core", **changes):
    values = dict(
        suite=suite,
        tests=4,
        passed=4,
        failed=0,
        errors=0,
        skipped=0,
        duration_s=1.25,
        exit_code=0,
        argv=("pytest",),
        status="ok",
    )
    values.update(changes)
    return report.SuiteResult(**values)


def _append(root: str, suite: str) -> None:
    os_environ = report.os.environ
    os_environ[report.REPORT_ROOT_ENV] = root
    report.append_suite(
        "FEAT-695", "TASK-1", _result(suite), head_sha="head", base_ref="dev", tier="task", source="test"
    )


def test_with_report_does_not_mutate(tmp_path):
    invocation = Invocation("root", ("pytest", "test_x.py"), ())
    argv = report.with_report(invocation, tmp_path / "result.xml")
    assert invocation.argv == ("pytest", "test_x.py")
    assert argv[-3:] == ("-o", "junit_family=xunit1", f"--junitxml={tmp_path / 'result.xml'}")

    vitest = Invocation("admin-ui", ("pnpm", "exec", "vitest", "run"), (), runner="vitest")
    assert report.with_report(vitest, tmp_path / "unused.xml") == vitest.argv


def test_suite_name_variants():
    default = Invocation("ai-parrot", ("pytest", "-m", "not slow"), ())
    contract = Invocation("ai-parrot", ("pytest", "-m", "not real_llm"), ())
    markers = Invocation("ai-parrot", ("pytest", "-m", "(unit or smoke) and not real_llm"), ())
    assert report.suite_name(default) == "ai-parrot"
    assert report.suite_name(contract) == "ai-parrot[contract]"
    assert report.suite_name(markers) == "ai-parrot[markers]"
    assert report.suite_name(Invocation("admin-ui", ("vitest",), (), runner="vitest")) == "vitest:admin-ui"


def test_parse_junit_vitest_fixture():
    result = report.parse_junit_report(
        FIXTURES / "vitest-junit.xml",
        runner="vitest",
        suite="vitest:admin-ui",
        exit_code=1,
        duration_s=0.42,
    )
    assert result.nodes == (
        ("src/lib/form.test.ts::renders a field", "passed"),
        ("src/lib/form.test.ts::skips hidden", "passed"),
        ("src/lib/form.test.ts::validates required", "failed"),
    )
    assert result.failure_text["src/lib/form.test.ts::validates required"] == (
        "expected true to be false\nAssertionError: expected true to be false\n ❯ src/lib/form.test.ts:42:18"
    )


def test_parse_junit_nested_and_missing_file_stays_red():
    nested = report.parse_junit_report(
        FIXTURES / "vitest-nested.xml",
        runner="vitest",
        suite="vitest:admin-ui",
        exit_code=0,
        duration_s=0.2,
    )
    assert nested.tests == 2
    assert len(nested.nodes) == 2

    no_file = report.parse_junit_report(
        FIXTURES / "vitest-nofile.xml",
        runner="vitest",
        suite="vitest:admin-ui",
        exit_code=1,
        duration_s=0.1,
    )
    assert no_file.unmapped == 1
    assert no_file.status == "failed"


def test_parse_junit_retains_long_pytest_failure_text():
    result = report.parse_junit_report(
        FIXTURES / "pytest-failure.xml",
        runner="pytest",
        suite="ai-parrot",
        exit_code=1,
        duration_s=0.1,
    )
    nodeid = "packages/ai-parrot/tests/test_long.py::test_long_failure"
    assert result.nodes == ((nodeid, "failed"),)
    assert len(result.failure_text[nodeid].splitlines()) > 30


def test_parse_junit_nodes(tmp_path):
    path = tmp_path / "result.xml"
    path.write_text(XUNIT1)
    result = report.parse_junit(path, suite="a", argv=("pytest",), exit_code=1, duration_s=2.0)
    assert result.nodes == (
        ("packages/a/tests/test_x.py::TestC::test_ok", "passed"),
        ("packages/a/tests/test_x.py::test_bad[1]", "failed"),
    )
    assert result.unmapped == 0


def test_parse_junit_unmapped_testcase(tmp_path):
    path = tmp_path / "result.xml"
    path.write_text('<testsuite tests="1"><testcase classname="test_x" name="test_unknown"/></testsuite>')
    result = report.parse_junit(path, suite="a", argv=("pytest",), exit_code=0, duration_s=1.0)
    assert result.nodes == ()
    assert result.unmapped == 1


def test_nodeid_outside_rootdir_is_never_mapped():
    """issue:14262fe241fd: a ``../`` file is another checkout's test; never credit it to this tree."""
    outside = "../../../packages/x/tests/test_a.py"
    assert report.nodeid_from_testcase(outside, "", "test_one") is None
    assert report.nodeid_from_testcase(outside, ".TestA", "test_two") is None
    assert report.nodeid_from_testcase(outside, "........packages.x.tests.test_a", "test_three") is None
    assert (
        report.nodeid_from_testcase("packages/x/tests/test_a.py", "packages.x.tests.test_a.TestA", "test_two")
        == "packages/x/tests/test_a.py::TestA::test_two"
    )


def test_parse_junit_report_counts_outside_rootdir(tmp_path, caplog):
    """The xunit1 shape xdist workers wrote from the main checkout (FEAT-911 TASK-5751 evidence)."""
    path = tmp_path / "result.xml"
    path.write_text(
        '<testsuites><testsuite tests="3" failures="0" errors="0" skipped="0">'
        '<testcase classname=".TestClaudeMultiroundUsage" name="test_after_call_totals" '
        'file="../../../packages/ai-parrot-client-anthropic/tests/unit/test_claude_multiround_usage.py" />'
        '<testcase classname="" name="test_ask_to_image_no_memory_skips_history" '
        'file="../../../packages/ai-parrot-client-anthropic/tests/unit/test_vision_parity.py" />'
        '<testcase classname="test_x" name="test_unknown" />'
        "</testsuite></testsuites>"
    )
    with caplog.at_level("WARNING", logger=report.logger.name):
        result = report.parse_junit_report(
            path, runner="pytest", suite="ai-parrot-client-anthropic[contract]", exit_code=0, duration_s=1.0
        )

    assert (result.status, result.tests, result.nodes) == ("ok", 3, ())
    assert (result.unmapped, result.unmapped_outside_rootdir) == (3, 2)
    warnings = [record for record in caplog.records if "outside the pytest rootdir" in record.getMessage()]
    assert len(warnings) == 1
    assert "ai-parrot-client-anthropic[contract]: 2 junit testcase(s)" in warnings[0].getMessage()


def test_parse_junit_counts(tmp_path):
    path = tmp_path / "result.xml"
    path.write_text('<testsuites><testsuite tests="4" failures="1" errors="1" skipped="1" /></testsuites>')
    result = report.parse_junit(path, suite="a", argv=("pytest",), exit_code=1, duration_s=2.0)
    assert (result.tests, result.passed, result.failed, result.errors, result.skipped, result.status) == (
        4,
        1,
        1,
        1,
        1,
        "failed",
    )


def test_parse_junit_missing_file(tmp_path):
    result = report.parse_junit(tmp_path / "missing.xml", suite="a", argv=("pytest",), exit_code=1, duration_s=1.0)
    assert result.status == "no_junit"
    assert result.tests == 0


def _run_report(status: str, *, exit_code: int = 0, passed: int = 1, errors: int = 0) -> RunReport:
    return RunReport(
        runner="parrot-techwiki",
        suite="parrot-techwiki:sdd/specs/x.spec.md",
        tests=1,
        passed=passed,
        failed=0,
        errors=errors,
        skipped=0,
        duration_s=0.5,
        exit_code=exit_code,
        status=status,
        nodes=(("parrot-techwiki:sdd/specs/x.spec.md::techwiki", "passed" if passed else "error"),),
    )


def test_suite_from_run_report_keeps_a_passing_non_pytest_runner_green(tmp_path):
    """issue:3e39a719b3b2: an exit-code runner writes no junit file, and that alone is not a failure."""
    argv = ("parrot", "sdd", "techwiki", "check", "--json")
    result = report.suite_from_run_report(_run_report("ok"), argv=argv, report_path=tmp_path / "never-written.xml")
    assert (result.status, result.tests, result.passed, result.exit_code, result.argv) == ("ok", 1, 1, 0, argv)
    assert not report._is_failure(result)


def test_suite_from_run_report_maps_missing_evidence_by_file_presence(tmp_path):
    missing = report.suite_from_run_report(_run_report("no_report", passed=0, errors=1), argv=(), report_path=None)
    assert missing.status == "no_junit"
    present = tmp_path / "report.xml"
    present.write_text("not xml", encoding="utf-8")
    unparsable = report.suite_from_run_report(_run_report("no_report", passed=0, errors=1), argv=(), report_path=present)
    assert unparsable.status == "report_parse_error"


def test_render_gate_is_green_for_a_passing_non_pytest_runner(tmp_path):
    """The FEAT-938 closeout shape: green pytest suites plus a passing docs check render a green gate."""
    techwiki = report.suite_from_run_report(
        _run_report("ok"), argv=("parrot",), report_path=tmp_path / "never-written.xml"
    )
    rerun = report.TaskTestRecord(
        "FEAT-695", report.RERUN_RECORD, "final", "dev", "feature", "test", "now", 1, (_result("core"), techwiki)
    )
    output = report.render_markdown({}, [], final_head="final", rerun=rerun, rerun_skip_reason=None)
    assert "Gate: ✅ no new reds" in output
    assert "non-pytest runner failed" not in output
    assert "parrot-techwiki:sdd/specs/x.spec.md ❌" not in output


def test_parse_junit_malformed_and_timed_out(tmp_path):
    path = tmp_path / "bad.xml"
    path.write_text("not xml")
    assert (
        report.parse_junit(path, suite="a", argv=("pytest",), exit_code=1, duration_s=1.0).status
        == "report_parse_error"
    )
    assert (
        report.parse_junit(path, suite="a", argv=("pytest",), exit_code=1, duration_s=1.0, timed_out=True).status
        == "timed_out"
    )


def test_parse_junit_xdist_shape(tmp_path):
    path = tmp_path / "result.xml"
    path.write_text('<testsuite tests="1"><testsuite tests="2" skipped="1" /></testsuite>')
    result = report.parse_junit(path, suite="a", argv=("pytest",), exit_code=0, duration_s=1.0)
    assert (result.tests, result.passed, result.skipped) == (3, 2, 1)


def test_junit_paths_are_unique_per_invocation():
    first = report.junit_path_for("FEAT-695", "TASK-1", "one", 1)
    second = report.junit_path_for("FEAT-695", "TASK-1", "two", 2)
    assert first != second


# FEAT-736 / TASK-4675 -- brief runs (BRIEF-<KEY> feature ids, HOTFIX-<KEY>-<n>
# task ids) used to collapse into `_invalid/junit/_invalid--<suite>--<n>.xml`,
# so two brief tasks overwrote each other's junit XML (issue:0ea4f0acaefd).


def test_junit_path_for_brief_ids():
    path = report.junit_path_for("BRIEF-CS-228", "HOTFIX-CS-228-1", "one", 1)
    assert "_invalid" not in path.parts
    assert "BRIEF-CS-228" in path.parts
    assert path.name.startswith("HOTFIX-CS-228-1--")


def test_junit_path_for_brief_tasks_do_not_collide():
    first = report.junit_path_for("BRIEF-CS-228", "HOTFIX-CS-228-1", "one", 1)
    second = report.junit_path_for("BRIEF-CS-228", "HOTFIX-CS-228-2", "one", 1)
    assert first != second
    assert "_invalid" not in first.parts + second.parts


@pytest.mark.parametrize(
    "bad",
    ["../etc", "a/b", "HOTFIX-a..b-1", "BRIEF-a..b", "BRIEF-CS.228", "hotfix-cs-228-1", "", "HOTFIX-"],
)
def test_junit_path_for_rejects_traversal(bad):
    """A dotted or unsafe key must still fall back to the neutral component."""
    assert report._safe_id(bad) is False
    path = report.junit_path_for("FEAT-695", bad, "one", 1)
    assert path.name.startswith("_invalid--")


def test_junit_path_for_keeps_rerun_sentinel():
    assert report._safe_id("_rerun") is True
    assert report._safe_id("FEAT-695") is True
    assert report._safe_id("TASK-1") is True


def test_append_suite_replaces_same_suite():
    report.append_suite("FEAT-695", "TASK-1", _result("a"), head_sha="one", base_ref="dev", tier="task", source="test")
    report.append_suite("FEAT-695", "TASK-1", _result("b"), head_sha="two", base_ref="dev", tier="task", source="test")
    report.append_suite(
        "FEAT-695",
        "TASK-1",
        _result("a", tests=7, passed=7),
        head_sha="three",
        base_ref="dev",
        tier="task",
        source="test",
    )
    records, notes = report.load_records("FEAT-695")
    assert not notes
    assert records["TASK-1"].attempts == 3
    assert [(item.suite, item.tests) for item in records["TASK-1"].suites] == [("a", 7), ("b", 4)]


def test_append_suite_atomic_concurrent(tmp_path):
    root = str(tmp_path / "shared")
    processes = [multiprocessing.Process(target=_append, args=(root, suite)) for suite in ("a", "b")]
    for process in processes:
        process.start()
    for process in processes:
        process.join()
        assert process.exitcode == 0
    report.os.environ[report.REPORT_ROOT_ENV] = root
    assert {item.suite for item in report.load_records("FEAT-695")[0]["TASK-1"].suites} == {"a", "b"}


def test_report_root_env_override_and_default(monkeypatch, tmp_path):
    monkeypatch.setenv(report.REPORT_ROOT_ENV, str(tmp_path / "override"))
    assert report.report_root() == tmp_path / "override"
    monkeypatch.delenv(report.REPORT_ROOT_ENV)
    assert report.report_root() == Path("/tmp") / f"claude-{report.os.getuid()}" / "sdd-tests"


def test_should_rerun_for_any_nonempty_feature():
    assert not report.should_rerun(0)
    assert report.should_rerun(1)
    assert report.should_rerun(15)


def _record(task_id: str, result, head="final", cached=()):
    return report.TaskTestRecord("FEAT-695", task_id, head, "dev", "task", "test", "now", 1, (result,), cached=cached)


def test_render_aggregates_by_suite_and_marks_failures():
    records = {
        "TASK-1": _record("TASK-1", _result("a")),
        "TASK-2": _record("TASK-2", _result("a", failed=1, passed=3, status="failed")),
    }
    output = report.render_markdown(
        records, ["TASK-1", "TASK-2"], final_head="final", rerun=None, rerun_skip_reason=None
    )
    assert "| a ❌ | 8 | 7 | 1 | 0 | 0 | — | — | — | 2.50s |" in output
    assert "Gate: ⚠️ failures not classified" in output
    assert "Total (per-task invocation totals)" in output


def test_render_no_data_and_stale_marking():
    output = report.render_markdown(
        {"TASK-1": _record("TASK-1", _result(), "old")},
        ["TASK-1", "TASK-2"],
        final_head="final",
        rerun=None,
        rerun_skip_reason=None,
    )
    assert "TASK-1 (stale)" in output
    assert "TASK-2: no data" in output


def test_render_rerun_column_and_skip_reason():
    rerun = _record(report.RERUN_RECORD, _result("a"))
    output = report.render_markdown({}, [], final_head="final", rerun=rerun, rerun_skip_reason=None)
    assert "Final HEAD re-run" in output
    output = report.render_markdown({}, [], final_head="final", rerun=None, rerun_skip_reason="no tasks")
    assert "re-run skipped (no tasks)" in output


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [
        ("new_red", "❌ 1 new red, 0 unknown"),
        ("unknown", "❌ 0 new red, 1 unknown"),
        ("baseline_red", "✅ no new reds"),
    ],
)
def test_gate_uses_final_rerun_verdicts(verdict: str, expected: str) -> None:
    """Rerun-only closeouts must not report a green gate for new failures."""
    result = _result(failed=1, passed=3, status="failed", baseline=(("tests/test_x.py::test_x", verdict),))
    output = report.render_markdown(
        {}, [], final_head="final", rerun=_record(report.RERUN_RECORD, result), rerun_skip_reason=None
    )
    assert f"Gate: {expected}" in output


def test_gate_fresh_rerun_supersedes_task_failures() -> None:
    """Historical task failures must not override fresh passing validation."""
    records = {"TASK-1": _record("TASK-1", _result(failed=1, status="failed"), head="old")}
    output = report.render_markdown(
        records,
        ["TASK-1"],
        final_head="final",
        rerun=_record(report.RERUN_RECORD, _result()),
        rerun_skip_reason=None,
    )
    assert "Gate: ✅ no new reds" in output


def test_render_flags_zero_count_non_ok_status():
    """A suite that never produced counts must not read as green (issue:5b33290f55c9)."""
    records = {"TASK-1": _record("TASK-1", _result("a", tests=0, passed=0, status="timed_out"))}
    output = report.render_markdown(records, ["TASK-1"], final_head="final", rerun=None, rerun_skip_reason=None)
    assert "| a ❌ | 0 | 0 | 0 | 0 | 0 | — | — | — | 1.25s |" in output
    assert "| Total (per-task invocation totals) ❌ |" in output
    assert "Gate: ⚠️ failures not classified" in output


def test_render_flags_non_ok_rerun_suite():
    """A count-less non-ok re-run suite is flagged in the final-head column."""
    rerun = _record(report.RERUN_RECORD, _result("a", tests=0, passed=0, status="no_junit"))
    output = report.render_markdown({}, [], final_head="final", rerun=rerun, rerun_skip_reason=None)
    assert "| 0/0 ❌ |" in output
    assert "Gate: ⚠️ failures not classified" in output


def test_render_marks_stale_rerun_column():
    """The re-run column header reports staleness against the final HEAD."""
    rerun = _record(report.RERUN_RECORD, _result("a"), head="old")
    output = report.render_markdown({}, [], final_head="final", rerun=rerun, rerun_skip_reason=None)
    assert "Final HEAD re-run (stale)" in output
    assert "Gate: ⚠️ final HEAD re-run is stale" in output
    fresh = report.render_markdown(
        {}, [], final_head="final", rerun=_record(report.RERUN_RECORD, _result("a")), rerun_skip_reason=None
    )
    assert "Final HEAD re-run (stale)" not in fresh


def test_render_notes_section():
    """Notes are rendered only when present."""
    output = report.render_markdown(
        {}, [], final_head="final", rerun=None, rerun_skip_reason=None, notes=("skipped corrupt report: bad.json",)
    )
    assert "### Notes" in output
    assert "- skipped corrupt report: bad.json" in output
    assert "### Notes" not in report.render_markdown({}, [], final_head="final", rerun=None, rerun_skip_reason=None)


def test_render_baseline_reds_are_not_new_reds_and_cached_targets_are_counted():
    result = _result(
        failed=1,
        passed=3,
        status="failed",
        baseline=(("tests/test_example.py::test_red", "baseline_red"),),
    )
    record = _record("TASK-1", result, cached=("tests/test_one.py", "tests/test_two.py"))
    output = report.render_markdown(
        {"TASK-1": record}, ["TASK-1"], final_head="final", rerun=None, rerun_skip_reason=None
    )
    assert "| core ❌ | 4 | 3 | 1 | 0 | 0 | 0 | 1 | 0 | 1.25s |" in output
    assert "cached (skipped, unchanged since green): 2 target(s)" in output
    assert "Gate: ✅ no new reds" in output


def test_render_new_red_and_unknown_gate():
    result = _result(
        failed=2,
        passed=2,
        status="failed",
        baseline=(
            ("tests/test_example.py::test_new", "new_red"),
            ("tests/test_example.py::test_unknown", "unknown"),
        ),
    )
    output = report.render_markdown(
        {"TASK-1": _record("TASK-1", result)}, ["TASK-1"], final_head="final", rerun=None, rerun_skip_reason=None
    )
    assert "Gate: ❌ 1 new red, 1 unknown" in output


def test_render_non_pytest_baseline_cells_are_not_applicable():
    output = report.render_markdown(
        {"TASK-1": _record("TASK-1", _result("vitest:admin-ui", failed=1, passed=3, status="failed"))},
        ["TASK-1"],
        final_head="final",
        rerun=None,
        rerun_skip_reason=None,
    )
    assert "| vitest:admin-ui ❌ | 4 | 3 | 1 | 0 | 0 | n/a | n/a | n/a | 1.25s |" in output


def test_append_cached_merges_sorted_targets():
    report.append_cached(
        "FEAT-695", "TASK-1", ("tests/b.py", "tests/a.py"), head_sha="one", base_ref="dev", tier="task", source="test"
    )
    report.append_cached(
        "FEAT-695", "TASK-1", ("tests/a.py", "tests/c.py"), head_sha="two", base_ref="dev", tier="task", source="test"
    )
    assert report.load_records("FEAT-695")[0]["TASK-1"].cached == ("tests/a.py", "tests/b.py", "tests/c.py")


def test_load_records_skips_corrupt_file():
    directory = report.report_root() / "FEAT-695"
    directory.mkdir(parents=True)
    (directory / "bad.json").write_text(json.dumps({"bad": True}))
    records, notes = report.load_records("FEAT-695")
    assert records == {}
    assert notes == ["skipped corrupt report: bad.json"]


def test_load_records_accepts_pre_feat_699_payload():
    directory = report.report_root() / "FEAT-695"
    directory.mkdir(parents=True)
    record = _record("TASK-1", _result())
    payload = report.asdict(record)
    for suite in payload["suites"]:
        suite.pop("nodes")
        suite.pop("unmapped")
        suite.pop("baseline")
    payload.pop("cached")
    (directory / "TASK-1.json").write_text(json.dumps(payload))

    records, notes = report.load_records("FEAT-695")

    assert not notes
    assert records["TASK-1"].suites[0].nodes == ()
    assert records["TASK-1"].suites[0].unmapped == 0
    assert records["TASK-1"].suites[0].baseline == ()
    assert records["TASK-1"].cached == ()


def test_junit_path_for_removes_stale_file() -> None:
    """A stale junit file from an earlier attempt is never reused as a new run's result."""
    path = report.junit_path_for("FEAT-1", "TASK-1", "root", 0)
    path.write_text("<testsuite tests='9'/>", encoding="utf-8")
    again = report.junit_path_for("FEAT-1", "TASK-1", "root", 0)
    assert again == path and not again.exists()


def test_unsafe_ids_are_not_recorded(tmp_path) -> None:
    """Path-traversal ids never write outside the report root."""
    result = report.SuiteResult("root", 1, 1, 0, 0, 0, 0.1, 0, ("pytest",), "ok")
    assert report.append_suite("../..", "TASK-1", result, head_sha="a", base_ref="b", tier="merge", source="t") is None
    assert report.load_records("../..")[0] == {}


def test_render_cached_count_is_a_union_across_tasks():
    """The same cached targets appended to several task records count once (FEAT-830)."""
    result = _result()
    cached = ("tests/test_one.py", "tests/test_two.py")
    records = {"TASK-1": _record("TASK-1", result, cached=cached), "TASK-2": _record("TASK-2", result, cached=cached)}
    output = report.render_markdown(
        records, ["TASK-1", "TASK-2"], final_head="final", rerun=None, rerun_skip_reason=None
    )
    assert "cached (skipped, unchanged since green): 2 target(s)" in output


NOT_RUN = "Gate: ⚠️ not run — no tests selected"


def test_gate_without_evidence_is_not_run():
    """No recorded suite must not read as a green gate (issue:dee91130fa06)."""
    for skip_reason in (None, "no tasks"):
        output = report.render_markdown({}, [], final_head="final", rerun=None, rerun_skip_reason=skip_reason)
        assert NOT_RUN in output
        assert "Gate: ✅" not in output


def test_gate_zero_collected_suites_are_not_run():
    """A suite recorded ok with zero collected tests (pytest exit 5 no-op) is not a green gate."""
    records = {"TASK-1": _record("TASK-1", _result(tests=0, passed=0))}
    output = report.render_markdown(records, ["TASK-1"], final_head="final", rerun=None, rerun_skip_reason=None)
    assert NOT_RUN in output
    assert "Gate: ✅" not in output


def test_gate_fresh_rerun_with_zero_tests_is_not_run():
    """The gate reads the fresh final-HEAD re-run, so per-task tests cannot make an empty re-run green."""
    records = {"TASK-1": _record("TASK-1", _result())}
    rerun = _record(report.RERUN_RECORD, _result(tests=0, passed=0))
    output = report.render_markdown(records, ["TASK-1"], final_head="final", rerun=rerun, rerun_skip_reason=None)
    assert NOT_RUN in output
    assert "Gate: ✅" not in output


def test_gate_cached_only_evidence_stays_green():
    """Targets the green cache proved unchanged since green keep the gate green without a test run."""
    record = report.TaskTestRecord(
        "FEAT-695", "TASK-1", "final", "dev", "task", "test", "now", 1, (), cached=("tests/test_one.py",)
    )
    output = report.render_markdown(
        {"TASK-1": record}, ["TASK-1"], final_head="final", rerun=None, rerun_skip_reason=None
    )
    assert "cached (skipped, unchanged since green): 1 target(s)" in output
    assert "Gate: ✅ no new reds" in output
    assert NOT_RUN not in output


def test_gate_stale_rerun_outranks_not_run():
    """A stale re-run keeps its own warning even when it collected no test."""
    rerun = _record(report.RERUN_RECORD, _result(tests=0, passed=0), head="old")
    output = report.render_markdown({}, [], final_head="final", rerun=rerun, rerun_skip_reason=None)
    assert "Gate: ⚠️ final HEAD re-run is stale" in output
    assert NOT_RUN not in output


def test_module_level_skip_is_mapped_to_its_module(tmp_path) -> None:
    """A module-level skip is attributable; a collection error of the same shape is not."""
    from parrot.flows.dev_loop.test_scope.report import parse_junit_report

    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite tests="2" errors="1" failures="0" skipped="1">'
        '<testcase classname="" name="tests.test_skipped" file="tests/test_skipped.py">'
        '<skipped message="collection skipped">x</skipped></testcase>'
        '<testcase classname="" name="tests.test_broken" file="tests/test_broken.py">'
        '<error message="collection failure">x</error></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    report = parse_junit_report(junit, runner="pytest", suite="s", exit_code=1, duration_s=0.1)

    assert report.nodes == (("tests/test_skipped.py", "skipped"),)
    assert report.unmapped == 1
