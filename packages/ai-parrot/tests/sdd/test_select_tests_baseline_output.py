"""Exercise baseline failures through both selector output modes."""

import json
import sys
from pathlib import Path

import pytest

from parrot.sdd.scripts import select_tests


@pytest.mark.parametrize("structured", [False, True])
def test_unavailable_baseline_is_visible_and_blocks_gate(
    structured: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failed comparison exposes its cause and exits nonzero in both CLI modes."""
    kernel = select_tests._load_kernel()
    from test_scope.datatypes import Invocation, ScopePlan, TestTarget

    test_file = tmp_path / "test_failure.py"
    test_file.write_text("def test_failure():\n    assert False\n", encoding="utf-8")
    target = TestTarget("test_failure.py", "root", "declared")
    invocation = Invocation("root", (sys.executable, "-m", "pytest", "-q", "test_failure.py"), (target,))
    plan = ScopePlan("feature", (invocation,), (), (), (), ())
    monkeypatch.setattr(kernel, "changed_files", lambda *_args: [])
    monkeypatch.setattr(kernel, "plan_tests", lambda **_kwargs: plan)
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    args = [
        "--tier",
        "feature",
        "--worktree",
        str(tmp_path),
        "--base",
        "missing-base",
        "--run",
        "--feature",
        "FEAT-9",
        "--report-task",
        "_rerun",
        "--no-ledger",
    ]
    if structured:
        args.append("--verdict")

    result = select_tests.main(args)
    output = capsys.readouterr().out

    assert result == 1
    if structured:
        verdict = json.loads(output)
        assert verdict["status"] == "failed"
        assert any("baseline unknown: cannot resolve base ref" in note for note in verdict["notes"])
    else:
        assert "# baseline unknown: cannot resolve base ref" in output
