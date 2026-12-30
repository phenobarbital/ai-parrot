"""Package-owned planner compatibility regressions, moved from the legacy suite."""

from __future__ import annotations

import importlib
import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts.close_resolved_issues import (
    IndexReadError,
    _default_runner,
    _reconcile_jira,
    _task_file,
    close_resolved_issues,
    collect_links,
    main,
)
from parrot.knowledge.wiki.ledger.resolution_models import ClosureReceipt
from parrot.sdd.scripts import close_resolved_issues as closeout_cli
from parrot.sdd.scripts import issue_closure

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
        self.calls: list[list[str]] = []
        self.closed: list[list[str]] = []
        self.jira_calls: list[list[str]] = []
        self.jira_rc = 0
        self.jira_out = 'banner\n{"project": "NAV", "dry_run": false, "epics": {}, "outcomes": []}'
        self.jira_err: str | None = None

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess:
        self.calls.append(args)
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


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("status", ["open", "claimed", "closed", "unknown"])
def test_compatibility_planner_never_writes(worktree: Path, dry_run: bool, status: str) -> None:
    """Neither task verification nor about-file overlap gives the planner authority to write."""
    _with_jira_block(worktree)
    ledger = FakeLedger({ISSUE_A: _issue(status, "pkg/a.py")}, close_rc=1, close_err="read-only file system")
    report = close_resolved_issues(
        worktree=worktree,
        index_path=Path(INDEX),
        base="origin/dev",
        changed_files={"pkg/a.py"},
        ledger=ledger,
        dry_run=dry_run,
    )
    by_id = {row.issue_id: row for row in report.issues}
    assert set(by_id) == {ISSUE_A, ISSUE_B, ISSUE_SPEC}
    assert all(row.outcome == "skipped" and row.resolved_by is None for row in by_id.values())
    assert by_id[ISSUE_A].detail == "missing_resolution"
    assert "unverified_tasks" in by_id[ISSUE_SPEC].detail
    assert ledger.calls == []
    assert report.jira is None


def test_legacy_import_shim_is_the_package_module() -> None:
    """Keep the old import path on the same module object."""
    assert importlib.import_module("scripts.sdd.close_resolved_issues") is importlib.import_module(
        "parrot.sdd.scripts.close_resolved_issues"
    )


def _with_jira_block(worktree: Path) -> None:
    _write(worktree / "sdd/config.json", json.dumps({"jira": {"project": "NAV"}}))


def test_jira_helper_uses_close_only_and_retains_partial_report(worktree: Path) -> None:
    _with_jira_block(worktree)
    ledger = FakeLedger({})
    ledger.jira_rc = 1
    report, detail = _reconcile_jira(worktree, [ISSUE_A], "agent:sdd-done", ledger)
    assert ledger.jira_calls == [
        ["jira", "push", "--close-only", "--json", "--actor", "agent:sdd-done", "--issue", ISSUE_A]
    ]
    assert report == {"project": "NAV", "dry_run": False, "epics": {}, "outcomes": []}
    assert detail == ""


def test_jira_helper_skips_unconfigured_worktree(worktree: Path) -> None:
    ledger = FakeLedger({})
    assert _reconcile_jira(worktree, [ISSUE_A], "agent:sdd-done", ledger) == (None, "")
    assert ledger.calls == []


@pytest.mark.parametrize(
    "output,stderr,detail",
    [
        ("", "jira boom", "jira boom"),
        ("not json", "", "not json"),
        ("", "x" * 300 + "RealCause: boom", ("x" * 300 + "RealCause: boom")[-200:]),
    ],
)
def test_jira_helper_preserves_failure_detail(worktree: Path, output: str, stderr: str, detail: str) -> None:
    _with_jira_block(worktree)
    ledger = FakeLedger({})
    ledger.jira_rc, ledger.jira_out, ledger.jira_err = 1, output, stderr
    assert _reconcile_jira(worktree, [ISSUE_A], "agent:sdd-done", ledger) == (None, detail)


def test_jira_helper_reports_invalid_configuration(worktree: Path) -> None:
    _write(worktree / "sdd/config.json", "{")
    ledger = FakeLedger({})
    report, detail = _reconcile_jira(worktree, [ISSUE_A], "agent:sdd-done", ledger)
    assert report is None and detail
    assert ledger.calls == []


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


def test_brief_done_task_requires_verification(tmp_path: Path) -> None:
    task_id = "HOTFIX-demo-1"
    task_file = "sdd/briefs/demo/tasks/HOTFIX-demo-1-fix.md"
    _write(tmp_path / task_file, f"# Brief task\n\n**Discovered-from**: `{ISSUE_A}`\n")
    index = {
        "feature_id": "BRIEF-demo",
        "type": "brief",
        "ledger_issues": [ISSUE_A, ISSUE_B],
        "tasks": [{"id": task_id, "status": "done", "file": task_file}],
    }
    index_path = tmp_path / "sdd/briefs/demo.index.json"
    ledger = FakeLedger({ISSUE_A: _issue("open", "pkg/a.py")})
    _write(index_path, json.dumps(index))
    report = close_resolved_issues(worktree=tmp_path, index_path=index_path, base="origin/dev", ledger=ledger)
    by_id = {row.issue_id: row for row in report.issues}
    assert by_id[ISSUE_A].tasks == [task_id]
    assert "unverified_tasks" in by_id[ISSUE_A].detail
    assert by_id[ISSUE_B].tasks == []
    assert "no_attributed_tasks" in by_id[ISSUE_B].detail
    assert ledger.calls == []

    index["tasks"][0]["verification"] = "verified"
    _write(index_path, json.dumps(index))
    report = close_resolved_issues(worktree=tmp_path, index_path=index_path, base="origin/dev", ledger=ledger)
    assert report.issues[0].outcome == "skipped"
    assert report.issues[0].detail == "missing_resolution"


@pytest.mark.parametrize("bad", ["issue:broken", "issue:aaaaaaaaaaaa-extra"])
def test_malformed_association_is_visible(tmp_path: Path, capsys: pytest.CaptureFixture[str], bad: str) -> None:
    _write(tmp_path / INDEX, json.dumps({"feature_id": "FEAT-900", "ledger_issues": [bad]}))
    assert _run_main(tmp_path, INDEX) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "malformed issue identifier" in captured.err
    assert bad in captured.err


@pytest.mark.parametrize("entries", [[{}], [{"id": "TASK-1"}, {"id": "TASK-1"}]])
def test_invalid_task_entries_are_reported(tmp_path: Path, entries: list[dict]) -> None:
    with pytest.raises(ValueError, match="invalid or repeated task ID"):
        collect_links(tmp_path, {"tasks": entries})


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


def test_omitted_action_is_a_read_only_migration_preview(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path / INDEX, json.dumps({"feature_id": "FEAT-1", "tasks": []}))

    assert _run_main(tmp_path, INDEX) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["action"] == "plan"
    assert "omitted" in output["warning"]
    assert "--action plan" in output["next_command"]


@pytest.mark.parametrize("action", ["plan", "record-resolution", "prepare", "confirm", "retry", "status"])
def test_each_action_reports_missing_required_arguments(action: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--action", action]) == 2
    output = json.loads(capsys.readouterr().out)
    assert output["action"] == action
    assert output["status"] == "invalid"


def test_record_resolution_dry_run_reads_the_confined_index_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    index_path = tmp_path / INDEX
    resolution_path = tmp_path / "resolution.json"
    _write(index_path, json.dumps({"feature_id": "FEAT-1", "tasks": []}))
    _write(
        resolution_path,
        json.dumps(
            {
                "issue_id": ISSUE_A,
                "outcome": "deferred",
                "reason": "not ready",
                "task_ids": [],
                "commit_shas": [],
                "resolution_files": [],
            }
        ),
    )
    original = index_path.read_bytes()

    assert (
        main(
            [
                "--action",
                "record-resolution",
                "--worktree",
                str(tmp_path),
                "--index",
                INDEX,
                "--resolution-file",
                str(resolution_path),
                "--dry-run",
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "would-record"
    assert output["resolution"]["issue_id"] == ISSUE_A
    assert index_path.read_bytes() == original


def test_confirm_and_retry_propagate_phase_exit_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    operation = "a" * 64
    pending = ClosureReceipt(
        operation_id=operation,
        phase="pending_merge",
        issue_results={},
        event_ids={},
        pr_number=None,
        integration_sha=None,
        observed_base_sha=None,
        error_code="integration_pending",
        detail="retry after merge",
    )
    blocked = pending.model_copy(update={"phase": "blocked", "error_code": "closure_conflict"})

    async def fake_confirm(**_: object) -> ClosureReceipt:
        return pending

    async def fake_retry(**_: object) -> list[ClosureReceipt]:
        return [pending, blocked]

    monkeypatch.setattr(issue_closure, "confirm_closure", fake_confirm)
    monkeypatch.setattr(issue_closure, "retry_closures", fake_retry)

    assert main(["--action", "confirm", "--root", str(tmp_path), "--operation", operation]) == 4
    confirm_output = json.loads(capsys.readouterr().out)
    assert confirm_output["phase"] == "pending_merge"

    assert main(["--action", "retry", "--root", str(tmp_path)]) == 3
    retry_output = json.loads(capsys.readouterr().out)
    assert retry_output["status"] == "conflict"


@pytest.mark.parametrize(("action", "code"), [("prepare", 0), ("confirm", 4)])
def test_completed_preparation_is_not_reported_as_pending(action: str, code: int) -> None:
    receipt = ClosureReceipt(
        operation_id="a" * 64,
        phase="prepared",
        issue_results={},
        event_ids={},
        pr_number=None,
        integration_sha=None,
        observed_base_sha=None,
        error_code=None,
        detail="",
    )

    assert closeout_cli._receipt_report(action, receipt)[1] == code


def test_status_is_read_only_and_uses_its_report_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[Path] = []

    def fake_status(root: Path) -> tuple[dict, int]:
        seen.append(root)
        return {"action": "status", "status": "pending", "operations": [], "pending": ["a" * 64]}, 4

    monkeypatch.setattr(closeout_cli, "_status_report", fake_status)
    assert main(["--action", "status", "--root", str(tmp_path)]) == 4
    assert seen == [tmp_path]
    assert json.loads(capsys.readouterr().out)["status"] == "pending"


def test_jira_helper_timeout_is_reported(worktree: Path) -> None:
    """A Jira push that exceeds its limit leaves the close in place and says why (issue 9547)."""
    _with_jira_block(worktree)

    class _Hanging(FakeLedger):
        def __call__(self, args: list[str]) -> subprocess.CompletedProcess:
            if args[0] == "jira":
                raise subprocess.TimeoutExpired(["wikitoolkit", "ledger", *args], 300)
            return super().__call__(args)

    report, detail = _reconcile_jira(worktree, [ISSUE_A], "agent:sdd-done", _Hanging({}))
    assert report is None
    assert detail.startswith("jira push timed out after 300s")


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
