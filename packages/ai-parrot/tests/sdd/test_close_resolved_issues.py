"""Package-owned planner compatibility regressions, moved from the legacy suite."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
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
from parrot.knowledge.wiki.ledger.resolution_models import ClosureReceipt, ClosureValidation
from parrot.knowledge.wiki.ledger import closure_store
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.sdd.scripts import close_resolved_issues as closeout_cli
from parrot.sdd.scripts import issue_claims, issue_closure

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

    async def fake_retry(**_: object) -> list[dict[str, object]]:
        return [
            pending.model_dump(mode="json"),
            {**blocked.model_dump(mode="json"), "operation_id": "b" * 64},
            {"operation_id": "c" * 64, "phase": "error", "error": "network unavailable"},
        ]

    monkeypatch.setattr(issue_closure, "confirm_closure", fake_confirm)
    monkeypatch.setattr(issue_closure, "retry_report", fake_retry)

    assert main(["--action", "confirm", "--root", str(tmp_path), "--operation", operation]) == 4
    confirm_output = json.loads(capsys.readouterr().out)
    assert confirm_output["phase"] == "pending_merge"

    assert main(["--action", "retry", "--root", str(tmp_path)]) == 3
    retry_output = json.loads(capsys.readouterr().out)
    assert retry_output["status"] == "conflict"
    assert [row["phase"] for row in retry_output["receipts"]] == ["pending_merge", "blocked", "error"]


@pytest.mark.parametrize(
    ("errors", "complete", "expected"),
    [
        (["invalid input"], False, 2),
        (["invalid input"], True, 2),
        (["invalid input", "command timed out"], True, 4),
        (["transient failure", "revision conflict"], False, 3),
    ],
)
def test_retry_exit_uses_every_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    errors: list[str],
    complete: bool,
    expected: int,
) -> None:
    """Keep row errors visible even when the remaining results determine the exit."""
    rows = [{"operation_id": str(i) * 64, "phase": "error", "error": error} for i, error in enumerate(errors)]
    if complete:
        rows.append({"operation_id": "f" * 64, "phase": "complete"})

    async def fake_retry(**_: object) -> list[dict[str, str]]:
        return rows

    monkeypatch.setattr(issue_closure, "retry_report", fake_retry)
    assert main(["--action", "retry", "--root", str(tmp_path)]) == expected
    report = json.loads(capsys.readouterr().out)
    assert report["receipts"] == rows
    assert report["status"] == {2: "invalid", 3: "conflict", 4: "pending"}[expected]


def test_cli_claim_adopt_and_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Claim locally, adopt the selected worker, and quarantine only an unreadable entry."""
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    service = LedgerService.from_root(tmp_path)
    actor = "agent:claim-cli"
    issue = asyncio.run(service.open_issue("claim cli", "body", discovered_from="spec:FEAT-900", actor=actor))
    binding_file = tmp_path / "binding.json"
    _, ledger_dir, store = issue_closure._storage(tmp_path)
    claim = [
        "--action",
        "claim",
        "--root",
        str(tmp_path),
        "--issue",
        issue,
        "--actor",
        actor,
        "--execution-key",
        "FEAT-900",
        "--supervisor-pid",
        str(os.getpid()),
        "--binding-file",
        str(binding_file),
    ]

    def run(*argv: str) -> tuple[int, dict]:
        """Return the command's exit code and JSON report."""
        capsys.readouterr()
        code = main(list(argv))
        out = capsys.readouterr().out
        return code, json.loads(out[out.index("{") :])

    assert run(*claim, "--reason", "unexpected")[0] == 2
    assert run(*claim, "--dry-run")[0] == 0
    assert not binding_file.exists() and not (ledger_dir / "closure").exists()
    binding_file.symlink_to(tmp_path / "missing.json")
    assert run(*claim)[0] == 2
    assert asyncio.run(service.issue_expectation(issue)).status == "open"
    binding_file.unlink()
    code, report = run(*claim)
    assert code == 0, report
    binding = report["binding"]
    assert json.loads(binding_file.read_text()) == binding
    expectation = asyncio.run(service.issue_expectation(issue))
    assert binding["expectation"] == expectation.model_dump(mode="json") and binding["pid"] == os.getpid()
    assert run(*claim)[0] == 2
    assert run(*claim, "--binding-file", str(tmp_path / "lost-race.json"))[0] == 3
    assert not (tmp_path / "lost-race.json").exists()

    binding["phase"] = "launch_pending"
    binding_file.write_text(json.dumps(binding))
    assert run("--action", "bind-claim", "--root", str(tmp_path), "--binding-file", str(binding_file))[0] == 0

    def worker(_root: Path, previous: issue_claims.ClaimBinding, session: str) -> issue_claims.ClaimBinding:
        """Supply the tmux observation while exercising the real adoption checks and write."""
        assert session == "worker"
        return previous.model_copy(update={"phase": "handed_off", "tmux_session": session, "tmux_pane": "%1"})

    monkeypatch.setattr(issue_claims, "_worker_binding", worker)
    adopt = [
        "--action",
        "adopt-worker",
        "--root",
        str(tmp_path),
        "--issue",
        issue,
        "--tmux-session",
        "worker",
        "--reason",
        "manually started",
    ]
    assert run(*adopt)[0] == 2
    adopt += ["--expected-revision", expectation.lifecycle_event_id]
    path = store._claim_path(issue, expectation.lifecycle_event_id)
    before = path.read_bytes()
    assert run(*adopt, "--dry-run")[0] == 0 and path.read_bytes() == before
    code, report = run(*adopt)
    assert code == 0 and report["binding"]["phase"] == "handed_off"
    assert run(*adopt)[0] == 3

    corrupt = ledger_dir / "closure/operations/corrupt"
    _write(corrupt, "unreadable")
    quarantine = ["--action", "quarantine", "--root", str(tmp_path), "--reason", "broken record"]
    assert run(*quarantine, "--entry", "operations/unknown")[0] == 2
    assert run(*quarantine, "--entry", path.relative_to(ledger_dir / "closure").as_posix())[0] == 2
    assert run(*quarantine, "--entry", "operations/corrupt", "--dry-run")[0] == 0
    assert corrupt.is_file()
    code, report = run(*quarantine, "--entry", "operations/corrupt")
    assert code == 0 and not corrupt.exists()
    destination = Path(report["path"])
    assert (destination / corrupt.name).read_bytes() == b"unreadable"
    assert json.loads((destination / "note.json").read_text())["reason"] == "broken record"


@pytest.mark.parametrize("revision_known", [True, False], ids=["write-failure", "read-and-history-failure"])
def test_cli_claim_reports_claimed_unbound_conflict_with_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], revision_known: bool
) -> None:
    """Report the persisted claim as a conflict and remove the reserved local file."""
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    service = LedgerService.from_root(tmp_path)
    actor = "agent:claim-cli"
    issue = asyncio.run(service.open_issue("claim cli", "body", discovered_from="spec:FEAT-900", actor=actor))
    binding_file = tmp_path / "binding.json"
    _, _, store = issue_closure._storage(tmp_path)

    def fail_write(*_args: object) -> None:
        """Fail while writing the initial binding after file reservation."""
        assert binding_file.is_file()
        raise OSError("binding write failed")

    async def fail_read(*_args: object) -> None:
        """Make the revision unavailable after file reservation."""
        assert binding_file.is_file()
        raise OSError("ledger read failed")

    with monkeypatch.context() as patch:
        if revision_known:
            patch.setattr(type(store), "_write_binding", fail_write)
        else:
            patch.setattr(LedgerService, "issue_expectation", fail_read)
            patch.setattr(LedgerService, "issue_history", fail_read)
        code = main(
            [
                "--action",
                "claim",
                "--root",
                str(tmp_path),
                "--issue",
                issue,
                "--actor",
                actor,
                "--execution-key",
                "FEAT-900",
                "--supervisor-pid",
                str(os.getpid()),
                "--binding-file",
                str(binding_file),
            ]
        )

    expectation = asyncio.run(service.issue_expectation(issue))
    revision = expectation.lifecycle_event_id if revision_known else None
    detail = "binding write failed" if revision_known else "ledger read failed"
    out = capsys.readouterr().out
    assert code == 3
    assert json.loads(out[out.index("{") :]) == {
        "action": "claim",
        "status": "claimed_unbound",
        "issue": issue,
        "revision": revision,
        "error": f"claim conflict: claim {issue} exists but is unbound (revision {revision or 'unknown'}): {detail}",
    }
    assert expectation.status == "claimed"
    assert not binding_file.exists()


def test_exception_report_classifies_unbound_claim_error_as_conflict() -> None:
    """Keep the conflict status even when the underlying failure sounds transient."""
    error = issue_claims.UnboundClaimError(issue_id=ISSUE_A, revision=None, detail="binding lock timed out")

    assert closeout_cli._exception_report("claim", error) == (
        {"action": "claim", "status": "conflict", "error": str(error)},
        3,
    )


def test_audit_and_status_report_unreadable_entries_without_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """List storage problems even when the ledger and its claim rows are absent."""
    _, ledger_dir, _ = issue_closure._storage(tmp_path)
    closure_root = ledger_dir / "closure"
    for action, rows in [("audit-claims", "audits"), ("status", "operations")]:
        assert main(["--action", action, "--root", str(tmp_path)]) == 0
        assert json.loads(capsys.readouterr().out)[rows] == []
    assert not closure_root.exists()
    entries = {"operations/corrupt", f"claims/{'a' * 12}/{'b' * 12}.json"}
    for entry in entries:
        _write(closure_root / entry, "invalid")
    for action, rows in [("audit-claims", "audits"), ("status", "operations")]:
        assert main(["--action", action, "--root", str(tmp_path)]) == 4
        report = json.loads(capsys.readouterr().out)
        assert report["status"] == "pending" and report[rows] == []
        assert set(report["unreadable"]) == entries
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    assert main(["--action", "retry", "--root", str(tmp_path)]) == 3
    assert [row["phase"] for row in json.loads(capsys.readouterr().out)["receipts"]] == ["error"]


@pytest.mark.parametrize(("failed", "errors", "status"), [(2, 0, "ok"), (0, 2, "passed"), (0, 0, "failed")])
def test_contradictory_verdict_and_empty_review_are_refused(
    tmp_path: Path, failed: int, errors: int, status: str
) -> None:
    """A failed runner requires its own baseline evidence and the review requires a summary."""
    head = "a" * 40
    runner = {
        "runner": "pytest",
        "suite": "demo",
        "tests": 1 + failed + errors,
        "passed": 1,
        "failed": failed,
        "errors": errors,
        "skipped": 0,
        "cached": 0,
        "duration_s": 0.1,
        "exit_code": 1,
        "status": status,
    }
    verdict = {"schema": 1, "status": "passed", "tier": "merge", "runners": [runner], "failures": []}

    def artifact(name: str, payload: dict, media_type: str) -> dict:
        """Write and reference the exact evidence bytes."""
        data = json.dumps(payload).encode()
        (tmp_path / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        return {
            "artifact_id": digest,
            "sha256": digest,
            "relative_path": name,
            "size_bytes": len(data),
            "media_type": media_type,
        }

    def check(summary: str | int) -> None:
        """Verify the revision-bound review and verdict."""
        validation = ClosureValidation(
            head_sha=head,
            checked_files={},
            verdict=verdict,
            documentation_only=False,
            review=artifact("review.json", {"head_sha": head, "summary": summary}, "application/json"),
            artifacts=[
                artifact(
                    "verdict.json",
                    {"schema_version": 1, "head_sha": head, "verdict": verdict},
                    closeout_cli._VERDICT_MEDIA_TYPE,
                )
            ],
        )
        closeout_cli._verified_artifacts(tmp_path, validation)

    failure = {"runner": "vitest", "nodeid": "test_old", "verdict": "baseline_red", "excerpt": "baseline"}
    verdict["failures"] = [failure]
    with pytest.raises(ValueError, match="validation_not_executed_or_passing"):
        check("Reviewed")
    failure["runner"] = "pytest"
    check("Reviewed")
    with pytest.raises(ValueError, match="empty_review"):
        check("  ")
    with pytest.raises(ValueError, match="empty_review"):
        check(42)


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


def test_quarantine_refuses_the_claim_limit_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """issue:db7511edc024: the entry-limit key is reported but can never be quarantined."""
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    _, ledger_dir, _ = issue_closure._storage(tmp_path)
    limited = closure_store.ClosureScan(operations={}, unreadable={closure_store.CLAIMS_LIMIT_ENTRY: "limit spent"})
    monkeypatch.setattr(closure_store.ClosureStore, "_scan", lambda self: limited)
    command = ["--action", "quarantine", "--root", str(tmp_path), "--reason", "broken record"]
    command += ["--entry", closure_store.CLAIMS_LIMIT_ENTRY]
    for extra in (["--dry-run"], []):
        assert main([*command, *extra]) == 2
        assert json.loads(capsys.readouterr().out)["status"] == "invalid"
    assert main(["--action", "status", "--root", str(tmp_path)]) == 4
    assert closure_store.CLAIMS_LIMIT_ENTRY in json.loads(capsys.readouterr().out)["unreadable"]
    assert not (ledger_dir / "closure" / "quarantine").exists()


def test_retry_exit_reads_the_unreadable_marker_not_the_error_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """issue:d84b6078a126: the retry action trusts the row marker and never scans the store again."""
    rows = [
        {"operation_id": "a" * 64, "phase": "error", "error": "bad manifest", "error_code": "unreadable_record"},
        {"operation_id": "f" * 64, "phase": "complete"},
    ]

    async def fake_retry(**_: object) -> list[dict[str, str]]:
        """Provide both a marked error and a successful receipt."""
        return rows

    async def no_scan(_store: object) -> None:
        """Fail if the CLI scans again after receiving the rows."""
        raise AssertionError("the retry action must not scan the store again")

    monkeypatch.setattr(issue_closure, "retry_report", fake_retry)
    monkeypatch.setattr(closeout_cli, "_scan_for_cli", no_scan)
    assert main(["--action", "retry", "--root", str(tmp_path)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "conflict" and report["receipts"] == rows
