"""Hermetic git-repo tests for the baseline-aware verdict (FEAT-699, TASK-4448)."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.flows.dev_loop.test_scope import baseline
from parrot.flows.dev_loop.test_scope.baseline import classify_failures, gate_failed, summarize

PASS = "def test_x():\n    assert True\n"
FAIL = "def test_x():\n    assert False\n"


def _patch_native_artifacts(monkeypatch, fake_sync, *, main_root=Path("/main")):
    """Replace the native-artifact module `prepare_baseline_checkout` actually resolves.

    There is no `baseline.sync_native_artifacts` to patch: FEAT-563 made the kernel
    importable both as `parrot.flows.dev_loop.test_scope` and as a top-level
    `test_scope`, so `baseline` resolves its sibling lazily through
    `_native_artifacts()` and calls `main_checkout_root` / `sync_native_artifacts`
    on the returned module. Patching `_native_artifacts` (a real attribute, so a
    rename fails this helper loudly) is the only seam that covers both layouts.

    `main_checkout_root` must be stubbed too: it returns None for a hermetic tmp
    repo, which would skip the whole native block and make these tests vacuous.
    """
    module = SimpleNamespace(
        main_checkout_root=lambda worktree: main_root,
        sync_native_artifacts=fake_sync,
    )
    monkeypatch.setattr(baseline, "_native_artifacts", lambda: module)
    return module


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


@pytest.fixture
def hermetic_repo(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "tests" / "test_a.py").write_text(PASS)
    (repo / "tests" / "test_b.py").write_text(FAIL)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "branch")
    (repo / "tests" / "test_a.py").write_text(FAIL)
    (repo / "tests" / "test_c.py").write_text(FAIL)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "branch")
    return repo, base


def _worktrees(repo: Path) -> list[str]:
    return [ln for ln in _git(repo, "worktree", "list").splitlines() if "baseline-" in ln]


def test_new_red_vs_baseline_red(hermetic_repo, tmp_path):
    repo, base = hermetic_repo
    ids = ["tests/test_a.py::test_x", "tests/test_b.py::test_x"]
    verdicts = classify_failures(
        worktree=repo, base_ref=base, failed_nodeids=ids, timeout_s=120, scratch=tmp_path / "s"
    )
    assert [v.status for v in verdicts] == ["new_red", "baseline_red"]
    assert gate_failed(verdicts)
    assert summarize(verdicts) == {"new_red": 1, "baseline_red": 1}


def test_branch_only_file_is_new_red(hermetic_repo, tmp_path):
    repo, base = hermetic_repo
    (tmp_path / "s").mkdir()
    verdicts = classify_failures(
        worktree=repo, base_ref=base, failed_nodeids=["tests/test_c.py::test_x"], timeout_s=120, scratch=tmp_path / "s"
    )
    assert verdicts[0].status == "new_red"
    assert verdicts[0].detail == "test only on branch"


def test_unbuildable_base_is_unknown(hermetic_repo, tmp_path):
    repo, _ = hermetic_repo
    verdicts = classify_failures(
        worktree=repo, base_ref="no-such-ref", failed_nodeids=["tests/test_a.py::test_x"], timeout_s=60
    )
    assert [v.status for v in verdicts] == ["unknown"]
    assert gate_failed(verdicts)


def test_empty_input(hermetic_repo):
    repo, base = hermetic_repo
    assert classify_failures(worktree=repo, base_ref=base, failed_nodeids=[], timeout_s=1) == ()
    assert not gate_failed(())


def test_non_pytest_failure_is_unknown_without_checkout(hermetic_repo, monkeypatch):
    repo, base = hermetic_repo

    def fail_if_called(**kwargs):
        raise AssertionError("baseline checkout must not be created")

    monkeypatch.setattr(baseline, "prepare_baseline_checkout", fail_if_called)
    verdicts = classify_failures(
        worktree=repo,
        base_ref=base,
        failed_nodeids=["src/example.test.ts::runs"],
        timeout_s=60,
        runner_of={"src/example.test.ts::runs": "vitest"},
    )
    assert [(verdict.status, verdict.detail) for verdict in verdicts] == [("unknown", "baseline only supports pytest")]


def test_checkout_always_removed(hermetic_repo, tmp_path):
    repo, base = hermetic_repo
    classify_failures(
        worktree=repo, base_ref=base, failed_nodeids=["tests/test_b.py::test_x"], timeout_s=120, scratch=tmp_path / "s"
    )
    assert _worktrees(repo) == []
    classify_failures(worktree=repo, base_ref="bad", failed_nodeids=["tests/test_b.py::test_x"], timeout_s=5)
    assert _worktrees(repo) == []


def test_baseline_checkout_still_refuses_unbuilt_extension(hermetic_repo, tmp_path, monkeypatch):
    """An unpaired source in the main checkout is still fatal and the checkout is removed."""
    from parrot.flows.dev_loop.native_artifacts import MissingArtifact, NativeSyncReport

    repo, base = hermetic_repo
    seen = {}

    def fake_sync(*, main_root, target, autobuild=True, **kwargs):
        seen["autobuild"] = autobuild
        return NativeSyncReport(
            enabled=True,
            missing=[MissingArtifact(group="core", reason="unpaired_source", detail="pkg/ext.pyx")],
        )

    _patch_native_artifacts(monkeypatch, fake_sync)
    scratch = tmp_path / "s"
    scratch.mkdir()
    with pytest.raises(baseline.BaselineUnavailable, match="no compiled extension for pkg/ext.pyx"):
        baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    assert seen["autobuild"] is False
    assert _worktrees(repo) == []
    assert not any(scratch.iterdir())


def test_baseline_checkout_tolerates_non_source_missing_artifacts(hermetic_repo, tmp_path, monkeypatch):
    """`no_match` / `abi_mismatch` were invisible to the pre-FEAT-722 check and stay non-fatal.

    A main checkout that never built navrules, or one whose `.so` files target another
    interpreter, must still produce a usable baseline checkout — otherwise every
    baseline-classified failure silently becomes `unknown`.
    """
    from parrot.flows.dev_loop.native_artifacts import MissingArtifact, NativeSyncReport

    repo, base = hermetic_repo
    seen = {}

    def fake_sync(*, main_root, target, autobuild=True, **kwargs):
        seen["called"] = True
        return NativeSyncReport(
            enabled=True,
            missing=[
                MissingArtifact(group="navrules-pyo3", reason="no_match", detail="packages/navrules/**/*.so"),
                MissingArtifact(group="cython-core", reason="abi_mismatch", detail="pkg/ext.cpython-399.so"),
            ],
        )

    _patch_native_artifacts(monkeypatch, fake_sync)
    scratch = tmp_path / "s"
    scratch.mkdir()
    target = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    assert seen.get("called") is True, "the patched native sync never ran -- the test would pass vacuously"
    assert target.is_dir()
    baseline.remove_baseline_checkout(repo, target)


def test_baseline_resolves_native_artifacts_lazily(monkeypatch, hermetic_repo, tmp_path):
    """issue:49f17da18522 — the patchable seam is `_native_artifacts()`, not a module attribute.

    These tests used to `monkeypatch.setattr(baseline, "sync_native_artifacts", ...)`, which
    raised AttributeError because `baseline` never had that name; both native-artifact
    branches went unexercised. Pin the real contract so a future refactor that reintroduces a
    module-level import has to update the helper deliberately.
    """
    assert not hasattr(baseline, "sync_native_artifacts")
    assert callable(baseline._native_artifacts)

    # The module `_native_artifacts()` returns is the one that gets called.
    repo, base = hermetic_repo
    calls = []

    def fake_sync(*, main_root, target, autobuild=True, **kwargs):
        from parrot.flows.dev_loop.native_artifacts import NativeSyncReport

        calls.append((main_root, autobuild))
        return NativeSyncReport(enabled=True)

    _patch_native_artifacts(monkeypatch, fake_sync, main_root=Path("/sentinel-main"))
    scratch = tmp_path / "s"
    scratch.mkdir()
    target = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    assert calls == [(Path("/sentinel-main"), False)], "baseline must pass the resolved main root and autobuild=False"
    baseline.remove_baseline_checkout(repo, target)


def test_baseline_pythonpath_lists_every_checkout_src(tmp_path):
    """The baseline imports every distribution from its own checkout, target dist first (FEAT-830)."""
    import os

    for dist in ("ai-parrot", "ai-parrot-tools", "ai-parrot-server"):
        (tmp_path / "packages" / dist / "src").mkdir(parents=True)
    parts = baseline._baseline_pythonpath(tmp_path, "ai-parrot-tools").split(os.pathsep)
    assert parts == [
        str(tmp_path / "packages/ai-parrot-tools/src"),
        str(tmp_path / "packages/ai-parrot/src"),
        str(tmp_path / "packages/ai-parrot-server/src"),
    ]


def test_remove_legacy_registered_checkout_never_prunes(monkeypatch, tmp_path):
    """A legacy registered checkout is removed alone; no repository-global prune is ever run (FEAT-830)."""
    calls = []

    def fake_git(cwd, *args):
        calls.append(args)
        return subprocess.CompletedProcess(args, 1, "", "boom")

    legacy = tmp_path / "baseline-x"
    legacy.mkdir()
    (legacy / ".git").write_text("gitdir: /elsewhere\n")
    monkeypatch.setattr(baseline, "_git", fake_git)
    baseline.remove_baseline_checkout(tmp_path, legacy)
    assert calls == [("worktree", "remove", "--force", str(legacy))]


def test_baseline_pythonpath_flat_and_src_layouts(tmp_path):
    """FEAT-916: a flat checkout imports from its root, a src checkout from ``src``; no missing packages/ entry."""
    import os

    flat = tmp_path / "flat"
    (flat / "flat_pkg").mkdir(parents=True)
    (flat / "flat_pkg" / "__init__.py").touch()
    (flat / "pyproject.toml").write_text('[project]\nname = "flat-pkg"\n')
    assert baseline._baseline_pythonpath(flat, "ai-parrot").split(os.pathsep) == [str(flat)]

    src = tmp_path / "srclayout"
    (src / "src" / "spkg").mkdir(parents=True)
    (src / "src" / "spkg" / "__init__.py").touch()
    assert baseline._baseline_pythonpath(src, "ai-parrot").split(os.pathsep) == [str(src / "src")]


# --- BRIEF-sdd-sandbox-baseline: baseline must not write Git administration data -------------------


def _no_native(monkeypatch):
    _patch_native_artifacts(monkeypatch, lambda **kw: SimpleNamespace(missing=()), main_root=Path("/main"))


def _tree_fingerprint(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_checkout_is_exact_commit_without_git_admin_writes(hermetic_repo, tmp_path, monkeypatch):
    """The checkout holds the resolved commit and registers nothing under ``.git``."""
    _no_native(monkeypatch)
    repo, base = hermetic_repo
    git_dir = repo / ".git"
    before = _tree_fingerprint(git_dir)
    target = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=tmp_path / "sc ratch")
    try:
        assert (target / baseline.BASELINE_MARKER).read_text().strip() == base
        assert (target / "tests" / "test_a.py").read_text() == PASS  # base content, not the branch's
        assert not (target / "tests" / "test_c.py").exists()
        assert " " not in target.name and "sc ratch" in str(target)  # path with spaces handled
        assert not (git_dir / "worktrees").exists()
        assert _worktrees(repo) == []
        assert _tree_fingerprint(git_dir) == before
    finally:
        baseline.remove_baseline_checkout(repo, target)
    assert not target.exists()


def test_checkout_works_when_git_worktrees_dir_is_read_only(hermetic_repo, tmp_path, monkeypatch):
    """Sibling worktree metadata (HEAD/config/hooks) and shared config/hooks stay byte-identical, and a
    read-only ``.git/worktrees`` -- the worker sandbox boundary -- does not block the baseline."""
    _no_native(monkeypatch)
    repo, base = hermetic_repo
    sibling = tmp_path / "sibling"
    _git(repo, "worktree", "add", "--detach", str(sibling), base)
    admin = repo / ".git" / "worktrees"
    (admin / "sibling" / "hooks").mkdir(exist_ok=True)
    before = _tree_fingerprint(repo / ".git")
    admin.chmod(0o500)
    try:
        # the sandbox's denial, reproduced: a new worktree entry cannot be created ...
        denied = subprocess.run(
            ["git", "worktree", "add", "--detach", str(tmp_path / "denied"), base],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if denied.returncode == 0:
            pytest.skip("filesystem permissions are not enforced (running as root?)")
        # ... yet the baseline lifecycle succeeds and leaves every protected path untouched.
        target = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=tmp_path / "s")
        baseline.remove_baseline_checkout(repo, target)
        assert _tree_fingerprint(repo / ".git") == before
    finally:
        admin.chmod(0o700)


def test_concurrent_checkouts_are_independent(hermetic_repo, tmp_path, monkeypatch):
    _no_native(monkeypatch)
    repo, base = hermetic_repo
    scratch = tmp_path / "s"
    first = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    second = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    assert first != second
    baseline.remove_baseline_checkout(repo, first)
    assert not first.exists()
    assert (second / "tests" / "test_a.py").is_file()
    baseline.remove_baseline_checkout(repo, second)
    assert not second.exists()


def test_relative_scratch_resolves_from_caller_directory(hermetic_repo, tmp_path, monkeypatch):
    """The private index remains accessible when Git runs from another directory."""
    _no_native(monkeypatch)
    repo, base = hermetic_repo
    monkeypatch.chdir(tmp_path)
    target = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=Path("scratch"))
    try:
        assert target.parent == tmp_path / "scratch"
        assert (target / baseline.BASELINE_MARKER).read_text().strip() == base
    finally:
        baseline.remove_baseline_checkout(repo, target)


def test_failed_native_sync_leaves_no_checkout(hermetic_repo, tmp_path, monkeypatch):
    repo, base = hermetic_repo
    scratch = tmp_path / "s"

    def boom(**kwargs):
        raise KeyboardInterrupt

    _patch_native_artifacts(monkeypatch, boom)
    with pytest.raises(KeyboardInterrupt):
        baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    assert [p.name for p in scratch.iterdir()] == []


def test_native_artifacts_are_synced_into_the_checkout(hermetic_repo, tmp_path, monkeypatch):
    repo, base = hermetic_repo
    seen = {}

    def fake_sync(*, main_root, target, autobuild):
        seen.update(main_root=main_root, target=target, autobuild=autobuild)
        (target / "ext.so").write_bytes(b"\x7fELF")
        return SimpleNamespace(missing=())

    _patch_native_artifacts(monkeypatch, fake_sync)
    target = baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=tmp_path / "s")
    try:
        assert seen["target"] == target and seen["autobuild"] is False
        assert (target / "ext.so").is_file()
    finally:
        baseline.remove_baseline_checkout(repo, target)


def test_remove_refuses_unmarked_directory(tmp_path):
    victim = tmp_path / "baseline-looks-real"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep")
    baseline.remove_baseline_checkout(tmp_path, victim)
    assert (victim / "precious.txt").read_text() == "keep"


def test_unwritable_scratch_is_unknown_with_actionable_cause(hermetic_repo, tmp_path):
    repo, _base = hermetic_repo
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory")
    out = classify_failures(
        worktree=repo,
        base_ref="HEAD",
        failed_nodeids=["tests/test_b.py::test_x"],
        timeout_s=5,
        scratch=blocker / "inner",
    )
    assert [v.status for v in out] == ["unknown"]
    assert "baseline scratch directory" in out[0].detail
    assert gate_failed(out)


def test_unknown_cause_is_exposed_in_regular_verdict(hermetic_repo):
    from parrot.flows.dev_loop.test_scope.datatypes import BaselineVerdict
    from parrot.flows.dev_loop.test_scope.verdict import build_verdict

    verdict = build_verdict(
        tier="merge",
        reports=[],
        baseline=[BaselineVerdict("tests/t.py::x", "unknown", "git read-tree denied by the sandbox")],
    )
    assert any("baseline unknown: git read-tree denied by the sandbox" in note for note in verdict.notes)


def test_manual_cli_create_and_remove_roundtrip(hermetic_repo, tmp_path, monkeypatch, capsys):
    import json

    from parrot.sdd.scripts import worktree_baseline as cli

    _no_native(monkeypatch)
    repo, base = hermetic_repo
    monkeypatch.setattr(cli, "_load_baseline", lambda: baseline)
    assert (
        cli.main(["create", "--base", base, "--worktree", str(repo), "--scratch", str(tmp_path / "s"), "--json"]) == 0
    )
    info = json.loads(capsys.readouterr().out)
    assert info["commit"] == base and Path(info["path"]).is_dir()
    assert cli.main(["remove", info["path"], "--worktree", str(repo)]) == 0
    assert not Path(info["path"]).exists()


def test_failed_materialization_leaves_no_partial_checkout(hermetic_repo, tmp_path, monkeypatch):
    _no_native(monkeypatch)
    repo, base = hermetic_repo
    scratch = tmp_path / "s p"
    real_run = subprocess.run

    def fail_checkout_index(argv, *a, **kw):
        if list(argv[:2]) == ["git", "checkout-index"]:
            (Path(argv[-1].split("=", 1)[1]) / "partial.txt").write_text("half")
            return subprocess.CompletedProcess(argv, 1, "", "fatal: Permission denied")
        return real_run(argv, *a, **kw)

    monkeypatch.setattr(baseline.subprocess, "run", fail_checkout_index)
    with pytest.raises(baseline.BaselineUnavailable, match="denied by the sandbox"):
        baseline.prepare_baseline_checkout(worktree=repo, base_ref=base, scratch=scratch)
    assert list(scratch.iterdir()) == []
