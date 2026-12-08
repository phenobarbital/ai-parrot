"""Tests for ``scripts.sdd.close_resolved_issues`` — the /sdd-done ledger close step."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.sdd.close_resolved_issues import (
    IndexReadError,
    _default_runner,
    _task_file,
    close_resolved_issues,
    collect_links,
    main,
)

ISSUE_A = "issue:aaaaaaaaaaaa"
ISSUE_B = "issue:bbbbbbbbbbbb"
ISSUE_SPEC = "issue:cccccccccccc"
ISSUE_BODY = "issue:dddddddddddd"
INDEX = "sdd/tasks/index/demo.json"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    _write(
        tmp_path / "sdd/specs/demo.spec.md",
        f'---\nid: FEAT-900\nsource: "ledger {ISSUE_SPEC} via /sdd-fix"\n---\n\n# Spec\n\nRelated: {ISSUE_BODY}\n',
    )
    _write(
        tmp_path / "sdd/tasks/completed/TASK-10-one.md",
        f"# TASK-10\n\n**Discovered-from**: `{ISSUE_A}` (ledger, severity major)\n",
    )
    _write(tmp_path / "sdd/tasks/completed/TASK-11-two.md", f"# TASK-11\n\ndiscovered_from: {ISSUE_B}, {ISSUE_A}\n")
    _write(tmp_path / "sdd/tasks/active/TASK-12-three.md", "# TASK-12\n\nNo link.\n")
    index = {
        "feature": "demo",
        "feature_id": "FEAT-900",
        "spec": "sdd/specs/demo.spec.md",
        "tasks": [
            {"id": "TASK-10", "status": "done", "verification": "verified"},
            {"id": "TASK-11", "status": "done", "verification": "verified"},
            {"id": "TASK-12", "status": "done", "verification": "partial"},
        ],
    }
    _write(tmp_path / INDEX, json.dumps(index))
    return tmp_path


class FakeLedger:
    """Records ledger calls; ``show`` answers from a dict of issues."""

    def __init__(self, issues: dict[str, dict], close_rc: int = 0, close_err: str = "") -> None:
        self.issues = issues
        self.close_rc = close_rc
        self.close_err = close_err
        self.closed: list[list[str]] = []
        self.jira_calls: list[list[str]] = []
        self.jira_rc = 0
        self.jira_out = 'banner\n{"project": "NAV", "dry_run": false, "epics": {}, "outcomes": []}'
        self.jira_err: str | None = None

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess:
        if args[0] == "show":
            issue = self.issues.get(args[1])
            if issue is None:
                return subprocess.CompletedProcess(args, 1, "", "not found")
            # Mimic the navconfig banner printed before the JSON.
            return subprocess.CompletedProcess(args, 0, "banner line\n" + json.dumps({"issue": issue}), "")
        if args[0] == "jira":
            self.jira_calls.append(args)
            stderr = self.jira_err if self.jira_err is not None else ("jira boom" if self.jira_rc else "")
            return subprocess.CompletedProcess(args, self.jira_rc, self.jira_out, stderr)
        self.closed.append(args)
        return subprocess.CompletedProcess(args, self.close_rc, "", self.close_err)


def _issue(status: str, *paths: str) -> dict:
    return {"status": status, "about": [f"sym:{p}#Thing" for p in paths]}


def test_collect_links_reads_tasks_and_spec_frontmatter_only(worktree: Path) -> None:
    links = collect_links(worktree, json.loads((worktree / INDEX).read_text()))
    assert links[ISSUE_A] == {"TASK-10", "TASK-11"}
    assert links[ISSUE_B] == {"TASK-11"}
    assert links[ISSUE_SPEC] == {"TASK-10", "TASK-11", "TASK-12"}
    assert ISSUE_BODY not in links


def test_closes_only_when_both_keys_hold(worktree: Path) -> None:
    ledger = FakeLedger(
        {
            ISSUE_A: _issue("claimed", "pkg/a.py"),
            ISSUE_B: _issue("open", "pkg/untouched.py"),
            ISSUE_SPEC: _issue("open", "pkg/a.py"),
        }
    )
    report = close_resolved_issues(
        worktree=worktree, index_path=Path(INDEX), base="origin/dev", changed_files={"pkg/a.py"}, ledger=ledger
    )
    by_id = {o.issue_id: o for o in report.issues}
    assert by_id[ISSUE_A].outcome == "closed"
    assert by_id[ISSUE_A].resolved_by == "task:TASK-10"
    assert by_id[ISSUE_B].outcome == "skipped" and "files" in by_id[ISSUE_B].detail
    # Spec-linked issue covers TASK-12, which is only "partial".
    assert by_id[ISSUE_SPEC].outcome == "skipped" and "TASK-12" in by_id[ISSUE_SPEC].detail
    assert [c[1] for c in ledger.closed] == [ISSUE_A]
    assert ledger.closed[0][-3:] == ["--resolved-by", "task:TASK-10", "--force"]


def test_already_closed_issue_is_left_alone(worktree: Path) -> None:
    ledger = FakeLedger({ISSUE_A: _issue("closed", "pkg/a.py")})
    report = close_resolved_issues(
        worktree=worktree, index_path=Path(INDEX), base="origin/dev", changed_files={"pkg/a.py"}, ledger=ledger
    )
    by_id = {o.issue_id: o for o in report.issues}
    assert by_id[ISSUE_A].detail == "already closed"
    assert by_id[ISSUE_B].outcome == "error"  # unknown to the fake ledger
    assert ledger.closed == []


def test_dry_run_never_writes(worktree: Path) -> None:
    ledger = FakeLedger({ISSUE_A: _issue("open", "pkg/a.py")})
    report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=ledger,
        dry_run=True,
    )
    assert {o.issue_id: o.outcome for o in report.issues}[ISSUE_A] == "would-close"
    assert ledger.closed == []


def test_read_only_ledger_is_reported_not_raised(worktree: Path) -> None:
    ledger = FakeLedger(
        {ISSUE_A: _issue("open", "pkg/a.py")}, close_rc=1, close_err="OSError: [Errno 30] Read-only file system"
    )
    report = close_resolved_issues(
        worktree=worktree, index_path=Path(INDEX), base="origin/dev", changed_files={"pkg/a.py"}, ledger=ledger
    )
    assert {o.issue_id: o.outcome for o in report.issues}[ISSUE_A] == "read-only"


def _with_jira_block(worktree: Path) -> None:
    _write(worktree / "sdd/config.json", json.dumps({"jira": {"project": "NAV"}}))


def test_close_runs_jira_reconcile(worktree: Path) -> None:
    """FEAT-986: closed issues are handed to `ledger jira push --close-only`."""
    _with_jira_block(worktree)
    ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    ledger.jira_rc = 1  # A partial Jira failure still prints the report that /sdd-done must keep.
    report = close_resolved_issues(
        worktree=worktree, index_path=Path(INDEX), base="origin/dev", changed_files={"pkg/a.py"}, ledger=ledger
    )
    assert ledger.jira_calls == [
        ["jira", "push", "--close-only", "--json", "--actor", "agent:sdd-done", "--issue", ISSUE_A]
    ]
    assert report.jira == {"project": "NAV", "dry_run": False, "epics": {}, "outcomes": []}
    assert report.jira_detail == ""


def test_close_skips_jira_without_block(worktree: Path) -> None:
    ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})

    report = close_resolved_issues(
        worktree=worktree, index_path=Path(INDEX), base="origin/dev", changed_files={"pkg/a.py"}, ledger=ledger
    )

    assert ledger.jira_calls == []
    assert report.jira is None
    assert report.jira_detail == ""


def test_close_skips_jira_on_dry_run_or_no_close(worktree: Path) -> None:
    _with_jira_block(worktree)
    dry_run_ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    dry_run_report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=dry_run_ledger,
        dry_run=True,
    )
    no_close_ledger = FakeLedger({ISSUE_A: _issue("closed", "pkg/a.py")})
    no_close_report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=no_close_ledger,
    )

    assert dry_run_ledger.jira_calls == []
    assert dry_run_report.jira is None
    assert no_close_ledger.jira_calls == []
    assert no_close_report.jira is None


def test_close_jira_failure_never_raises(worktree: Path) -> None:
    _with_jira_block(worktree)
    failed_ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    failed_ledger.jira_rc = 1
    failed_ledger.jira_out = ""

    failed_report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=failed_ledger,
    )
    assert {outcome.issue_id: outcome.outcome for outcome in failed_report.issues}[ISSUE_A] == "closed"
    assert failed_report.jira is None
    assert "jira boom" in failed_report.jira_detail

    malformed_ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    malformed_ledger.jira_out = "not json"
    malformed_report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=malformed_ledger,
    )
    assert {outcome.issue_id: outcome.outcome for outcome in malformed_report.issues}[ISSUE_A] == "closed"
    assert malformed_report.jira is None
    assert malformed_report.jira_detail == "not json"

    _write(worktree / "sdd/config.json", "{")
    invalid_config_ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    invalid_config_report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=invalid_config_ledger,
    )
    assert {outcome.issue_id: outcome.outcome for outcome in invalid_config_report.issues}[ISSUE_A] == "closed"
    assert invalid_config_report.jira is None
    assert invalid_config_report.jira_detail
    assert invalid_config_ledger.jira_calls == []


def test_close_jira_detail_keeps_stderr_tail(worktree: Path) -> None:
    """Failed push whose stderr is 'x' * 300 + 'RealCause: boom' → jira_detail ends with 'RealCause: boom'."""
    _with_jira_block(worktree)
    ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    ledger.jira_rc = 1
    ledger.jira_out = ""
    stderr = "x" * 300 + "RealCause: boom"
    ledger.jira_err = stderr

    report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=ledger,
    )
    assert {outcome.issue_id: outcome.outcome for outcome in report.issues}[ISSUE_A] == "closed"
    assert report.jira is None
    assert len(report.jira_detail) == 200
    assert report.jira_detail == stderr[-200:]
    assert report.jira_detail.endswith("RealCause: boom")


def test_feature_without_links_is_a_no_op(tmp_path: Path) -> None:
    _write(tmp_path / INDEX, json.dumps({"feature_id": "FEAT-1", "tasks": [{"id": "TASK-1", "status": "done"}]}))
    ledger = FakeLedger({})
    report = close_resolved_issues(worktree=tmp_path, index_path=Path(INDEX), base="origin/dev", ledger=ledger)
    assert report.issues == []


def test_task_file_from_brief_index_entry(tmp_path: Path) -> None:
    task_id = "HOTFIX-demo-1"
    fallback = tmp_path / "sdd" / "tasks" / "completed" / f"{task_id}-fallback.md"
    brief_task = tmp_path / "sdd" / "briefs" / "demo" / "tasks" / f"{task_id}-fix.md"
    _write(fallback, "# Fallback\n")
    _write(brief_task, "# Brief task\n")

    assert _task_file(tmp_path, task_id, "sdd/briefs/demo/tasks/HOTFIX-demo-1-fix.md") == brief_task


def test_brief_done_task_counts_as_verified(tmp_path: Path) -> None:
    task_id = "HOTFIX-demo-1"
    task_file = "sdd/briefs/demo/tasks/HOTFIX-demo-1-fix.md"
    _write(tmp_path / task_file, f"# Brief task\n\n**Discovered-from**: `{ISSUE_A}`\n")
    index = {
        "feature_id": "BRIEF-demo",
        "type": "brief",
        "tasks": [{"id": task_id, "status": "done", "file": task_file}],
    }
    index_path = tmp_path / "sdd" / "briefs" / "demo.index.json"
    _write(index_path, json.dumps(index))
    ledger = FakeLedger({ISSUE_A: _issue("open", "pkg/a.py")})

    report = close_resolved_issues(
        worktree=tmp_path,
        index_path=index_path,
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=ledger,
        dry_run=True,
    )
    assert report.issues[0].outcome == "would-close"

    index["type"] = "feature"
    _write(index_path, json.dumps(index))
    report = close_resolved_issues(
        worktree=tmp_path,
        index_path=index_path,
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=ledger,
        dry_run=True,
    )
    assert report.issues[0].outcome == "skipped"
    assert "not verified" in report.issues[0].detail


def test_resolve_issues_dry_run_on_brief_worktree(tmp_path: Path) -> None:
    task_id = "HOTFIX-demo-1"
    task_file = "sdd/briefs/demo/tasks/HOTFIX-demo-1-fix.md"
    _write(
        tmp_path / task_file,
        "# Brief task\n" f"\n**Discovered-from**: `{ISSUE_A}`\n" f"**Discovered-from**: `{ISSUE_B}`\n",
    )
    index_path = tmp_path / "sdd" / "briefs" / "demo.index.json"
    _write(
        index_path,
        json.dumps(
            {
                "feature_id": "BRIEF-demo",
                "type": "brief",
                "tasks": [{"id": task_id, "status": "done", "file": task_file}],
            }
        ),
    )
    ledger = FakeLedger(
        {
            ISSUE_A: _issue("open", "pkg/fixed.py"),
            ISSUE_B: _issue("open", "pkg/untouched.py"),
        }
    )

    report = close_resolved_issues(
        worktree=tmp_path,
        index_path=index_path,
        base="origin/dev",
        changed_files={"pkg/fixed.py"},
        ledger=ledger,
        dry_run=True,
    )
    outcomes = {issue.issue_id: issue for issue in report.issues}
    assert outcomes[ISSUE_A].outcome == "would-close"
    assert outcomes[ISSUE_B].outcome == "skipped"
    assert "files" in outcomes[ISSUE_B].detail
    assert ledger.closed == []


def _run_main(worktree: Path, index: str) -> int:
    return main(["--worktree", str(worktree), "--index", index, "--base", "HEAD", "--dry-run"])


def test_main_refuses_missing_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = _run_main(tmp_path, "sdd/briefs/missing.index.json")
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("close_resolved_issues: cannot read index ")
    assert str(tmp_path.resolve() / "sdd/briefs/missing.index.json") in lines[0]


def test_main_refuses_malformed_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / INDEX, '{"tasks": [')
    rc = _run_main(tmp_path, INDEX)
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("close_resolved_issues: cannot read index ")


def test_main_refuses_deeply_nested_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / INDEX, "[" * 100000)
    rc = _run_main(tmp_path, INDEX)
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("close_resolved_issues: cannot read index ")


def test_main_refuses_oversized_integer_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / INDEX, "1" + "0" * 5000)
    rc = _run_main(tmp_path, INDEX)
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("close_resolved_issues: cannot read index ")


def test_main_refuses_non_object_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / INDEX, "[]")
    rc = _run_main(tmp_path, INDEX)
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert "expected a JSON object, got list" in lines[0]


def test_close_resolved_issues_raises_index_read_error(tmp_path: Path) -> None:
    with pytest.raises(IndexReadError) as error:
        close_resolved_issues(
            worktree=tmp_path,
            index_path=Path("sdd/missing.json"),
            base="HEAD",
            dry_run=True,
        )

    assert isinstance(error.value, ValueError)
    assert error.value.path == tmp_path / "sdd/missing.json"
    assert isinstance(error.value.__cause__, FileNotFoundError)


def test_close_jira_timeout_is_reported(worktree: Path) -> None:
    """A Jira push that exceeds its limit leaves the close in place and says why (issue 9547)."""
    _with_jira_block(worktree)

    class _Hanging(FakeLedger):
        def __call__(self, args: list[str]) -> subprocess.CompletedProcess:
            if args[0] == "jira":
                raise subprocess.TimeoutExpired(["wikitoolkit", "ledger", *args], 300)
            return super().__call__(args)

    report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=_Hanging({ISSUE_A: _issue("claimed", "pkg/a.py")}),
    )
    assert {outcome.issue_id: outcome.outcome for outcome in report.issues}[ISSUE_A] == "closed"
    assert report.jira is None
    assert report.jira_detail.startswith("jira push timed out after 300s")


@pytest.mark.parametrize(("args", "timeout"), [(["jira", "push"], 300), (["show", ISSUE_A], None)])
def test_default_runner_limits_only_the_jira_call(
    monkeypatch: pytest.MonkeyPatch, args: list[str], timeout: int | None
) -> None:
    seen: dict = {}

    def _run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _run)
    _default_runner(args)
    assert seen["timeout"] == timeout
