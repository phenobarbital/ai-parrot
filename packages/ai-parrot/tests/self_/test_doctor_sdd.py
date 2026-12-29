"""C15 SDD readiness checks + C14 scopes (FEAT-633 rev 0.2/0.3, TASK-4080).

The parrot.sdd.* modules may not exist when this task lands (TASK-4091/4299 come later): every
test here must pass BOTH with them absent (checks report 'unavailable' as informational) and present.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest
from click.testing import CliRunner

from parrot.cli import cli
from parrot.self_ import doctor


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@x", *args], check=True, capture_output=True
    )


@pytest.fixture(autouse=True)
def _host_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests describe the host path even when they run inside Claude Code's sandbox."""
    monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)


@pytest.fixture
def ready_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo satisfying EVERY C15 + rev 0.5 C23 prerequisite: bare origin with 'dev', tracked ledger, ignored
    worktrees, config, the `.gitattributes` ledger lines and the four ledger hooks."""
    from parrot.knowledge.wiki.claude_code.installer import _install_ledger_hooks  # verified: installer.py:973

    # Isolate from the developer's git config: a global `commit.gpgsign=true` would make the seed commits below
    # wait on a pinentry prompt.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("WORKTREE_BASE_PATH", raising=False)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "dev", str(origin)], check=True)
    repo = tmp_path / "repo"
    subprocess.run(["git", "-C", str(origin), "config", "receive.denyDeleteCurrent", "ignore"], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True)
    (repo / "sdd/tasks").mkdir(parents=True)
    (repo / "sdd/tasks/.id_ledger.json").write_text('{"task": 0, "feature": 0}\n')
    (repo / "sdd/config.json").write_text(json.dumps({"base_branch": "dev", "hotfix_base": "main"}) + "\n")
    (repo / ".gitignore").write_text("/.parrot/worktrees/\n")
    # Bare lines, no installer marker block: `doctor._check_ledger_attributes` only requires the two merge=union lines.
    (repo / ".gitattributes").write_text(
        "sdd/ledger/events.jsonl merge=union\nsdd/ledger/archive/*.jsonl merge=union\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "seed")
    _git(repo, "push", "-q", "-u", "origin", "dev")
    _install_ledger_hooks(repo)  # after the seed commit, so the pre-commit ledger hook never fires here
    real_which = shutil.which
    monkeypatch.setattr(
        doctor.shutil,
        "which",
        lambda name, path=None: real_which(name, path=path) if path is not None else f"/usr/bin/{name}",
    )  # gh, jq, claude present; launcher probes honour their explicit PATH
    monkeypatch.setattr(doctor.subprocess, "run", _gh_ok(doctor.subprocess.run))
    monkeypatch.setattr(doctor, "_check_bwrap_sandbox", list)  # OS-level check, tested separately
    return repo


def _gh_ok(real_run):
    """Pass-through for git; fake `gh auth status` → exit 0."""

    def run(cmd, *a, **k):
        if cmd[:3] == ["gh", "auth", "status"]:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *a, **k)

    return run


def test_ready_repo_has_no_sdd_failures(ready_repo: Path) -> None:
    checks = doctor._check_sdd(ready_repo)
    assert checks and not doctor.failed(checks), [c.model_dump() for c in doctor.failed(checks)]


def test_ruff_check_reports_missing_ruff_with_fix(ready_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:e6118efc7c50: doctor resolves ruff like the merge gate and fails without it, naming the install."""
    from parrot.flows.dev_loop.sdd_coder import lint

    assert {c.name: c for c in doctor._check_sdd(ready_repo)}["sdd: ruff"].ok
    monkeypatch.setattr(lint, "resolve_bin", lambda name: None)
    check = doctor._check_ruff()
    assert not check.ok and not check.informational
    assert "ruff>=0.4" in check.fix
    assert check in doctor.failed([check])
    monkeypatch.setattr(lint, "resolve_bin", lambda name: "/opt/venv/bin/ruff")
    check = doctor._check_ruff()
    assert check.ok and "/opt/venv/bin/ruff" in check.detail


def test_ruff_check_without_sdd_coder_is_informational(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lazy import can be absent without failing doctor."""
    monkeypatch.setitem(sys.modules, "parrot.flows.dev_loop.sdd_coder.lint", None)

    check = doctor._check_ruff()

    assert check.name == "sdd: ruff"
    assert check.ok and check.informational
    assert check.detail == "sdd-coder modules unavailable in this build"
    assert not check.fix


def test_project_conventions_check_is_informational(tmp_path: Path) -> None:
    """A gap is ok=False but informational; a filled repository is ok=True."""
    check = doctor._check_project_conventions(tmp_path)
    assert not check.ok and check.informational and check.detail and check.fix
    assert not doctor.failed([check])
    rule = tmp_path / ".agent" / "rules" / "codebase-conventions.md"
    rule.parent.mkdir(parents=True)
    rule.write_text("rules\n", encoding="utf-8")
    (tmp_path / "sdd").mkdir()
    (tmp_path / "sdd" / "CONVENTIONS.md").write_text("# Filled in\n", encoding="utf-8")
    check = doctor._check_project_conventions(tmp_path)
    assert check.ok and check.informational


def test_gap_cause_may_contain_the_old_separator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both doctor checks preserve the full cause and the separate fix."""
    monkeypatch.setattr("parrot.sdd.installer.worktree_test_isolation", lambda root, test_command: ("a; b", "c"))
    monkeypatch.setattr("parrot.sdd.installer.project_conventions_gaps", lambda root: ("a; b", "c"))

    for check_gap in (doctor._check_worktree_tests, doctor._check_project_conventions):
        check = check_gap(tmp_path)
        assert check.detail == "a; b"
        assert check.fix == "c"


def test_doctor_cli_pin_provenance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only actual argv/env pins allow a linked checkout check to pass."""
    main = tmp_path / "main"
    admin = main / ".git" / "worktrees" / "worktree"
    admin.mkdir(parents=True)
    (admin / "commondir").write_text("../..\n", encoding="utf-8")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {admin}\n", encoding="utf-8")
    monkeypatch.chdir(worktree)
    monkeypatch.delenv("PARROT_PROJECT", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)

    ok_check = doctor.DoctorCheck(name="isolated runtime", ok=True)
    for name in (
        "_check_uv",
        "_check_python",
        "_check_entrypoints",
        "_check_path",
        "_check_tools_wiki",
        "_check_runtime_lockstep",
    ):
        monkeypatch.setattr(doctor, name, lambda: ok_check)
    monkeypatch.setattr(doctor, "_check_host_configs", lambda root: [])
    monkeypatch.setattr(doctor, "_check_toolkits", lambda root: [])

    monkeypatch.setattr(sys, "argv", ["parrot", "self", "doctor"])
    unpinned = CliRunner().invoke(cli, ["self", "doctor"])
    assert unpinned.exit_code == 1
    assert "repo: checkout" in unpinned.output and str(main.resolve()) in unpinned.output

    monkeypatch.setattr(sys, "argv", ["parrot", "--project", str(worktree), "self", "doctor"])
    argv_pinned = CliRunner().invoke(cli, ["self", "doctor"])
    assert argv_pinned.exit_code == 0
    assert "explicitly selected linked worktree" in argv_pinned.output

    monkeypatch.setattr(sys, "argv", ["parrot", "self", "doctor"])
    for variable in ("PARROT_PROJECT", "CLAUDE_PROJECT_DIR"):
        monkeypatch.setenv(variable, str(worktree))
        env_pinned = CliRunner().invoke(cli, ["self", "doctor"])
        assert env_pinned.exit_code == 0
        assert "explicitly selected linked worktree" in env_pinned.output
        monkeypatch.delenv(variable)

    runtime_only = CliRunner().invoke(cli, ["self", "doctor", "--runtime-only"])
    assert runtime_only.exit_code == 0
    assert "repo: checkout" not in runtime_only.output


@pytest.mark.parametrize(
    "break_it, check_name, fix_fragment",
    [
        (lambda r: _git(r, "remote", "remove", "origin"), "sdd: origin remote", "git remote add origin"),
        (
            lambda r: subprocess.run(["git", "-C", str(r), "push", "-q", "origin", "--delete", "dev"], check=True),
            "sdd: base branch on origin",
            "git push -u origin dev",
        ),
        (
            lambda r: (
                _git(r, "rm", "-q", "--cached", "sdd/tasks/.id_ledger.json"),
                _git(r, "commit", "-q", "--no-verify", "-m", "untrack"),
            ),
            "sdd: id ledger tracked",
            "git add sdd/tasks/.id_ledger.json",
        ),
        (lambda r: (r / ".gitignore").write_text(""), "sdd: worktrees ignored", "parrot sdd install"),
        (
            lambda r: (r / ".gitattributes").write_text(""),
            "sdd: ledger merge=union",
            "parrot sdd install",
        ),  # rev 0.5 C23
        (
            lambda r: (r / ".git" / "hooks" / "post-merge").unlink(),
            "sdd: ledger hooks",
            "parrot sdd install",
        ),  # rev 0.5 C23
    ],
)
def test_each_missing_prerequisite_fails_its_check_with_a_fix(
    ready_repo: Path, break_it, check_name: str, fix_fragment: str
) -> None:
    """C15 'done when': a fixture repo missing each prerequisite gets the matching check failing, with its fix."""
    break_it(ready_repo)
    bad = {c.name: c for c in doctor.failed(doctor._check_sdd(ready_repo))}
    assert check_name in bad and fix_fragment in bad[check_name].fix


def test_gh_unauthenticated_fails_non_informational(ready_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_run = subprocess.run

    def run(cmd, *a, **k):
        if cmd[:3] == ["gh", "auth", "status"]:
            return subprocess.CompletedProcess(cmd, 1, "", "not logged in")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(doctor.subprocess, "run", run)
    bad = {c.name: c for c in doctor.failed(doctor._check_sdd(ready_repo))}
    assert "sdd: gh" in bad and "gh auth login" in bad["sdd: gh"].fix


def test_host_cli_missing_is_informational_only(ready_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    status = {"hosts": {"claude": {"current": [".claude/commands/sdd-start.md"]}}}
    monkeypatch.setattr(doctor, "_sdd_status", lambda root: status)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None if name == "claude" else f"/usr/bin/{name}")
    checks = doctor._check_sdd(ready_repo)
    host = [c for c in checks if c.name == "sdd: host cli claude"]
    assert host and not host[0].ok and host[0].informational
    assert host[0] not in doctor.failed(checks)


def test_sdd_modules_absent_degrade_to_informational(ready_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ImportError for parrot.sdd.config / installer / audit must yield informational checks, never raise."""
    import builtins

    real_import = builtins.__import__

    def no_sdd(name, *a, **k):
        if name.startswith("parrot.sdd"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_sdd)
    checks = doctor._check_sdd(ready_repo)
    assert not doctor.failed([c for c in checks if "config" in c.name or "files current" in c.name])


def _guard_status(**guard):
    return {"hosts": {}, "guard_hook": guard}


def test_guard_hook_unresolvable_fails_with_fix() -> None:
    check = doctor._check_guard_hook(
        _guard_status(form="baked", command="/gone/python x.py", targets=["a"], resolvable=False)
    )
    assert not check.ok and not check.informational and "parrot sdd install" in check.fix and "--portable" in check.fix


def test_guard_hook_hand_patched_is_other() -> None:
    check = doctor._check_guard_hook(
        _guard_status(form="other", command="/site-packages/x/worktree_environment.py", targets=["a"], resolvable=True)
    )
    assert not check.ok and "site-packages" in check.detail and "hand-copied" in check.fix


def test_guard_hook_absent_is_informational() -> None:
    for status in (None, {"hosts": {}}, _guard_status(form=None)):
        check = doctor._check_guard_hook(status)
        assert check.ok and check.informational
    ok = doctor._check_guard_hook(_guard_status(form="bare", command="parrot", targets=["a"], resolvable=True))
    assert ok.ok and not ok.informational and "PATH" in ok.detail


def test_scope_runtime_only_excludes_repo_host_and_component_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C14: a broken repo / host config / toolkit must NOT surface under --runtime-only."""
    repo = tmp_path / "repo"
    (repo / "sdd").mkdir(parents=True)  # no git at all → every SDD check would fail in "full"
    (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"wikitoolkit": {"command": "/nope/wikitoolkit"}}}))
    names = {c.name for c in doctor.run_doctor(repo, scope="runtime-only")}
    assert names == {"uv", "python", "runtime entry points", "PATH", "parrot_tools.wiki", "runtime lockstep"} or all(
        not n.startswith("sdd:") and "mcp" not in n.lower() and "toolkit" not in n.lower() for n in names
    )
    assert any(c.name.startswith("sdd:") for c in doctor.run_doctor(repo, scope="full"))
    assert any(c.name.startswith("sdd:") for c in doctor.run_doctor(tmp_path / "no-sdd-dir", scope="sdd"))
    assert not any(c.name.startswith("sdd:") for c in doctor.run_doctor(tmp_path / "no-sdd-dir", scope="full"))


def test_cli_flags_mutually_exclusive_and_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    result = CliRunner().invoke(cli, ["self", "doctor", "--sdd", "--runtime-only"])
    assert result.exit_code == 2 and "mutually exclusive" in result.output
    informational_fail = [doctor.DoctorCheck(name="sdd: host cli claude", ok=False, informational=True)]
    with mock.patch("parrot.self_.doctor.run_doctor", return_value=informational_fail):
        assert CliRunner().invoke(cli, ["self", "doctor"]).exit_code == 0
    real_fail = [doctor.DoctorCheck(name="sdd: gh", ok=False, fix="gh auth login")]
    with mock.patch("parrot.self_.doctor.run_doctor", return_value=real_fail):
        result = CliRunner().invoke(cli, ["self", "doctor", "--sdd"])
        assert result.exit_code == 1 and "gh auth login" in result.output


def test_hung_ls_remote_times_out_as_informational(
    ready_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`git ls-remote` that never answers must not hang the doctor: it degrades to an informational check."""
    import os
    import shutil

    real_git = shutil.which("git")
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "git").write_text(
        f'#!/bin/sh\ncase "$*" in *ls-remote*) sleep 30;; esac\nexec {real_git} "$@"\n', encoding="utf-8"
    )
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(doctor, "GIT_TIMEOUT_S", 0.5)
    import time

    started = time.monotonic()
    result = doctor._check_sdd_git(ready_repo, "dev")
    assert time.monotonic() - started < 10
    origin_check = next(c for c in result if c.name == "sdd: base branch on origin")
    assert origin_check.informational and "timed out" in origin_check.detail


@pytest.mark.parametrize("missing", [None, "python3", "jq"])
def test_sdd_tool_checks_follow_the_installed_assets(
    ready_repo: Path, monkeypatch: pytest.MonkeyPatch, missing
) -> None:
    """rev 0.8 C29: jq and python3 are checked while the installed SDD files invoke them; a missing one fails
    with its install fix (a minimal host such as the ubuntu:24.04 image has no python3)."""
    from parrot.sdd.installer import install_sdd_integration

    install_sdd_integration(ready_repo)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None if name == missing else f"/usr/bin/{name}")
    checks = {c.name: c for c in doctor._check_sdd(ready_repo)}
    assert {"sdd: jq", "sdd: python3"} <= set(checks)
    for tool in ("jq", "python3"):
        check = checks[f"sdd: {tool}"]
        assert check.ok is (tool != missing)
        assert (f"install {tool}" in check.fix) is (tool == missing)


# --- TASK-5115 (issue:dcd763dd04f9): missing / foreign targets of an installed host ---------------------------


def _assets_checks(status: dict) -> dict[str, doctor.DoctorCheck]:
    return {c.name: c for c in doctor._check_sdd_assets(Path("."), status)}


def test_missing_target_of_installed_host_fails_files_current() -> None:
    status = {
        "hosts": {
            "claude": {"current": [".claude/commands/sdd-start.md"], "missing": [".claude/commands/sdd-done.md"]},
            "codex": {"missing": [".agents/skills/sdd-start/SKILL.md"]},
        }
    }
    check = _assets_checks(status)["sdd: files current"]
    assert not check.ok and not check.informational
    assert ".claude/commands/sdd-done.md" in check.detail and "parrot sdd install" in check.fix
    assert "codex" not in check.detail  # a host with nothing on disk is not installed


def test_foreign_target_is_informational() -> None:
    status = {
        "hosts": {"claude": {"current": [".claude/commands/sdd-start.md"], "foreign": [".claude/agents/sdd-worker.md"]}}
    }
    checks = _assets_checks(status)
    assert checks["sdd: files current"].ok
    foreign = checks["sdd: foreign files"]
    assert not foreign.ok and foreign.informational and ".claude/agents/sdd-worker.md" in foreign.detail
    assert "re-run `parrot sdd install`" in foreign.fix
    assert not doctor.failed(list(checks.values()))


def test_all_missing_hosts_mean_not_installed() -> None:
    status = {
        "hosts": {
            "claude": {
                "current": [],
                "outdated": [],
                "edited": [],
                "foreign": [],
                "missing": [".claude/commands/sdd-start.md"],
            }
        }
    }
    check = _assets_checks(status)["sdd: files current"]
    assert check.ok and check.informational and check.detail == "SDD flow not installed"


def test_ledger_hooks_check_follows_core_hookspath(ready_repo: Path) -> None:
    """TASK-5116 (issue:4c5b3404e8fb): hooks in .git/hooks do not count once core.hooksPath points elsewhere."""
    _git(ready_repo, "config", "core.hooksPath", ".husky")
    bad = {c.name: c for c in doctor.failed(doctor._check_sdd(ready_repo))}
    assert "sdd: ledger hooks" in bad and ".husky" in bad["sdd: ledger hooks"].detail
    from parrot.knowledge.wiki.claude_code.installer import _install_ledger_hooks

    _install_ledger_hooks(ready_repo)
    assert "sdd: ledger hooks" not in {c.name for c in doctor.failed(doctor._check_sdd(ready_repo))}


def test_worktree_tests_check_is_informational(ready_repo: Path) -> None:
    """TASK-5118 (issue:80c5e6e510b2): a Python repo with no pytest pythonpath gets an advisory, never a failure."""
    check = {c.name: c for c in doctor._check_sdd(ready_repo)}["sdd: worktree tests isolated"]
    assert check.ok  # not a Python project
    (ready_repo / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    checks = doctor._check_sdd(ready_repo)
    check = {c.name: c for c in checks}["sdd: worktree tests isolated"]
    assert not check.ok and check.informational and "pythonpath" in check.fix
    assert check not in doctor.failed(checks)


# --- FEAT-802 TASK-5179: resolved worktree root + legacy worktrees ----------------------------------------


def _sdd_git_checks(repo: Path) -> dict[str, doctor.DoctorCheck]:
    return {c.name: c for c in doctor._check_sdd_git(repo, "dev")}


def test_doctor_legacy_worktrees_check(ready_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC6: a worktree registered under .claude/worktrees/ fails `sdd: legacy worktrees` with the recipe as fix."""
    from parrot.sdd.config import legacy_migration_recipe, legacy_worktrees

    monkeypatch.delenv("WORKTREE_BASE_PATH", raising=False)
    assert _sdd_git_checks(ready_repo)["sdd: legacy worktrees"].ok
    _git(ready_repo, "worktree", "add", "-q", "-b", "feat-1", ".claude/worktrees/feat-FEAT-1-x")
    check = _sdd_git_checks(ready_repo)["sdd: legacy worktrees"]
    assert not check.ok and not check.informational and "1 worktree(s)" in check.detail
    assert check.fix == "\n".join(legacy_migration_recipe(ready_repo, legacy_worktrees(ready_repo)))
    assert "worktree repair" in check.fix and "mv " in check.fix
    # an occupied destination cannot be migrated safely: the fix is a diagnostic, never a runnable move
    (ready_repo / ".parrot/worktrees/feat-FEAT-1-x").mkdir(parents=True)
    check = _sdd_git_checks(ready_repo)["sdd: legacy worktrees"]
    assert not check.ok and "cannot generate a safe migration recipe" in check.fix and "mv " not in check.fix


def test_doctor_custom_root_scope(ready_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC7: in-repo roots (relative/absolute) are probed repo-relatively; external roots are informational with no
    `check-ignore`; a root equal to the repository fails."""
    from parrot.sdd.installer import install_sdd_integration

    monkeypatch.delenv("WORKTREE_BASE_PATH", raising=False)
    monkeypatch.setenv("WORKTREE_BASE_PATH", "custom wt")
    check = _sdd_git_checks(ready_repo)["sdd: worktrees ignored"]
    assert not check.ok and "custom wt/ is NOT" in check.detail and "parrot sdd install" in check.fix
    install_sdd_integration(ready_repo)
    check = _sdd_git_checks(ready_repo)["sdd: worktrees ignored"]
    assert check.ok and check.detail == "custom wt/ is git-ignored"

    monkeypatch.setenv("WORKTREE_BASE_PATH", str(ready_repo / "abs-wt"))
    install_sdd_integration(ready_repo)
    check = _sdd_git_checks(ready_repo)["sdd: worktrees ignored"]
    assert check.ok and check.detail == "abs-wt/ is git-ignored"
    assert str(ready_repo) not in (ready_repo / ".gitignore").read_text()

    calls: list[tuple[str, ...]] = []
    real_git = doctor._git

    def spy(root: Path, *args: str):
        calls.append(args)
        return real_git(root, *args)

    monkeypatch.setattr(doctor, "_git", spy)
    monkeypatch.setenv("WORKTREE_BASE_PATH", "../outside")
    check = _sdd_git_checks(ready_repo)["sdd: worktrees ignored"]
    assert check.ok and check.informational
    assert check.detail == "external worktree root; outside repository tracking scope"
    assert not any(args and args[0] == "check-ignore" for args in calls)

    monkeypatch.setenv("WORKTREE_BASE_PATH", str(ready_repo))
    check = _sdd_git_checks(ready_repo)["sdd: worktrees ignored"]
    assert not check.ok and "WORKTREE_BASE_PATH" in check.fix


# --- bwrap sandbox checks (OS-level, tested with mocks) ---------------------------------------------------


def test_doctor_inside_claude_sandbox_skips_host_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the bwrap probe and failed gh auth while still checking tool availability."""
    monkeypatch.setenv("SANDBOX_RUNTIME", "1")
    monkeypatch.setattr(doctor.sys, "platform", "linux")
    executables = {"bwrap": "/usr/bin/bwrap", "gh": "/usr/bin/gh"}
    monkeypatch.setattr(doctor.shutil, "which", executables.get)
    auth_returncodes = iter((1, 0))

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert cmd == ["gh", "auth", "status"], "bwrap probes must not run inside the sandbox"
        return subprocess.CompletedProcess(cmd, next(auth_returncodes), "", "")

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)

    present, nested = doctor.check_bwrap_sandbox()
    assert present.name == "sdd: bwrap" and present.ok
    assert nested.name == "sdd: bwrap nested userns"
    assert nested.ok and nested.informational and nested.detail.startswith("skipped:")
    assert not nested.fix

    unauthenticated = doctor._check_gh()
    assert unauthenticated.name == "sdd: gh"
    assert unauthenticated.ok and unauthenticated.informational and unauthenticated.detail.startswith("skipped:")
    assert not unauthenticated.fix

    authenticated = doctor._check_gh()
    assert authenticated.ok and not authenticated.informational and authenticated.detail == "gh authenticated"

    del executables["bwrap"]
    (missing,) = doctor.check_bwrap_sandbox()
    assert missing.name == "sdd: bwrap" and not missing.ok and not missing.informational


def _proc_flag_count(argv: list[str]) -> int:
    """Number of adjacent ``--proc /proc`` pairs in a bwrap argv."""
    return sum(1 for i, arg in enumerate(argv[:-1]) if arg == "--proc" and argv[i + 1] == "/proc")


class TestBwrapSandbox:
    """Unit tests for _check_bwrap_sandbox — always mocked, never runs real bwrap."""

    def test_skipped_on_non_linux(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(doctor.sys, "platform", "darwin")
        assert doctor._check_bwrap_sandbox() == []

    def test_bwrap_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(doctor.sys, "platform", "linux")
        monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
        checks = doctor._check_bwrap_sandbox()
        assert len(checks) == 1 and not checks[0].ok and "bubblewrap" in checks[0].fix

    def test_single_bwrap_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(doctor.sys, "platform", "linux")
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/bwrap")

        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 1, "", "No permissions to create new namespace")

        monkeypatch.setattr(doctor.subprocess, "run", fake_run)
        checks = doctor._check_bwrap_sandbox()
        by_name = {c.name: c for c in checks}
        assert "sdd: bwrap userns" in by_name and not by_name["sdd: bwrap userns"].ok

    def test_nested_bwrap_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(doctor.sys, "platform", "linux")
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/bwrap")
        call_count = 0

        def fake_run(cmd, **kw):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return subprocess.CompletedProcess(cmd, 0, "ok\n", "")
            return subprocess.CompletedProcess(cmd, 1, "", "nested userns is capability-restricted")

        monkeypatch.setattr(doctor.subprocess, "run", fake_run)
        checks = doctor._check_bwrap_sandbox()
        by_name = {c.name: c for c in checks}
        assert by_name["sdd: bwrap"].ok
        nested = by_name["sdd: bwrap nested userns"]
        assert not nested.ok and "sandbox-setup.md" in nested.fix

    def test_probe_gives_each_level_a_writable_proc(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every probe level must pass ``--proc /proc``.

        With only ``--ro-bind / /`` the outer sandbox hands the inner bwrap the host
        ``/proc`` as a read-only bind; the inner bwrap then cannot write its ``uid_map``
        and the nested probe fails with "setting up uid map: Read-only file system" on a
        host that is configured correctly.  Mocked ``subprocess.run`` can never surface
        that, so the argv itself is the assertion — and it must mirror the real wrapper
        in :mod:`parrot.sdd.scripts.worktree_environment`, which passes ``--proc`` too.
        """
        monkeypatch.setattr(doctor.sys, "platform", "linux")
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/bwrap")
        seen: list[list[str]] = []

        def fake_run(cmd, **kw):
            seen.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        monkeypatch.setattr(doctor.subprocess, "run", fake_run)
        doctor._check_bwrap_sandbox()

        assert len(seen) == 2, "expected a single-level and a nested probe"
        single, nested = seen
        assert _proc_flag_count(single) == 1
        # The nested probe spawns bwrap twice; each level needs its own fresh procfs.
        assert nested.count("/usr/bin/bwrap") == 2
        assert _proc_flag_count(nested) == 2

    def test_all_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(doctor.sys, "platform", "linux")
        monkeypatch.setattr(doctor.shutil, "which", lambda name: "/usr/bin/bwrap")

        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        monkeypatch.setattr(doctor.subprocess, "run", fake_run)
        checks = doctor._check_bwrap_sandbox()
        by_name = {c.name: c for c in checks}
        assert by_name["sdd: bwrap"].ok and by_name["sdd: bwrap nested userns"].ok
