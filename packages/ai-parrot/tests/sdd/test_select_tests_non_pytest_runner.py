"""issue:3e39a719b3b2: ``select_tests --run`` records a non-pytest runner through its own adapter.

A non-pytest runner (``parrot-techwiki`` here) never writes the pytest junit file. Before the fix the ``--run``
loop parsed that absent file anyway, so a docs check that exited 0 was recorded as ``no_junit`` and the
rendered gate read ``❌ non-pytest runner failed`` for a green feature.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts import select_tests

_SPEC = "sdd/specs/x.spec.md"
_ARGV = ("parrot", "sdd", "techwiki", "check", "--spec", _SPEC, "--root", ".", "--json")


def _techwiki_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan exactly one parrot-techwiki invocation, as the feature tier does for a docs-required spec."""
    kernel = select_tests._load_kernel()
    from test_scope.datatypes import Invocation, ScopePlan

    plan = ScopePlan(
        tier="feature",
        invocations=(
            Invocation(
                distribution=_SPEC,
                argv=_ARGV,
                targets=(),
                runner="parrot-techwiki",
                report_format="exit-code",
            ),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(kernel, "changed_files", lambda worktree, base_ref: [])
    monkeypatch.setattr(kernel, "plan_tests", lambda **_kwargs: plan)


def _fake_runner(monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], returncode: int) -> list[dict]:
    """Replace the child process with a docs check that prints ``payload`` and exits ``returncode``."""
    calls: list[dict] = []

    def fake_run(argv, worktree, *, cwd=None, **kwargs):
        calls.append({"argv": list(argv), **kwargs})
        return subprocess.CompletedProcess(list(argv), returncode, stdout=json.dumps(payload) + "\n", stderr="")

    monkeypatch.setattr(select_tests, "_run_in_worktree", fake_run)
    return calls


def _run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> int:
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    worktree = tmp_path / "wt"
    worktree.mkdir()
    return select_tests.main(
        [
            "--tier",
            "feature",
            "--worktree",
            str(worktree),
            "--base",
            "HEAD",
            "--run",
            "--feature",
            "FEAT-9",
            "--report-task",
            "_rerun",
            "--no-ledger",
            "--no-baseline",
        ]
    )


def _recorded_suites() -> list:
    from test_scope import report

    records, _notes = report.load_records("FEAT-9")
    return [suite for record in records.values() for suite in record.suites]


def test_passing_docs_check_is_recorded_green(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _techwiki_plan(monkeypatch)
    payload = {
        "policy": "required",
        "status": "ok",
        "present": ["wiki/x.md"],
        "missing": [],
        "empty": [],
        "reason_codes": [],
    }
    calls = _fake_runner(monkeypatch, payload, 0)

    rc = _run(monkeypatch, tmp_path)

    assert rc == 0
    assert calls and calls[0]["capture_output"] is True
    assert '"status": "ok"' in capsys.readouterr().out  # the captured output is still shown on the CLI
    suites = _recorded_suites()
    assert [(s.status, s.tests, s.passed, s.exit_code) for s in suites] == [("ok", 1, 1, 0)], suites

    from test_scope import report

    records, _notes = report.load_records("FEAT-9")
    rerun = records.pop(report.RERUN_RECORD)
    output = report.render_markdown(records, [], final_head=rerun.head_sha, rerun=rerun, rerun_skip_reason=None)
    assert "non-pytest runner failed" not in output


def test_failing_docs_check_is_recorded_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _techwiki_plan(monkeypatch)
    payload = {
        "policy": "required",
        "status": "invalid",
        "present": [],
        "missing": ["wiki/x.md"],
        "empty": [],
        "reason_codes": ["docs_page_missing"],
    }
    _fake_runner(monkeypatch, payload, 1)

    rc = _run(monkeypatch, tmp_path)
    capsys.readouterr()

    assert rc == 1
    suites = _recorded_suites()
    assert [(s.status, s.errors, s.exit_code) for s in suites] == [("failed", 1, 1)], suites
