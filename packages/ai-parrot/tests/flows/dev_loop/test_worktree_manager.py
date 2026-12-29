"""Unit tests for SubWorktreeManager (FEAT-323 TASK-1861), on a real temp git repo."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

from parrot.flows.dev_loop.native_artifacts import NativeSyncReport
from parrot.flows.dev_loop.worktree_manager import (
    SubWorktreeManager,
    SubWorktreeMergeError,
)


async def _run_git(*args: str, cwd: Path) -> None:
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    assert proc.returncode == 0, f"git {' '.join(args)} failed in {cwd}: {err.decode()}\n{out.decode()}"


async def _write_and_commit(repo: Path, filename: str, content: str, message: str) -> None:
    (repo / filename).write_text(content)
    await _run_git("add", filename, cwd=repo)
    await _run_git("commit", "-m", message, cwd=repo)


@pytest.fixture
async def git_sandbox(tmp_path):
    """Bare-ish temp repo: init, initial commit, feature branch checked out.

    Returns (base_worktree, feature_branch, worktree_base_path).
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    await _run_git("init", "-b", "main", cwd=repo)
    await _run_git("config", "user.email", "test@example.com", cwd=repo)
    await _run_git("config", "user.name", "Test", cwd=repo)
    await _write_and_commit(repo, "README.md", "hello\n", "initial commit")

    feature_branch = "feat-323-x"
    await _run_git("checkout", "-b", feature_branch, cwd=repo)

    return repo, feature_branch, tmp_path


@pytest.mark.asyncio
class TestCreate:
    async def test_paths_under_base(self, git_sandbox):
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        path = await manager.create("development.w1")

        assert Path(path).resolve().is_relative_to(Path(str(worktree_base_path)).resolve())
        assert Path(path).exists()

    async def test_base_worktree_outside_base_path_rejected(self, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        inside = tmp_path / "base" / "inside"
        inside.mkdir(parents=True)
        with pytest.raises(ValueError):
            SubWorktreeManager(
                base_worktree=str(outside),
                feature_branch="feat-x",
                worktree_base_path=str(tmp_path / "base"),
            )


@pytest.mark.asyncio
class TestMerge:
    async def test_clean_merge_two_workers(self, git_sandbox):
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        w1_path = await manager.create("development.w1")
        w2_path = await manager.create("development.w2")

        await _write_and_commit(Path(w1_path), "w1.py", "w1\n", "w1 work")
        await _write_and_commit(Path(w2_path), "w2.py", "w2\n", "w2 work")

        report = await manager.merge_sequential(resolver=None)

        assert len(report.merged) == 2
        assert report.conflicts_resolved == []
        assert report.kept_for_inspection == []
        assert (base_worktree / "w1.py").exists()
        assert (base_worktree / "w2.py").exists()

    async def test_refresh_all_fast_forwards_subworktrees(self, git_sandbox):
        """After a wave's merge, ``refresh_all`` brings every sub-worktree up
        to the integrated feature branch (so the next wave is not stale)."""
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        w1_path = await manager.create("development.w1")
        w2_path = await manager.create("development.w2")

        # Only w1 does work this wave; w2 produced nothing.
        await _write_and_commit(Path(w1_path), "w1.py", "w1\n", "w1 work")
        await manager.merge_sequential(resolver=None)

        # Before refresh: w2's sub-worktree cannot see w1's merged file.
        assert not (Path(w2_path) / "w1.py").exists()

        await manager.refresh_all()

        # After refresh: every live sub-worktree contains the merged output.
        assert (Path(w1_path) / "w1.py").exists()
        assert (Path(w2_path) / "w1.py").exists()

    async def test_conflict_calls_resolver(self, git_sandbox):
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        w1_path = await manager.create("development.w1")
        # Conflicting edits to the SAME file on both branches.
        await _write_and_commit(base_worktree, "README.md", "base change\n", "base edits readme")
        await _write_and_commit(Path(w1_path), "README.md", "worker change\n", "worker edits readme")

        calls = []

        async def resolver(path: str, description: str) -> bool:
            calls.append((path, description))
            # Simulate the resolver fixing the conflict in-place and committing.
            (base_worktree / "README.md").write_text("resolved\n")
            await _run_git("add", "README.md", cwd=base_worktree)
            await _run_git("commit", "-m", "resolve conflict", cwd=base_worktree)
            return True

        report = await manager.merge_sequential(resolver=resolver)

        assert len(calls) == 1
        # Regression (FEAT-323 TASK-1864 found this): the resolver must
        # receive `base_worktree` — where `git merge` actually ran and the
        # conflict markers/`git status` live — NOT the failed worker's own
        # sub-worktree (`w1_path`), which never has any conflict state.
        assert calls[0][0] == str(base_worktree.resolve())
        assert calls[0][0] != w1_path
        assert report.conflicts_resolved == [f"{feature_branch}--development-w1"]
        assert report.kept_for_inspection == []

    async def test_resolver_failure_raises_and_keeps(self, git_sandbox):
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        w1_path = await manager.create("development.w1")
        await _write_and_commit(base_worktree, "README.md", "base change\n", "base edits readme")
        await _write_and_commit(Path(w1_path), "README.md", "worker change\n", "worker edits readme")

        async def failing_resolver(path: str, description: str) -> bool:
            return False

        with pytest.raises(SubWorktreeMergeError) as excinfo:
            await manager.merge_sequential(resolver=failing_resolver)

        assert excinfo.value.branch == f"{feature_branch}--development-w1"
        assert Path(w1_path).exists()  # sub-worktree preserved for inspection

    async def test_no_resolver_raises_and_keeps(self, git_sandbox):
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        w1_path = await manager.create("development.w1")
        await _write_and_commit(base_worktree, "README.md", "base change\n", "base edits readme")
        await _write_and_commit(Path(w1_path), "README.md", "worker change\n", "worker edits readme")

        with pytest.raises(SubWorktreeMergeError):
            await manager.merge_sequential(resolver=None)

        assert Path(w1_path).exists()


@pytest.mark.asyncio
class TestCleanup:
    async def test_removes_merged_keeps_conflicted(self, git_sandbox):
        base_worktree, feature_branch, worktree_base_path = git_sandbox
        manager = SubWorktreeManager(
            base_worktree=str(base_worktree),
            feature_branch=feature_branch,
            worktree_base_path=str(worktree_base_path),
        )

        clean_path = await manager.create("development.w1")
        conflict_path = await manager.create("development.w2")

        await _write_and_commit(Path(clean_path), "clean.py", "clean\n", "clean work")
        await _write_and_commit(base_worktree, "README.md", "base change\n", "base edits readme")
        await _write_and_commit(Path(conflict_path), "README.md", "worker change\n", "worker edits readme")

        with pytest.raises(SubWorktreeMergeError):
            await manager.merge_sequential(resolver=None)

        await manager.cleanup(keep_on_conflict=True)

        assert not Path(clean_path).exists()
        assert Path(conflict_path).exists()


@pytest.mark.asyncio
async def test_merge_sequential_aborts_an_interrupted_merge(tmp_path, monkeypatch) -> None:
    """Host cancellation mid-`git merge` must leave the feature worktree clean (no MERGE_HEAD)."""
    import asyncio

    from parrot.flows.dev_loop.worktree_manager import SubWorktreeManager

    base = tmp_path / "base"
    base.mkdir()
    manager = SubWorktreeManager(base_worktree=str(base), feature_branch="feat", worktree_base_path=str(tmp_path))
    manager._created["w1"] = (str(tmp_path / "w1"), "feat--w1")
    calls: list[tuple[str, ...]] = []

    async def fake_git(*args: str, cwd: str):
        calls.append(args)
        if args[0] == "rev-list":
            return 0, "1\n", ""
        if args[:2] == ("merge", "--abort"):
            return 0, "", ""
        if args[0] == "merge":
            await asyncio.sleep(30)  # the child hangs until the host cancels us
        return 0, "", ""

    monkeypatch.setattr(manager, "_git", fake_git)
    task = asyncio.create_task(manager.merge_sequential(resolver=None))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ("merge", "--abort") in calls
    assert calls.index(("merge", "--abort")) > calls.index(("merge", "--no-ff", "feat--w1", "-m", "merge feat--w1"))


@pytest.mark.asyncio
async def test_create_with_base_forks_from_that_branch(git_sandbox) -> None:
    """FEAT-709: create(base=...) starts the new branch at the given branch."""
    base_worktree, feature_branch, worktree_base_path = git_sandbox
    await _run_git("checkout", "-b", "attempt-a1", cwd=base_worktree)
    await _write_and_commit(base_worktree, "fix.txt", "x\n", "attempt commit")
    await _run_git("checkout", feature_branch, cwd=base_worktree)
    manager = SubWorktreeManager(
        base_worktree=str(base_worktree),
        feature_branch=feature_branch,
        worktree_base_path=str(worktree_base_path),
    )
    path = await manager.create("development.w9", base="attempt-a1")
    assert (Path(path) / "fix.txt").exists()
    await _run_git("merge-base", "--is-ancestor", "attempt-a1", "HEAD", cwd=Path(path))


@pytest.mark.asyncio
async def test_subworktree_create_syncs_artifacts(git_sandbox) -> None:
    """A declared artifact from the sandbox main checkout lands in the sub-worktree."""
    base_worktree, feature_branch, worktree_base_path = git_sandbox
    artifact = base_worktree / "native" / "artifact.so"
    artifact.parent.mkdir()
    artifact.write_bytes(b"native artifact")
    (base_worktree / "pyproject.toml").write_text(
        "[tool.parrot.worktree]\n"
        "enabled = true\n\n"
        "[[tool.parrot.worktree.native_group]]\n"
        'name = "test-native"\n'
        'copy_globs = ["native/*.so"]\n'
    )
    manager = SubWorktreeManager(
        base_worktree=str(base_worktree),
        feature_branch=feature_branch,
        worktree_base_path=str(worktree_base_path),
    )

    path = await manager.create("development.w1")

    assert (Path(path) / "native" / "artifact.so").read_bytes() == b"native artifact"


_NATIVE_MANIFEST = (
    "[tool.parrot.worktree]\n"
    "enabled = true\n\n"
    "[[tool.parrot.worktree.native_group]]\n"
    'name = "test-native"\n'
    'copy_globs = ["native/*.so"]\n'
)


async def _feature_worktree_sandbox(main: Path, tmp_path: Path) -> tuple[Path, str]:
    """Add a real feature worktree next to ``main``, whose pyproject declares ``native/*.so``."""
    (main / "pyproject.toml").write_text(_NATIVE_MANIFEST)
    await _run_git("add", "pyproject.toml", cwd=main)
    await _run_git("commit", "-m", "declare native group", cwd=main)
    feature_branch = "feat-900-native"
    feature = tmp_path / "wt" / feature_branch
    feature.parent.mkdir()
    await _run_git("worktree", "add", "-b", feature_branch, str(feature), cwd=main)
    return feature, feature_branch


@pytest.mark.asyncio
async def test_subworktree_prefers_feature_worktree_artifacts(git_sandbox, tmp_path) -> None:
    """An artifact rebuilt in the feature worktree wins over the main checkout's older copy."""
    main, _branch, _base = git_sandbox
    feature, feature_branch = await _feature_worktree_sandbox(main, tmp_path)
    for root, payload in ((main, b"old build"), (feature, b"rebuilt in the feature worktree")):
        (root / "native").mkdir()
        (root / "native" / "artifact.so").write_bytes(payload)
    (main / "native" / "main_only.so").write_bytes(b"main only")
    manager = SubWorktreeManager(
        base_worktree=str(feature),
        feature_branch=feature_branch,
        worktree_base_path=str(tmp_path / "wt"),
    )

    path = await manager.create("development.w1")

    assert (Path(path) / "native" / "artifact.so").read_bytes() == b"rebuilt in the feature worktree"
    assert (Path(path) / "native" / "main_only.so").read_bytes() == b"main only"


@pytest.mark.asyncio
async def test_subworktree_overlay_failure_does_not_raise(git_sandbox, tmp_path, monkeypatch, caplog) -> None:
    """An overlay that raises is logged; the main checkout's artifacts stay in place."""
    main, _branch, _base = git_sandbox
    feature, feature_branch = await _feature_worktree_sandbox(main, tmp_path)
    (main / "native").mkdir()
    (main / "native" / "artifact.so").write_bytes(b"old build")

    def failing_overlay(*, source_root: Path, target: Path) -> list[str]:
        raise RuntimeError("overlay exploded")

    monkeypatch.setattr("parrot.flows.dev_loop.worktree_manager.overlay_native_artifacts", failing_overlay)
    manager = SubWorktreeManager(
        base_worktree=str(feature),
        feature_branch=feature_branch,
        worktree_base_path=str(tmp_path / "wt"),
    )

    with caplog.at_level(logging.WARNING):
        path = await manager.create("development.w1")

    assert (Path(path) / "native" / "artifact.so").read_bytes() == b"old build"
    assert "overlay exploded" in caplog.text


@pytest.mark.asyncio
async def test_subworktree_sync_failure_does_not_raise(git_sandbox, monkeypatch, caplog) -> None:
    """A sync that raises is logged and ``create()`` still returns the path."""
    base_worktree, feature_branch, worktree_base_path = git_sandbox

    def failing_sync(*, main_root: Path, target: Path) -> NativeSyncReport:
        raise RuntimeError("sync exploded")

    monkeypatch.setattr("parrot.flows.dev_loop.worktree_manager.sync_native_artifacts", failing_sync)
    manager = SubWorktreeManager(
        base_worktree=str(base_worktree),
        feature_branch=feature_branch,
        worktree_base_path=str(worktree_base_path),
    )

    with caplog.at_level(logging.WARNING):
        path = await manager.create("development.w1")

    assert Path(path).exists()
    assert "native artifact sync failed" in caplog.text
    assert "sync exploded" in caplog.text


@pytest.mark.asyncio
async def test_subworktree_sync_warnings_are_logged(git_sandbox, monkeypatch, caplog) -> None:
    """Each report warning reaches the logger at WARNING level."""
    base_worktree, feature_branch, worktree_base_path = git_sandbox

    def warning_sync(*, main_root: Path, target: Path) -> NativeSyncReport:
        return NativeSyncReport(enabled=True, warnings=["first warning", "second warning"])

    monkeypatch.setattr("parrot.flows.dev_loop.worktree_manager.sync_native_artifacts", warning_sync)
    manager = SubWorktreeManager(
        base_worktree=str(base_worktree),
        feature_branch=feature_branch,
        worktree_base_path=str(worktree_base_path),
    )

    with caplog.at_level(logging.WARNING):
        await manager.create("development.w1")

    warning_messages = [record.message for record in caplog.records if record.levelno == logging.WARNING]
    assert "native artifacts: first warning" in warning_messages
    assert "native artifacts: second warning" in warning_messages
