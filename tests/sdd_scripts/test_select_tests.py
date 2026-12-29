"""Tests for scripts/sdd/select_tests.py (FEAT-563 TASK-3310)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.sdd.select_tests import main


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=root, check=True, capture_output=True
    )


@pytest.fixture
def fixture_monorepo(tmp_path: Path) -> Path:
    """git-initialised tree: packages/a/{src/pa/x.py,tests/test_x.py}, packages/b/…, tests/test_root.py, pytest.ini."""
    files = {
        "pytest.ini": "[pytest]\n",
        "packages/a/src/pa/x.py": "X = 1\n",
        "packages/a/tests/test_x.py": "def test_x():\n    assert True\n",
        "packages/b/src/pb/y.py": "from pa.x import X\n",
        "packages/b/tests/test_y.py": "def test_y():\n    assert True\n",
        "tests/test_root.py": "def test_root():\n    assert True\n",
    }
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    return tmp_path


def _write_index(root: Path, payload: dict[str, object]) -> Path:
    """Write a per-spec index fixture and return its repo-relative path."""
    index = root / "sdd/tasks/index/fixture.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps(payload))
    return index.relative_to(root)


def test_cli_json_and_exit_codes(fixture_monorepo, capsys):
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")
    rc = main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tier"] == "merge"
    assert all(len({inv["distribution"]}) == 1 for inv in payload["invocations"])


def test_empty_task_plan_exits_2(fixture_monorepo):
    assert main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo)]) == 2


def test_empty_task_plan_verdict_is_blocked_json_only(fixture_monorepo, capsys):
    """Verdict mode turns an empty task plan into the structured blocked payload."""
    rc = main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--verdict"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert rc == 2
    assert payload["status"] == "blocked"
    assert payload["notes"]
    assert captured.err == ""


@pytest.mark.parametrize(("failed", "expected_status", "expected_exit"), [(False, "passed", 0), (True, "failed", 1)])
def test_select_tests_verdict_mode_json_only(
    fixture_monorepo, tmp_path, monkeypatch, capsys, failed, expected_status, expected_exit
):
    """Verdict mode captures child output, parses the adapter report, and maps exit codes."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod
    from test_scope.datatypes import Invocation, ScopePlan, TestTarget

    target = "packages/a/tests/test_x.py"
    plan = ScopePlan(
        tier="task",
        invocations=(
            Invocation(
                distribution="a",
                argv=("pytest", target),
                targets=(TestTarget(path=target, distribution="a", reason="declared"),),
            ),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(kernel, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])

    def _run(argv, **kwargs):
        report_path = Path(
            next(value for value in argv if value.startswith("--junitxml=")).removeprefix("--junitxml=")
        ).resolve()
        failure = '<failure message="broken">assert False</failure>' if failed else ""
        report_path.write_text(
            f'<testsuites><testsuite tests="1" failures="{int(failed)}">'
            '<testcase file="packages/a/tests/test_x.py" classname="packages.a.tests.test_x" name="test_x">'
            f"{failure}</testcase></testsuite></testsuites>"
        )
        return SimpleNamespace(returncode=int(failed), stdout="child stdout\n", stderr="child stderr\n")

    monkeypatch.setattr(select_tests_mod.subprocess, "run", _run)
    log_dir = tmp_path / "validation"
    rc = main(
        [
            "--tier",
            "task",
            "--base",
            "HEAD",
            "--worktree",
            str(fixture_monorepo),
            "--verdict",
            "--no-baseline",
            "--log-dir",
            str(log_dir),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert rc == expected_exit
    assert payload["status"] == expected_status
    assert captured.err == ""
    assert "child stdout" not in captured.out
    assert "child stdout" in (log_dir / "validation.log").read_text()


def test_index_contract_selects_declared_operands(fixture_monorepo, capsys):
    """An explicit contract selects its operands instead of import-derived targets."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    contract = kernel.contract.contract_to_header(
        kernel.contract.parse_spec_contract(
            "### Validation Contract\n\ntests:\n- packages/a/tests/test_x.py\nmarkers: none\n"
        )
    )
    index = _write_index(
        fixture_monorepo,
        {"feature_id": "FEAT-699", "base_branch": "main", "test_contract": contract, "tasks": []},
    )

    assert main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--index", str(index)]) == 0

    output = capsys.readouterr().out
    assert "packages/a/tests/test_x.py" in output
    assert "packages/b/tests/test_y.py" not in output


def test_malformed_contract_exits_2(fixture_monorepo):
    """Malformed explicit contracts fail closed rather than selecting fallback tests."""
    index = _write_index(fixture_monorepo, {"feature_id": "FEAT-699", "test_contract": {"schema": 1}})

    assert main(["--tier", "merge", "--worktree", str(fixture_monorepo), "--index", str(index)]) == 2


def test_feature_tier_fresh_by_default(fixture_monorepo, monkeypatch):
    """Feature runs bypass the green cache unless ``--use-cache`` was explicitly selected."""
    from scripts.sdd.select_tests import _load_kernel

    _load_kernel()
    import test_scope.green_cache as green_cache

    calls: list[str] = []
    monkeypatch.setattr(green_cache, "filter_cached", lambda *args, **kwargs: calls.append("cache") or args[1])

    common = ["--tier", "feature", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--feature", "FEAT-699"]
    assert main(common) == 0
    assert calls == []
    assert main([*common, "--use-cache"]) == 0
    assert calls == ["cache"]


def test_merge_run_uses_cache_second_time(fixture_monorepo, capsys):
    """A green merge run caches an unchanged file for its next feature-scoped run."""
    (fixture_monorepo / "pyproject.toml").write_text("[project]\nname = 'fixture-root'\nversion = '0.0.0'\n")
    (fixture_monorepo / "packages/a/pyproject.toml").write_text("[project]\nname = 'a'\nversion = '0.0.0'\n")
    _git(fixture_monorepo, "add", "pyproject.toml", "packages/a/pyproject.toml")
    _git(fixture_monorepo, "commit", "-qm", "cache metadata")
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")

    command = [
        "--tier",
        "merge",
        "--base",
        "HEAD",
        "--worktree",
        str(fixture_monorepo),
        "--feature",
        "FEAT-699",
        "--report-task",
        "TASK-4450",
        "--run",
    ]
    assert main(command) == 0
    capsys.readouterr()
    assert main(command) == 0
    assert "# cached: packages/a/tests/test_x.py" in capsys.readouterr().out


@pytest.mark.parametrize(("status", "expected"), [("baseline_red", 0), ("new_red", 1)])
def test_baseline_verdict_controls_failure_exit(fixture_monorepo, monkeypatch, status, expected):
    """Only a baseline-red failed node may turn an otherwise red invocation green."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as sel
    import test_scope.baseline as baseline
    from test_scope.datatypes import BaselineVerdict, Invocation, ScopePlan, TestTarget

    target = "packages/a/tests/test_x.py"
    plan = ScopePlan(
        tier="merge",
        invocations=(
            Invocation(
                distribution="a",
                argv=("pytest", target),
                targets=(TestTarget(path=target, distribution="a", reason="declared"),),
            ),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(kernel, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])

    real_run = sel.subprocess.run

    def _failed_run(argv, **kwargs):
        if not any(str(value).startswith("pytest") for value in argv):
            return real_run(argv, **kwargs)
        junit = Path(next(value for value in argv if value.startswith("--junitxml=")).removeprefix("--junitxml="))
        junit.write_text(
            '<testsuites><testsuite tests="1" failures="1">'
            '<testcase file="packages/a/tests/test_x.py" classname="packages.a.tests.test_x" name="test_x">'
            "<failure />"
            "</testcase></testsuite></testsuites>"
        )
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(sel.subprocess, "run", _failed_run)
    monkeypatch.setattr(
        baseline,
        "classify_failures",
        lambda **kwargs: (BaselineVerdict(kwargs["failed_nodeids"][0], status),),
    )

    assert (
        main(
            [
                "--tier",
                "merge",
                "--base",
                "HEAD",
                "--worktree",
                str(fixture_monorepo),
                "--feature",
                "FEAT-699",
                "--report-task",
                "TASK-4450",
                "--run",
            ]
        )
        == expected
    )


def test_bad_flag_exits_2():
    assert main(["--tier", "nope"]) == 2


def test_select_tests_on_fixture_monorepo(fixture_monorepo):
    task_file = fixture_monorepo / "task.md"
    task_file.write_text("## Validation Commands\n\n- `pytest packages/a/tests/test_x.py -q`\n")
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")

    rc = main(
        ["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--task-file", "task.md", "--run"]
    )
    assert rc == 0

    (fixture_monorepo / "packages/a/tests/test_x.py").write_text("def test_x():\n    assert False\n")
    rc = main(
        ["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--task-file", "task.md", "--run"]
    )
    assert rc == 1


def test_run_core_change_without_contract_is_a_note_never_an_escalation(fixture_monorepo, capsys, monkeypatch):
    """FEAT-699 re-baseline of the FEAT-563 core-escalation CLI test.

    Without a test contract the plan is the bounded fallback (file-level mirror + depth-1 direct
    importers). A core hit is demoted to a "covered by nightly" note: no suite target, nothing in
    `escalated` / `skipped_escalations`, and the FEAT-604 ledger is neither consulted nor written —
    a green run on a non-escalated invocation proves nothing about a suite."""
    from scripts.sdd.select_tests import _load_kernel

    _load_kernel()  # ensures test_scope is importable as a top-level module
    import test_scope.context as ctx
    import test_scope.select as select_mod
    from test_scope.policy import ScopePolicy as RealScopePolicy

    monkeypatch.setattr(select_mod, "ScopePolicy", lambda: RealScopePolicy(core_fanin_threshold=1))

    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")

    rc = main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run"])
    assert rc == 0
    capsys.readouterr()  # discard the first call's shell-line + subprocess output
    assert ctx.read_ledger(fixture_monorepo) == {}

    main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "fallback"
    assert payload["escalated"] == []
    assert payload["skipped_escalations"] == []
    assert [hit["path"] for hit in payload["core_hits"]] == ["packages/a/src/pa/x.py"]
    assert any("covered by nightly" in note for note in payload["notes"])
    targets = [target for invocation in payload["invocations"] for target in invocation["targets"]]
    assert targets, "the bounded fallback must still plan the mirror/importer files"
    assert {target["reason"] for target in targets} <= {"mirror", "import"}
    assert all(target["path"].endswith(".py") for target in targets)


def test_cli_fresh_process_green_core_change_exits_zero(tmp_path):
    """Regression (FEAT-699 review): `select_tests.py` run as its own process — exactly how the merge
    gate and `/sdd-done` invoke it — must not crash after a green run whose diff touches a
    `CORE_PATHS` file. TASK-4445 removed the only import that made `test_scope.context` an attribute
    of the kernel package; the in-process pytest suite masked it because sibling tests import that
    submodule first."""
    from scripts.sdd.select_tests import _load_kernel

    _load_kernel()
    from test_scope.policy import CORE_PATHS

    core_file = CORE_PATHS[0]  # forced core hit — no fan-in needed
    parts = core_file.split("/")
    assert parts[0] == "packages" and parts[2] == "src", core_file
    mirror_test = f"packages/{parts[1]}/tests/test_{Path(core_file).stem}.py"
    for rel, body in {
        "pytest.ini": "[pytest]\n",
        core_file: "X = 1\n",
        mirror_test: "def test_core():\n    assert True\n",
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body)
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    (tmp_path / core_file).write_text("X = 2\n")

    script = Path(__file__).resolve().parents[2] / "scripts/sdd/select_tests.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--tier", "merge", "--base", "HEAD", "--worktree", str(tmp_path), "--run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr
    assert "covered by nightly" in proc.stdout


def test_run_red_fallback_run_leaves_ledger_untouched(fixture_monorepo, monkeypatch):
    """FEAT-699 re-baseline of the FEAT-563 re-arm test (R14/AC9c).

    Re-arming only ever applied to an *escalated* invocation, and `plan_tests` can no longer
    emit one (TASK-4542 retired the escalation-ledger writes), so `--run` must never drop or
    refresh a ledger record. This is now a regression guard: the CLI leaves the ledger alone."""
    from scripts.sdd.select_tests import _load_kernel

    _load_kernel()
    import test_scope.context as ctx
    import test_scope.select as select_mod
    from test_scope.policy import ScopePolicy as RealScopePolicy

    monkeypatch.setattr(select_mod, "ScopePolicy", lambda: RealScopePolicy(core_fanin_threshold=1))

    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")
    ctx.record_green_escalation(fixture_monorepo, ["a", "b"], [])
    before = ctx.read_ledger(fixture_monorepo)
    assert set(before) == {"a", "b"}

    (fixture_monorepo / "packages/a/tests/test_x.py").write_text("def test_x():\n    assert False\n")
    rc = main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run"])
    assert rc == 1  # "a"'s mirror test failed; "b"'s importer test passed

    assert ctx.read_ledger(fixture_monorepo) == before

def _captured_argvs(monkeypatch) -> list[list[str]]:
    """Record the pytest argvs `--run` dispatches, without executing them.

    Only pytest invocations are intercepted: `test_scope.select` shells out to
    `git diff` through the same `subprocess` module, and stubbing that too would
    break change detection before any invocation is ever planned.
    """
    import scripts.sdd.select_tests as sel

    seen: list[list[str]] = []
    real_run = sel.subprocess.run

    def _fake_run(argv, **kwargs):
        argv = list(argv)
        if any("pytest" in part for part in argv):
            seen.append(argv)
            return SimpleNamespace(returncode=0)
        return real_run(argv, **kwargs)

    monkeypatch.setattr(sel.subprocess, "run", _fake_run)
    return seen


def test_run_without_timeout_adds_no_timeout_flag(fixture_monorepo, monkeypatch):
    """Default behaviour is unchanged: no --timeout token reaches pytest."""
    seen = _captured_argvs(monkeypatch)
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")

    rc = main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run"])

    assert rc == 0
    assert seen, "expected at least one planned invocation"
    for argv in seen:
        assert not any(a.startswith("--timeout") for a in argv), argv


def test_run_with_timeout_appends_flag_to_every_invocation(fixture_monorepo, monkeypatch):
    """--timeout N reaches every pytest subprocess so a hang fails loudly, by name."""
    seen = _captured_argvs(monkeypatch)
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")

    rc = main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run", "--timeout", "60"])

    assert rc == 0
    assert seen, "expected at least one planned invocation"
    for argv in seen:
        assert argv[-1] == "--timeout=60", argv


def test_run_with_timeout_skips_non_pytest_runners(fixture_monorepo, monkeypatch):
    """--timeout is a pytest-timeout flag: a parrot-e2e invocation must run without it (issue:ff5038630b3b).

    `parrot e2e run` rejects an unknown `--timeout` option before starting, so appending it
    turned every E2E row of a merge-gate report into a false "non-pytest runner failed".
    """
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod
    from test_scope.datatypes import Invocation, ScopePlan, TestTarget

    pytest_target = "packages/a/tests/test_x.py"
    e2e_plan = "sdd/tasks/e2e/user-memory-recall-e2e.md"
    plan = ScopePlan(
        tier="merge",
        invocations=(
            Invocation(
                distribution="a",
                argv=("pytest", pytest_target),
                targets=(TestTarget(path=pytest_target, distribution="a", reason="declared"),),
            ),
            Invocation(
                distribution="e2e",
                argv=("parrot", "e2e", "run", "--plan", e2e_plan, "--owner-id", "sdd-coder"),
                targets=(TestTarget(path=e2e_plan, distribution="e2e", reason="declared", runner="parrot-e2e"),),
                runner="parrot-e2e",
            ),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )
    monkeypatch.setattr(kernel, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])
    seen: list[list[str]] = []

    def _run(argv, **kwargs):
        seen.append(list(argv))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(select_tests_mod.subprocess, "run", _run)

    rc = main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run", "--timeout", "300"])

    assert rc == 0
    by_runner = {argv[0]: argv for argv in seen}
    assert set(by_runner) == {"pytest", "parrot"}, seen
    assert by_runner["pytest"][-1] == "--timeout=300", by_runner["pytest"]
    assert by_runner["parrot"] == ["parrot", "e2e", "run", "--plan", e2e_plan, "--owner-id", "sdd-coder"]


def _vitest_scope_plan(worktree: Path):
    """Return a scoped Vitest plan rooted at the fixture UI cwd."""
    from test_scope.datatypes import Invocation, ScopePlan, TestTarget

    cwd = "packages/ui"
    executable = str(worktree / cwd / "node_modules/.bin/vitest")
    target = "src/form.test.ts"
    return ScopePlan(
        tier="task",
        invocations=(
            Invocation(
                distribution="admin-ui",
                argv=(executable, "run", "--reporter=junit", "--outputFile=unused.xml", target),
                targets=(TestTarget(path=target, distribution="admin-ui", reason="declared", runner="vitest"),),
                runner="vitest",
                cwd=cwd,
                report_path="unused.xml",
                report_format="junit",
            ),
        ),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )


def test_run_vitest_uses_direct_binary_and_configured_cwd(fixture_monorepo, monkeypatch):
    """Legacy --run launches the planned local binary from the invocation cwd."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod

    plan = _vitest_scope_plan(fixture_monorepo)
    monkeypatch.setattr(kernel, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])
    calls: list[tuple[list[str], Path]] = []

    def _run(argv, worktree, *, cwd=None, **kwargs):
        calls.append((list(argv), cwd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(select_tests_mod, "_run_in_worktree", _run)

    rc = main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run"])

    assert rc == 0
    assert calls == [(list(plan.invocations[0].argv), fixture_monorepo / "packages/ui")]
    assert calls[0][0][0].endswith("/packages/ui/node_modules/.bin/vitest")
    assert "pnpm" not in calls[0][0]


def test_run_vitest_missing_binary_is_non_green(fixture_monorepo, monkeypatch, capsys):
    """Legacy --run reports an unstartable local binary without invoking a package manager."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod

    plan = _vitest_scope_plan(fixture_monorepo)
    monkeypatch.setattr(kernel, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])

    def _run(argv, worktree, *, cwd=None, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    monkeypatch.setattr(select_tests_mod, "_run_in_worktree", _run)

    rc = main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run"])

    captured = capsys.readouterr()
    assert rc == 1
    assert "could not start test runner" in captured.err
    assert "node_modules/.bin/vitest" in captured.err
    assert "pnpm" not in captured.err


def test_verdict_vitest_missing_binary_is_blocked_with_evidence(fixture_monorepo, tmp_path, monkeypatch, capsys):
    """Verdict mode preserves cwd, diagnostics, and evidence for a missing Vitest binary."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod

    plan = _vitest_scope_plan(fixture_monorepo)
    monkeypatch.setattr(kernel, "plan_tests", lambda **_: plan)
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])
    calls: list[tuple[list[str], Path]] = []

    def _run(argv, **kwargs):
        calls.append((list(argv), kwargs["cwd"]))
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    monkeypatch.setattr(select_tests_mod.subprocess, "run", _run)
    log_dir = tmp_path / "validation"

    rc = main(
        [
            "--tier",
            "task",
            "--base",
            "HEAD",
            "--worktree",
            str(fixture_monorepo),
            "--verdict",
            "--no-baseline",
            "--log-dir",
            str(log_dir),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert rc == 1
    assert captured.err == ""
    assert payload["status"] == "blocked"
    assert payload["runners"][0]["status"] == "environment_error"
    assert any("Vitest could not start" in note for note in payload["notes"])
    assert payload["evidence"] == [
        "validation/00-vitest-admin-ui.xml",
        "validation/validation.log",
    ]
    assert calls[0][1] == fixture_monorepo / "packages/ui"
    assert calls[0][0][0].endswith("/packages/ui/node_modules/.bin/vitest")
    assert "pnpm" not in calls[0][0]


def test_select_tests_flags_absent_is_identical(fixture_monorepo, monkeypatch):
    """The report flags leave the original pytest argv untouched when absent."""
    seen = _captured_argvs(monkeypatch)
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")

    assert main(["--tier", "merge", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--run"]) == 0

    assert seen
    for argv in seen:
        assert not any(argument.startswith("--junitxml=") for argument in argv), argv


def test_select_tests_records(fixture_monorepo, monkeypatch, tmp_path):
    """A flagged run writes the parsed suite result under its task report."""
    from scripts.sdd.select_tests import _load_kernel

    _load_kernel()
    import test_scope.report as report_mod
    import scripts.sdd.select_tests as sel

    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    (fixture_monorepo / "packages/a/src/pa/x.py").write_text("X = 2\n")
    real_run = sel.subprocess.run

    def _fake_run(argv, **kwargs):
        if any("pytest" in part for part in argv):
            junit_argument = next(part for part in argv if part.startswith("--junitxml="))
            Path(junit_argument.removeprefix("--junitxml=")).write_text(
                '<testsuites><testsuite tests="2" failures="0" errors="0" skipped="1" /></testsuites>'
            )
            return SimpleNamespace(returncode=0)
        return real_run(argv, **kwargs)

    monkeypatch.setattr(sel.subprocess, "run", _fake_run)

    assert (
        main(
            [
                "--tier",
                "merge",
                "--base",
                "HEAD",
                "--worktree",
                str(fixture_monorepo),
                "--feature",
                "FEAT-695",
                "--report-task",
                "TASK-4412",
                "--run",
            ]
        )
        == 0
    )

    records, notes = report_mod.load_records("FEAT-695")
    record = records["TASK-4412"]
    assert notes == []
    assert record.head_sha
    assert record.base_ref == "HEAD"
    assert record.source == "select_tests"
    assert all(suite.tests == 2 and suite.passed == 1 and suite.skipped == 1 for suite in record.suites)
    assert all(suite.argv[-1].startswith("--junitxml=") for suite in record.suites)

def test_empty_plan_selection_error(fixture_monorepo, monkeypatch, tmp_path):
    """A flagged empty plan produces a reportable selection-error result."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import test_scope.report as report_mod
    from test_scope.datatypes import ScopePlan

    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(
        kernel,
        "plan_tests",
        lambda **_: ScopePlan(
            tier="merge",
            invocations=(),
            escalated=(),
            core_hits=(),
            skipped_escalations=(),
            notes=(),
            cap_hits={},
            cap_impacted={},
        ),
    )
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])

    assert (
        main(
            [
                "--tier",
                "merge",
                "--worktree",
                str(fixture_monorepo),
                "--feature",
                "FEAT-695",
                "--report-task",
                "TASK-4412",
                "--run",
            ]
        )
        == 0
    )

    records, _ = report_mod.load_records("FEAT-695")
    record = records["TASK-4412"]
    assert record.notes == ("selection_error: no test invocations planned",)
    assert record.suites[0].status == "selection_error"


# -- TASK-4543: --verdict fails closed and honours an overall deadline -------------------


def _write_runner_config(root: Path, body: str) -> None:
    (root / ".parrot").mkdir(parents=True, exist_ok=True)
    (root / ".parrot/test_runners.toml").write_text(body)


def test_verdict_blocked_on_malformed_runner_config(fixture_monorepo, capsys):
    """Malformed .parrot/test_runners.toml yields one blocked verdict, not a traceback."""
    _write_runner_config(fixture_monorepo, "this is not = = toml\n")

    rc = main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--verdict"])

    captured = capsys.readouterr()
    assert rc == 2
    assert captured.err == ""
    payload = json.loads(captured.out)  # exactly one object, nothing else
    assert payload["status"] == "blocked"
    assert "test_runners.toml" in " ".join(payload["notes"])


def test_non_verdict_mode_keeps_stderr_error_on_malformed_config(fixture_monorepo, capsys):
    """Without --verdict the pre-existing stderr contract is unchanged."""
    _write_runner_config(fixture_monorepo, "this is not = = toml\n")

    rc = main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo)])

    captured = capsys.readouterr()
    assert rc == 2
    assert "error:" in captured.err
    assert captured.out == ""


def test_verdict_blocked_on_unknown_runner_kind(fixture_monorepo, capsys):
    """A runner kind with no adapter blocks instead of escaping as KeyError."""
    _write_runner_config(fixture_monorepo, '[runners.not-a-runner]\ntimeout_s = 10\n')

    rc = main(["--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo), "--verdict"])

    captured = capsys.readouterr()
    assert rc == 2
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["status"] == "blocked"
    assert "not-a-runner" in " ".join(payload["notes"])


def _two_invocation_plan():
    from test_scope.datatypes import Invocation, ScopePlan, TestTarget

    def _inv(dist: str, target: str):
        return Invocation(
            distribution=dist,
            argv=("pytest", target),
            targets=(TestTarget(path=target, distribution=dist, reason="declared"),),
        )

    return ScopePlan(
        tier="task",
        invocations=(_inv("a", "packages/a/tests/test_x.py"), _inv("b", "packages/b/tests/test_y.py")),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )


def _green_junit_runner(monkeypatch, select_tests_mod, calls):
    """subprocess.run stub that writes a passing junit report and records each call."""

    def _run(argv, **kwargs):
        calls.append(kwargs.get("timeout"))
        report_path = Path(
            next(value for value in argv if value.startswith("--junitxml=")).removeprefix("--junitxml=")
        ).resolve()
        report_path.write_text(
            '<testsuites><testsuite tests="1" failures="0">'
            '<testcase file="packages/a/tests/test_x.py" classname="packages.a.tests.test_x" name="test_x">'
            "</testcase></testsuite></testsuites>"
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(select_tests_mod.subprocess, "run", _run)


def test_timeout_total_zero_disables_the_overall_cap(fixture_monorepo, tmp_path, monkeypatch, capsys):
    """--timeout-total 0 leaves each invocation's own timeout untouched."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod

    monkeypatch.setattr(kernel, "plan_tests", lambda **_: _two_invocation_plan())
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])
    calls: list[int | None] = []
    _green_junit_runner(monkeypatch, select_tests_mod, calls)

    rc = main(
        [
            "--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo),
            "--verdict", "--no-baseline", "--timeout-total", "0",
            "--log-dir", str(tmp_path / "validation"),
        ]
    )

    captured = capsys.readouterr()
    assert rc == 0
    assert json.loads(captured.out)["status"] == "passed"
    # The pytest registry default (60s) reaches subprocess.run unclamped, for both invocations.
    assert calls == [60, 60]


def test_exhausted_overall_deadline_marks_unstarted_invocations_timed_out(
    fixture_monorepo, tmp_path, monkeypatch, capsys
):
    """Finished evidence is kept; only unfinished invocations are timed_out (spec S9)."""
    from scripts.sdd.select_tests import _load_kernel

    kernel = _load_kernel()
    import scripts.sdd.select_tests as select_tests_mod

    monkeypatch.setattr(kernel, "plan_tests", lambda **_: _two_invocation_plan())
    monkeypatch.setattr(kernel, "changed_files", lambda *_: [])
    calls: list[int | None] = []
    _green_junit_runner(monkeypatch, select_tests_mod, calls)

    # Burn the whole budget inside the first invocation: the clock jumps past the cap once.
    ticks = iter([0.0, 0.0, 0.0, 0.0, 10_000.0, 10_000.0, 10_000.0, 10_000.0, 10_000.0, 10_000.0])
    monkeypatch.setattr(select_tests_mod.time, "monotonic", lambda: next(ticks, 10_000.0))

    rc = main(
        [
            "--tier", "task", "--base", "HEAD", "--worktree", str(fixture_monorepo),
            "--verdict", "--no-baseline", "--timeout-total", "60",
            "--log-dir", str(tmp_path / "validation"),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert rc == 1  # a timed-out runner is not a pass
    assert captured.err == ""
    # Exactly one child was launched; the second never started.
    assert len(calls) == 1
    runners = payload["runners"]
    assert len(runners) == 2
    assert "overall deadline exceeded" in (tmp_path / "validation" / "validation.log").read_text()


def _invocation(*paths: str, runner: str = "pytest"):
    """Build a minimal invocation stand-in with the given pytest operands."""
    return SimpleNamespace(runner=runner, targets=tuple(SimpleNamespace(path=p) for p in paths))


@pytest.mark.parametrize(
    ("paths", "returncode", "runner", "expected"),
    [
        (("tests/integration/oauth2/conftest.py",), 5, "pytest", True),
        (("pkg/tests/conftest.py", "pkg/tests/helpers.py"), 5, "pytest", True),
        (("pkg/tests/unit/_fakes.py",), 5, "pytest", True),
        # Real failures and real tests are never softened.
        (("tests/integration/oauth2/conftest.py",), 1, "pytest", False),
        (("tests/integration/oauth2/conftest.py",), 0, "pytest", False),
        (("pkg/tests/test_x.py",), 5, "pytest", False),
        (("pkg/tests/x_test.py",), 5, "pytest", False),
        (("pkg/tests/conftest.py", "pkg/tests/test_x.py"), 5, "pytest", False),
        (("pkg/tests",), 5, "pytest", False),
        (("pkg/tests/test_x.py::test_a",), 5, "pytest", False),
        (("pkg/tests/conftest.py",), 5, "vitest", False),
        ((), 5, "pytest", False),
    ],
)
def test_collection_noop_only_for_support_files(paths, returncode, runner, expected):
    """pytest exit 5 is a no-op only when every operand is an explicit non-test .py file."""
    from scripts.sdd.select_tests import _is_collection_noop

    assert _is_collection_noop(_invocation(*paths, runner=runner), returncode) is expected


@pytest.mark.parametrize(
    ("returncode", "argv", "expected"),
    [
        # Everything deselected by the tier's marker filter: the companion group runs these.
        (5, ["pytest", "-q", "-m", "not e2e and not integration", "pkg/tests/test_x.py"], True),
        (5, ["pytest", "-q", "pkg/tests/test_x.py"], False),  # no filter: collecting nothing is a failure
        (1, ["pytest", "-q", "-m", "not integration", "pkg/tests/test_x.py"], False),  # real failures stay failures
        (4, ["pytest", "-q", "-m", "not integration", "pkg/tests/test_x.py"], False),  # usage error stays one
    ],
)
def test_collection_noop_when_marker_filter_deselects_everything(returncode, argv, expected):
    """With a -m expression active, pytest exit 5 only means the group has nothing to run."""
    from scripts.sdd.select_tests import _is_collection_noop

    assert _is_collection_noop(_invocation("pkg/tests/test_x.py"), returncode, argv) is expected
