"""Tests for ``scripts.sdd.ensure_worktree`` — FEAT-552 / TASK-3154."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from parrot.flows.dev_loop.native_artifacts import NativeSyncReport
from scripts.sdd.ensure_worktree import EnsureWorktreeError, ensure, main
from scripts.sdd.sdd_meta import FlowMeta, plan_worktree

SLUG = "demo-feature"
FEATURE_ID = "FEAT-999"


def _declare_stub_group(repo: Path, artifact_rel: str) -> None:
    """Declare one simple native artifact group for an isolated CLI test repo."""
    (repo / "pyproject.toml").write_text(
        "\n".join(
            [
                "[tool.parrot.worktree]",
                "enabled = true",
                "",
                "[[tool.parrot.worktree.native_group]]",
                'name = "stub"',
                f'copy_globs = ["{artifact_rel}"]',
                "required = true",
                "autobuild = false",
                'manual_hint = "build the stub manually"',
                "",
            ]
        ),
        encoding="utf-8",
    )


@pytest.fixture
def tmp_git_repo(tmp_path: Path) -> Path:
    """A clone with an `origin` remote, a `dev` branch, and the SDD artifacts.

    Shape: `origin.git` (bare) <- `work` (the clone under test). `work` has
    sdd/specs/demo-feature.spec.md and sdd/tasks/index/demo-feature.json
    committed on `dev` and pushed, so `origin/dev` carries them.
    """
    origin_dir = tmp_path / "origin.git"
    work_dir = tmp_path / "work"

    # Init bare origin
    subprocess.run(["git", "init", "--bare", str(origin_dir)], check=True)

    # Init work clone
    subprocess.run(["git", "init", str(work_dir)], check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=work_dir, check=True)

    # Create SDD files
    spec_path = work_dir / "sdd/specs/demo-feature.spec.md"
    index_path = work_dir / "sdd/tasks/index/demo-feature.json"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.parent.mkdir(parents=True, exist_ok=True)

    spec_path.write_text("# Demo Feature Spec", encoding="utf-8")
    index_path.write_text('{"status": "pending"}', encoding="utf-8")

    # Commit and push to origin
    subprocess.run(["git", "add", "."], cwd=work_dir, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=work_dir, check=True)
    subprocess.run(["git", "branch", "-M", "dev"], cwd=work_dir, check=True)
    subprocess.run(["git", "remote", "add", "origin", str(origin_dir)], cwd=work_dir, check=True)
    subprocess.run(["git", "push", "-u", "origin", "dev"], cwd=work_dir, check=True)

    return work_dir


def _plan(branch: str = "dev"):
    return plan_worktree(FlowMeta(type="feature", base_branch=branch), slug=SLUG, feature_id=FEATURE_ID)


@pytest.fixture(autouse=True)
def _default_worktree_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep plan paths independent of a caller's worktree-root environment."""
    monkeypatch.delenv("WORKTREE_BASE_PATH", raising=False)


def test_help_explains_ignored_local_config(capsys) -> None:
    """FEAT-1076: --help says a fresh checkout does not inherit ignored local config."""
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "does not automatically inherit ignored local config" in text
    assert "do not copy credentials" in text


def test_ensure_creates_worktree_when_absent(tmp_git_repo: Path) -> None:
    """First call creates the branch and the directory and reports created=True."""
    path, created = ensure(_plan(), repo_root=tmp_git_repo)
    assert created is True
    assert path.is_dir()
    assert path.name == f"feat-{FEATURE_ID}-{SLUG}"


def test_ensure_is_idempotent(tmp_git_repo: Path) -> None:
    """Second call reuses: same path, created=False, still exactly one branch."""
    first, _ = ensure(_plan(), repo_root=tmp_git_repo)
    second, created = ensure(_plan(), repo_root=tmp_git_repo)
    assert second == first and created is False

    # Assert `git branch --list feat-FEAT-999-demo-feature` yields one line
    res = subprocess.run(
        ["git", "branch", "--list", f"feat-{FEATURE_ID}-{SLUG}"],
        cwd=tmp_git_repo,
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    assert len(lines) == 1


def test_ensure_reuse_exact_target_only(tmp_git_repo: Path) -> None:
    """Only the configured target is reusable; legacy worktrees are unrelated."""
    plan = _plan()
    legacy_path = tmp_git_repo / ".claude" / "worktrees" / "unrelated"
    subprocess.run(
        ["git", "worktree", "add", "-q", "-b", "unrelated-branch", str(legacy_path), "origin/dev"],
        cwd=tmp_git_repo,
        check=True,
    )

    created_path, created = ensure(plan, repo_root=tmp_git_repo)
    assert created is True
    assert created_path == (tmp_git_repo / ".parrot" / "worktrees" / plan.name).resolve()

    reused_path, reused = ensure(plan, repo_root=tmp_git_repo)
    assert reused is False
    assert reused_path == created_path


def test_ensure_rejects_legacy_registration(tmp_git_repo: Path) -> None:
    """The planned branch registered at the legacy path fails before any write."""
    plan = _plan()
    legacy_path = tmp_git_repo / ".claude" / "worktrees" / plan.name
    target_path = (tmp_git_repo / plan.path).resolve()
    subprocess.run(
        ["git", "worktree", "add", "-q", "-b", plan.name, str(legacy_path), "origin/dev"],
        cwd=tmp_git_repo,
        check=True,
    )

    for dry_run in (True, False):
        with pytest.raises(EnsureWorktreeError) as exc_info:
            ensure(plan, repo_root=tmp_git_repo, dry_run=dry_run)
        message = str(exc_info.value)
        assert str(legacy_path.resolve()) in message
        assert str(target_path) in message
        assert "parrot self doctor" in message
    assert not target_path.exists()


def test_ensure_worktree_creates_under_parrot(tmp_git_repo: Path) -> None:
    """The default resolver creates feature worktrees below ``.parrot``."""
    plan = _plan()
    path, created = ensure(plan, repo_root=tmp_git_repo)
    assert created is True
    assert path == (tmp_git_repo / ".parrot" / "worktrees" / plan.name).resolve()


def test_ensure_rejects_path_with_foreign_branch(tmp_git_repo: Path) -> None:
    """A worktree at the target path on another branch is an error, not a reuse."""
    # Create the worktree first
    plan = _plan()
    path, created = ensure(plan, repo_root=tmp_git_repo)
    assert created is True

    # Force its branch elsewhere or create a different branch and check it out there.
    # Let's create a new branch 'other-branch' and check it out in that worktree.
    subprocess.run(["git", "checkout", "-b", "other-branch"], cwd=path, check=True)

    with pytest.raises(EnsureWorktreeError) as exc_info:
        ensure(plan, repo_root=tmp_git_repo)
    assert "expected branch" in str(exc_info.value)


def test_ensure_rejects_unchecked_branch_with_own_commits(tmp_git_repo: Path) -> None:
    """A checked-out-nowhere branch holding work is refused, with the way out, and kept."""
    plan = _plan()
    subprocess.run(["git", "checkout", "-q", "-b", plan.name, "origin/dev"], cwd=tmp_git_repo, check=True)
    _commit_file(tmp_git_repo, "work.txt", "real work", "own commit")
    own_sha = _git_out(tmp_git_repo, "rev-parse", "HEAD")
    subprocess.run(["git", "checkout", "-q", "dev"], cwd=tmp_git_repo, check=True)

    with pytest.raises(EnsureWorktreeError) as exc_info:
        ensure(plan, repo_root=tmp_git_repo)
    message = str(exc_info.value)
    assert "already exists but is not checked out" in message
    assert "1 commit(s) not on origin/dev" in message
    assert f"git worktree add {(tmp_git_repo / plan.path).resolve()} {plan.name}" in message
    assert f"git branch -D {plan.name}" in message
    assert _git_out(tmp_git_repo, "rev-parse", f"refs/heads/{plan.name}") == own_sha


def test_ensure_recreates_empty_leftover_branch(tmp_git_repo: Path) -> None:
    """issue:253bdf0b3c45 — a leftover branch with no commits of its own no longer blocks every retry.

    The leftover sits on an older base commit (origin/dev moved on since), as an
    interrupted launch leaves it; the new worktree starts from the current base.
    """
    plan = _plan()
    subprocess.run(["git", "branch", plan.name, "origin/dev"], cwd=tmp_git_repo, check=True)
    _commit_file(tmp_git_repo, "sdd/tasks/index/newer.json", "{}", "newer base commit")
    subprocess.run(["git", "push", "-q", "origin", "dev"], cwd=tmp_git_repo, check=True)

    path, created = ensure(plan, repo_root=tmp_git_repo)

    assert created is True
    assert _git_out(path, "rev-parse", "--abbrev-ref", "HEAD") == plan.name
    assert _git_out(path, "rev-parse", "HEAD") == _git_out(tmp_git_repo, "rev-parse", "origin/dev")


def test_failed_add_into_occupied_path_leaves_no_branch(tmp_git_repo: Path) -> None:
    """git creates the ``-b`` branch before refusing an occupied path; ensure deletes it again."""
    plan = _plan()
    target = (tmp_git_repo / plan.path).resolve()
    target.mkdir(parents=True)
    (target / "keep.txt").write_text("not ours", encoding="utf-8")

    with pytest.raises(EnsureWorktreeError):
        ensure(plan, repo_root=tmp_git_repo)

    assert _git_out(tmp_git_repo, "branch", "--list", plan.name) == ""
    assert (target / "keep.txt").read_text(encoding="utf-8") == "not ours"


def test_interrupted_add_leaves_no_branch(tmp_git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Ctrl-C during ``git worktree add -b`` re-raises and leaves no branch behind, so a retry works."""
    import scripts.sdd.ensure_worktree as ew

    plan = _plan()
    real_git = ew._git

    def interrupted_git(*args: str, cwd: Path) -> str:
        if args[:2] == ("worktree", "add"):
            real_git("branch", plan.name, plan.base_ref, cwd=cwd)  # git creates the branch first
            raise KeyboardInterrupt
        return real_git(*args, cwd=cwd)

    monkeypatch.setattr(ew, "_git", interrupted_git)
    with pytest.raises(KeyboardInterrupt):
        ensure(plan, repo_root=tmp_git_repo)
    assert _git_out(tmp_git_repo, "branch", "--list", plan.name) == ""

    monkeypatch.setattr(ew, "_git", real_git)
    path, created = ensure(plan, repo_root=tmp_git_repo)
    assert created is True and path.is_dir()


def test_ensure_requires_paths_visible(tmp_git_repo: Path) -> None:
    """Branching from a base that lacks the task artifacts must fail loudly."""
    plan = _plan()
    with pytest.raises(EnsureWorktreeError) as exc_info:
        ensure(plan, repo_root=tmp_git_repo, require_paths=["sdd/tasks/index/absent.json"])
    assert "Verification failed" in str(exc_info.value)

    # Assert that the half-created worktree is not left behind
    target_path = (tmp_git_repo / plan.path).resolve()
    assert not target_path.exists()


def _git_out(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _commit_file(repo: Path, rel: str, text: str, message: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", rel], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=repo, check=True)


def _diverge_local_dev(work: Path, tmp_path: Path) -> None:
    """Push a commit to origin/dev from another clone and add a local-only one on dev.

    Local ``dev`` then no longer contains ``origin/dev``, which is the state an
    unpushed ``/sdd-task`` commit next to a pushed ID reservation leaves behind.
    """
    origin = _git_out(work, "remote", "get-url", "origin")
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", "dev", origin, str(other)], check=True)
    subprocess.run(["git", "config", "user.email", "o@example.com"], cwd=other, check=True)
    subprocess.run(["git", "config", "user.name", "Other"], cwd=other, check=True)
    _commit_file(other, "sdd/tasks/.id_ledger.json", "{}", "sdd: reserve ids")
    subprocess.run(["git", "push", "-q", "origin", "dev"], cwd=other, check=True)
    _commit_file(work, "sdd/tasks/index/local-only.json", "{}", "sdd: add tasks (unpushed)")


def test_failed_verification_with_diverged_base_is_retryable(tmp_git_repo: Path, tmp_path: Path) -> None:
    """issue:e493230f1b6a — the discarded branch must not survive and block every retry.

    ``git branch -d`` refused it ("not fully merged") because local ``dev`` had
    diverged from ``origin/dev``, so Step 3 rejected each later attempt.
    """
    _diverge_local_dev(tmp_git_repo, tmp_path)
    plan = _plan()

    for _attempt in range(2):
        with pytest.raises(EnsureWorktreeError) as exc_info:
            ensure(plan, repo_root=tmp_git_repo, require_paths=["sdd/tasks/index/absent.json"])
        assert "Verification failed" in str(exc_info.value)
        assert "already exists" not in str(exc_info.value)
        assert _git_out(tmp_git_repo, "branch", "--list", plan.name) == ""


def test_discard_keeps_branch_that_gained_commits(tmp_git_repo: Path) -> None:
    """The cleanup is a compare-and-swap: a branch with work of its own is kept."""
    from scripts.sdd.ensure_worktree import _discard_new_worktree

    plan = _plan()
    target = (tmp_git_repo / plan.path).resolve()
    start_sha = _git_out(tmp_git_repo, "rev-parse", "origin/dev")
    subprocess.run(
        ["git", "worktree", "add", "-q", "-b", plan.name, str(target), "origin/dev"], cwd=tmp_git_repo, check=True
    )
    _commit_file(target, "work.txt", "real work", "own commit")
    own_sha = _git_out(target, "rev-parse", "HEAD")

    _discard_new_worktree(plan, target, start_sha, repo_root=tmp_git_repo)

    assert not target.exists()
    assert _git_out(tmp_git_repo, "rev-parse", f"refs/heads/{plan.name}") == own_sha


def test_verification_error_names_unpushed_base(tmp_git_repo: Path) -> None:
    """issue:c34721a5b110 — a path committed only on local dev gets a push hint."""
    _commit_file(tmp_git_repo, "sdd/tasks/index/new-feature.json", "{}", "sdd: add tasks (unpushed)")
    with pytest.raises(EnsureWorktreeError) as exc_info:
        ensure(_plan(), repo_root=tmp_git_repo, require_paths=["sdd/tasks/index/new-feature.json"])
    message = str(exc_info.value)
    assert "Verification failed" in message
    assert "1 commit ahead of origin/dev" in message
    assert "git push origin dev" in message


def test_verification_error_has_no_hint_when_local_base_lacks_path(tmp_git_repo: Path) -> None:
    """No push hint when local dev is ahead but does not carry the missing path."""
    _commit_file(tmp_git_repo, "unrelated.txt", "x", "unrelated local commit")
    with pytest.raises(EnsureWorktreeError) as exc_info:
        ensure(_plan(), repo_root=tmp_git_repo, require_paths=["sdd/tasks/index/absent.json"])
    assert "git push" not in str(exc_info.value)


def test_ensure_dry_run_mutates_nothing(tmp_git_repo: Path) -> None:
    """--dry-run resolves and reports; `git worktree list` is unchanged."""
    res_before = subprocess.run(
        ["git", "worktree", "list"], cwd=tmp_git_repo, capture_output=True, text=True, check=True
    )
    before_list = res_before.stdout

    path, created = ensure(_plan(), repo_root=tmp_git_repo, dry_run=True)
    assert created is True

    res_after = subprocess.run(
        ["git", "worktree", "list"], cwd=tmp_git_repo, capture_output=True, text=True, check=True
    )
    after_list = res_after.stdout

    assert before_list == after_list


def test_ensure_json_output_shape(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """--json emits one object with name/path/base_ref/created."""
    monkeypatch.chdir(tmp_git_repo)

    # First run (creates)
    ret = main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--json"])
    assert ret == 0
    out, err = capsys.readouterr()
    data = json.loads(out.strip())
    assert data["name"] == f"feat-{FEATURE_ID}-{SLUG}"
    assert data["created"] is True
    assert "base_ref" in data
    assert "path" in data

    # Second run (reuses)
    ret = main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--json"])
    assert ret == 0
    out, err = capsys.readouterr()
    data = json.loads(out.strip())
    assert data["created"] is False


def test_json_output_includes_worktree_path_alias(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """sdd-planner/sdd-research read ``worktree_path`` from the JSON object
    for their PlannerOutput/ResearchOutput contracts (spec §8) — the CLI
    must actually emit that key, not just ``path`` (code review fixup)."""
    monkeypatch.chdir(tmp_git_repo)

    ret = main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--json"])
    assert ret == 0
    out, _err = capsys.readouterr()
    data = json.loads(out.strip())
    assert "worktree_path" in data
    assert data["worktree_path"] == data["path"]


def test_main_syncs_on_create_and_reuse(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """The artifact lands in the new worktree, and reuse re-syncs a changed one."""
    artifact_rel = "native/stub.bin"
    source = tmp_git_repo / artifact_rel
    source.parent.mkdir(parents=True)
    source.write_text("first", encoding="utf-8")
    _declare_stub_group(tmp_git_repo, artifact_rel)
    monkeypatch.chdir(tmp_git_repo)

    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID]) == 0
    created_path = Path(capsys.readouterr().out.strip())
    copied = created_path / artifact_rel
    assert copied.read_text(encoding="utf-8") == "first"

    source.write_text("second", encoding="utf-8")
    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID]) == 0
    reused_path = Path(capsys.readouterr().out.strip())
    assert reused_path == created_path
    assert copied.read_text(encoding="utf-8") == "second"


def test_main_stdout_is_only_the_path(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """Warnings go to stderr while stdout contains exactly the worktree path."""
    _declare_stub_group(tmp_git_repo, "native/missing.bin")
    monkeypatch.chdir(tmp_git_repo)

    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID]) == 0
    out, err = capsys.readouterr()
    assert out.count("\n") == 1
    assert Path(out.strip()).is_dir()
    assert err.startswith("warning: stub:")


def test_main_json_carries_native_report(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """--json exposes every documented native report field."""
    artifact_rel = "native/stub.bin"
    source = tmp_git_repo / artifact_rel
    source.parent.mkdir(parents=True)
    source.write_text("artifact", encoding="utf-8")
    _declare_stub_group(tmp_git_repo, artifact_rel)
    monkeypatch.chdir(tmp_git_repo)

    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data["native"]) == {"enabled", "copied", "skipped", "built", "missing", "warnings"}
    assert data["native"]["enabled"] is True
    assert data["native"]["copied"] == [artifact_rel]


def test_main_no_native_sync_flag(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """--no-native-sync returns a worktree without copying declared artifacts."""
    artifact_rel = "native/stub.bin"
    source = tmp_git_repo / artifact_rel
    source.parent.mkdir(parents=True)
    source.write_text("artifact", encoding="utf-8")
    _declare_stub_group(tmp_git_repo, artifact_rel)
    monkeypatch.chdir(tmp_git_repo)

    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--no-native-sync"]) == 0
    path = Path(capsys.readouterr().out.strip())
    assert not (path / artifact_rel).exists()


def test_main_no_autobuild_flag_is_forwarded(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """--no-autobuild keeps sync enabled while forwarding autobuild=False."""
    seen: dict[str, bool] = {}

    def fake_sync(*, main_root: Path, target: Path, autobuild: bool) -> NativeSyncReport:
        seen["autobuild"] = autobuild
        return NativeSyncReport(enabled=True)

    monkeypatch.setattr("scripts.sdd.ensure_worktree.sync_native_artifacts", fake_sync)
    monkeypatch.chdir(tmp_git_repo)

    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--no-autobuild"]) == 0
    capsys.readouterr()
    assert seen == {"autobuild": False}


def test_main_dry_run_skips_sync(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """--dry-run performs neither native copy nor build."""
    artifact_rel = "native/stub.bin"
    source = tmp_git_repo / artifact_rel
    source.parent.mkdir(parents=True)
    source.write_text("artifact", encoding="utf-8")
    _declare_stub_group(tmp_git_repo, artifact_rel)
    monkeypatch.chdir(tmp_git_repo)

    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--dry-run"]) == 0
    path = Path(capsys.readouterr().out.strip())
    assert not path.exists()


def test_main_from_inside_worktree_returns_same_path(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """Run from inside the worktree it names, the command reuses it instead of planning a nested one."""
    monkeypatch.chdir(tmp_git_repo)
    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--no-native-sync"]) == 0
    created = Path(capsys.readouterr().out.strip())

    monkeypatch.chdir(created)
    args = ["--slug", SLUG, "--feature-id", FEATURE_ID, "--no-native-sync", "--json"]
    spec_args = ["--spec", "sdd/specs/demo-feature.spec.md", "--index", "sdd/tasks/index/demo-feature.json"]
    assert main([*args, *spec_args]) == 0
    payload = json.loads(capsys.readouterr().out.strip())

    assert Path(payload["path"]) == created
    assert payload["created"] is False
    assert not (created / ".parrot").exists()


def test_main_from_subdirectory_plans_under_primary_checkout(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """A subdirectory of the primary checkout resolves the same target as its top level."""
    monkeypatch.chdir(tmp_git_repo / "sdd" / "specs")
    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID, "--dry-run", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out.strip())

    assert Path(payload["path"]) == (tmp_git_repo / _plan().path).resolve()


def test_main_native_sync_copies_from_primary_checkout(tmp_git_repo: Path, monkeypatch, capsys) -> None:
    """From inside a worktree the native artifacts still come from the primary checkout."""
    seen: list[Path] = []

    def _fake_sync(*, main_root: Path, target: Path, autobuild: bool) -> NativeSyncReport:
        seen.append(main_root)
        return NativeSyncReport(enabled=False)

    monkeypatch.setattr("scripts.sdd.ensure_worktree.sync_native_artifacts", _fake_sync)
    monkeypatch.chdir(tmp_git_repo)
    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID]) == 0
    created = Path(capsys.readouterr().out.strip())

    monkeypatch.chdir(created)
    assert main(["--slug", SLUG, "--feature-id", FEATURE_ID]) == 0

    assert [path.resolve() for path in seen] == [tmp_git_repo.resolve()] * 2


def test_ensure_signature_unchanged(tmp_git_repo: Path) -> None:
    """ensure() still returns the two-item tuple expected by existing callers."""
    result = ensure(_plan(), repo_root=tmp_git_repo, dry_run=True)
    assert isinstance(result, tuple)
    assert len(result) == 2


def test_main_infers_hotfix_from_jira_key_alone(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """The documented invocation ``--slug <slug> --jira-key <KEY>`` (CLAUDE.md,
    sdd-research.md) must work without also requiring ``--type``/
    ``--base-branch`` — ``resolve_flow()`` has no other signal here that this
    is a hotfix run, so ``main()`` must infer it (code review fixup)."""
    # Hotfix worktrees branch from origin/main; give the fixture's origin a
    # main branch mirroring dev so the fetch/worktree-add in ensure() succeeds.
    subprocess.run(["git", "push", "origin", "dev:main"], cwd=tmp_git_repo, check=True)
    monkeypatch.chdir(tmp_git_repo)

    ret = main(["--slug", SLUG, "--jira-key", "NAV-8036", "--json"])
    assert ret == 0
    out, _err = capsys.readouterr()
    data = json.loads(out.strip())
    assert data["name"] == f"hotfix-NAV-8036-{SLUG}"
    assert data["base_ref"] == "origin/main"


def test_ensure_rejects_absolute_require_paths(tmp_git_repo: Path) -> None:
    """An absolute ``require_paths`` entry must be rejected outright, not
    silently pass verification — ``Path(x) / <absolute>`` discards ``x``,
    which would make Step 5 check a path outside the worktree entirely and
    report success regardless (code review fixup)."""
    plan = _plan()
    with pytest.raises(EnsureWorktreeError) as exc_info:
        ensure(plan, repo_root=tmp_git_repo, require_paths=["/etc/hostname"])
    assert "repo-relative" in str(exc_info.value)


def _upstream(worktree: Path) -> subprocess.CompletedProcess[str]:
    """Return the branch-upstream probe result for ``worktree``."""
    return subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
        cwd=worktree,
        capture_output=True,
        text=True,
        check=False,
    )


def test_created_worktree_has_no_upstream(tmp_git_repo: Path) -> None:
    """A fresh worktree from origin/<base> must not track it (FEAT-698 S6)."""
    path, created = ensure(_plan(), repo_root=tmp_git_repo)
    assert created is True
    assert _upstream(path).returncode != 0


def test_reused_worktree_upstream_untouched(tmp_git_repo: Path) -> None:
    """Reuse must preserve an upstream an operator configured deliberately."""
    path, _ = ensure(_plan(), repo_root=tmp_git_repo)
    subprocess.run(["git", "branch", "--set-upstream-to=origin/dev"], cwd=path, check=True)
    before = _upstream(path)

    reused_path, created = ensure(_plan(), repo_root=tmp_git_repo)

    after = _upstream(reused_path)
    assert created is False
    assert before.returncode == 0
    assert after.returncode == 0
    assert after.stdout == before.stdout


def test_clear_upstream_failure_discards_worktree(tmp_git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed upstream clear must discard both the worktree and branch."""
    plan = _plan()
    target_path = (tmp_git_repo / plan.path).resolve()

    def fail_clear_upstream(_plan_arg: object, _target_path: Path) -> None:
        raise EnsureWorktreeError("injected upstream failure")

    monkeypatch.setattr("scripts.sdd.ensure_worktree._clear_upstream", fail_clear_upstream)

    with pytest.raises(EnsureWorktreeError, match="injected upstream failure"):
        ensure(plan, repo_root=tmp_git_repo)

    assert not target_path.exists()
    branches = subprocess.run(
        ["git", "branch", "--list", plan.name],
        cwd=tmp_git_repo,
        capture_output=True,
        text=True,
        check=True,
    )
    assert branches.stdout.strip() == ""


def test_main_brief_key_dev_plans_fix_worktree(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """--brief-key with --base-branch dev plans a no-upstream fix worktree."""
    monkeypatch.chdir(tmp_git_repo)

    rc = main(["--slug", "fix-x", "--brief-key", "abc123", "--base-branch", "dev", "--json"])

    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["name"] == "fix-abc123-fix-x"
    assert out["base_ref"] == "origin/dev"
    assert _upstream(Path(out["path"])).returncode != 0


def test_main_brief_key_defaults_to_main_hotfix_name(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """--brief-key defaults to a hotfix worktree planned from origin/main."""
    monkeypatch.chdir(tmp_git_repo)

    rc = main(["--slug", "fix-x", "--brief-key", "abc123", "--dry-run", "--json"])

    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["name"] == "hotfix-abc123-fix-x"
    assert out["base_ref"] == "origin/main"


@pytest.mark.parametrize(
    "conflicting_args",
    [
        ["--feature-id", "FEAT-999"],
        ["--jira-key", "NAV-8036"],
        ["--type", "hotfix"],
    ],
)
def test_main_brief_key_rejects_feature_id_jira_and_type(
    tmp_git_repo: Path, capsys, monkeypatch, conflicting_args: list[str]
) -> None:
    """--brief-key rejects every legacy flow identity selector without mutating git."""
    monkeypatch.chdir(tmp_git_repo)
    before = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=tmp_git_repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    rc = main(["--slug", "fix-x", "--brief-key", "abc123", *conflicting_args])

    after = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=tmp_git_repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert rc == 1
    assert "Error:" in capsys.readouterr().err
    assert after == before


def test_native_sync_failure_does_not_fail_worktree_creation(monkeypatch, capsys):
    """FEAT-722 review: a raising sync degrades to a stderr warning, exit 0."""
    from scripts.sdd import ensure_worktree as ew

    def boom(**_kwargs):
        raise ValueError("malformed manifest")

    monkeypatch.setattr(ew, "sync_native_artifacts", boom)
    monkeypatch.setattr(ew, "ensure", lambda *a, **k: (Path("/tmp/x-wt"), False))
    code = ew.main(["--slug", "s", "--feature-id", "FEAT-1"])
    out = capsys.readouterr()
    assert code == 0
    assert out.out.strip() == "/tmp/x-wt"
    assert "native artifact sync failed" in out.err


def test_ensure_worktree_import_keeps_cwd_and_skips_parrot_utils():
    """FEAT-722 review: importing the CLI must not chdir or load parrot.utils (Cython)."""
    import subprocess
    import sys

    code = (
        "import os, sys; c = os.getcwd(); import scripts.sdd.ensure_worktree; "
        "print(os.getcwd() == c, 'parrot.utils' in sys.modules, 'parrot.flows.dev_loop' in sys.modules)"
    )
    res = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).resolve().parents[2]
    )
    assert res.stdout.strip().splitlines()[-1] == "True False False", res.stderr
