"""Admission and lossless recovery regressions for FEAT-1039."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Dict, List

import pytest

from parrot.flows.dev_loop.models import DevelopmentOutput, LLMCodeDispatchProfile
from parrot.flows.dev_loop.sdd_coder import recovery as recovery_mod
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import (
    ERROR_CODES,
    PlannedTask,
    RecoverySnapshot,
    RosterConfig,
    RosterSeat,
    TaskResult,
)
from parrot.flows.dev_loop.sdd_coder.recovery import RecoveryCaptureError, RecoveryStore

# --------------------------------------------------------------------------- helpers


def _git(*args: str, cwd: Path, check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=False)
    if check:
        assert proc.returncode == 0, proc.stderr.decode()
    return proc.stdout.decode()


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git("init", "-b", "dev", cwd=path)
    _git("config", "user.email", "t@example.com", cwd=path)
    _git("config", "user.name", "T", cwd=path)
    return path


def _tree_bytes(root: Path) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            full = Path(dirpath, name)
            out[str(full.relative_to(root))] = full.read_bytes()
    return out


class _CountingBuilder:
    """dispatcher_builder that counts every seat it is asked to build and runs a scripted behaviour."""

    def __init__(self, behaviour: Dict[str, str] | None = None) -> None:
        self.behaviour = behaviour or {}
        self.built: List[str] = []

    def __call__(self, spec, *, redis_url, max_concurrent, stream_ttl_seconds):
        self.built.append(spec.agent)
        return _ScriptedDispatcher(self.behaviour.get(spec.agent, "ok")), LLMCodeDispatchProfile()


class _ScriptedDispatcher:
    def __init__(self, behaviour: str) -> None:
        self.behaviour = behaviour

    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd, session_host=None, labels=None):
        n = int(brief.task_id.rsplit("-", 1)[-1])
        if self.behaviour == "leave_then_fail":
            # Uncommitted deliverable plus an undeclared leftover, then the seat dies.
            (Path(cwd) / "pkg").mkdir(parents=True, exist_ok=True)
            (Path(cwd) / f"pkg/t{n}.py").write_text("# partial\n")
            (Path(cwd) / "notes.txt").write_text("scratch\n")
            raise RuntimeError("seat crashed")
        if self.behaviour == "fail":
            raise RuntimeError("boom")
        (Path(cwd) / "pkg").mkdir(parents=True, exist_ok=True)
        (Path(cwd) / f"pkg/t{n}.py").write_text(f"# {brief.task_id}\n")
        return DevelopmentOutput(files_changed=[f"pkg/t{n}.py"], commit_shas=[], summary=brief.task_id)


def _roster() -> RosterConfig:
    return RosterConfig(
        seats=[
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="b", backend="codex", model="model-b"),
        ]
    )


def _engine(base_path: Path, builder: _CountingBuilder, noop_probe) -> SddCoderEngine:
    return SddCoderEngine(
        roster=_roster(), probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )


# --------------------------------------------------------------------------- M1 admission


def test_invalid_task_contract_is_a_known_error_code() -> None:
    assert "invalid_task_contract" in ERROR_CODES
    assert "recovery_capture_failed" in ERROR_CODES
    CoderFailure("invalid_task_contract", "x")  # must not be rejected by CoderError's closed set


async def test_contract_admission(git_sandbox_feature, noop_probe) -> None:
    """Reject prose targets before native or MCP reservation, on first call and on retry."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    task_file = worktree / "sdd/tasks/active/TASK-0001-demo.md"
    builder = _CountingBuilder()
    engine = _engine(base_path, builder, noop_probe)
    await engine.plan("demo", str(worktree))  # a valid plan binds the contract digest first
    task_file.write_text(
        "# TASK-0001\n\n## Files to Create / Modify\n\nImplement the thing somewhere sensible.\n\n## Acceptance Criteria\n"
    )
    _git("add", "-A", cwd=worktree)
    _git("commit", "-m", "prose task", cwd=worktree)

    async def _fresh(*_a, **_kw):  # isolate the contract admission from the assessment staleness check
        return None

    engine._assessment_for = _fresh  # type: ignore[method-assign]
    for _attempt in range(2):  # the second call is the retry: still refused, still no seat
        with pytest.raises(CoderFailure) as raised:
            await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
        assert raised.value.code == "invalid_task_contract"
        assert raised.value.details["task_ids"] == ["TASK-0001"]
    assert builder.built == [], "an invalid contract must never reach a seat"

    # Native reservation path: refused before any worktree or pool reservation exists.
    ctx = await engine._resolve_feature("demo", str(worktree))
    planned = PlannedTask(
        task_id="TASK-0001", task_file="sdd/tasks/active/TASK-0001-demo.md", title="t", seat_label="a", native=True
    )
    with pytest.raises(CoderFailure) as raised:
        await engine._reserve_native_attempt(
            ctx, planned, _roster().seats[0], model="m", assessment_id="x", execution_id=None, pool=None, attempt=1
        )
    assert raised.value.code == "invalid_task_contract"
    assert not os.path.isdir(engine._path_for(ctx, "TASK-0001", 1, None))
    assert engine._recovery_meta == {}


# --------------------------------------------------------------------------- snapshot content


async def test_snapshot_roundtrip(tmp_path: Path) -> None:
    """Recover staged and unstaged bytes separately after rejection."""
    repo = _init_repo(tmp_path / "attempt")
    binary = bytes(range(256)) * 8
    (repo / ".gitignore").write_text("out/\n")
    (repo / "to_delete.txt").write_text("gone\n")
    (repo / "to_rename.bin").write_bytes(binary)
    (repo / "two.txt").write_text("v0\n")
    (repo / "keep.bin").write_bytes(b"\x00\x01\x02")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()

    # committed layer
    (repo / "committed.txt").write_text("committed\n")
    _git("add", "committed.txt", cwd=repo)
    _git("commit", "-m", "work", cwd=repo)
    # staged layer: binary rename (with a space), deletion, first version of two.txt
    _git("mv", "to_rename.bin", "renamed file.bin", cwd=repo)
    _git("rm", "-q", "to_delete.txt", cwd=repo)
    (repo / "two.txt").write_text("v1 staged\n")
    _git("add", "two.txt", cwd=repo)
    # unstaged layer: second version of the same file and a binary edit
    (repo / "two.txt").write_text("v2 unstaged\n")
    (repo / "keep.bin").write_bytes(b"\x00\xff\xfe\x00")
    # untracked test and ignored-but-declared output
    (repo / "tests").mkdir()
    (repo / "tests/test_new.py").write_text("def test_x():\n    assert True\n")
    (repo / "out").mkdir()
    (repo / "out/gen.txt").write_bytes(b"generated\r\n\xff")
    (repo / "out/other.txt").write_text("ignored and NOT declared\n")
    original_tree = _tree_bytes(repo)
    original_index = _git("ls-files", "-s", cwd=repo)

    store = RecoveryStore(tmp_path / "durable")
    await store.hold("a" * 32, task_id="TASK-1", branch="b", path=str(repo))
    snap = await store.capture(
        attempt_uid="a" * 32,
        task_id="TASK-1",
        branch="b",
        path=str(repo),
        base_ref=base,
        declared=["out/gen.txt", "committed.txt"],
    )
    assert snap.complete and not snap.empty
    assert {b.layer for b in snap.blobs} == {"committed", "staged", "unstaged", "untracked", "ignored"}
    assert [b.path for b in snap.blobs if b.layer == "ignored"] == ["out/gen.txt"]
    assert "out/other.txt" not in [b.path for b in snap.blobs]
    # Capture never modified the original attempt.
    assert _tree_bytes(repo) == original_tree
    assert _git("ls-files", "-s", cwd=repo) == original_index

    # Rebuild from nothing but the base commit and the private snapshot.
    sdir = store.snapshot_dir("a" * 32, snap.digest)
    assert (sdir.stat().st_mode & 0o077) == 0, "snapshot directory must be owner-only"
    clone = tmp_path / "rebuilt"
    _git("clone", "-q", str(repo), str(clone), cwd=tmp_path)
    _git("config", "user.email", "t@example.com", cwd=clone)
    _git("config", "user.name", "T", cwd=clone)
    _git("checkout", "-q", "--detach", base, cwd=clone)
    patches = {b.layer: sdir / b.blob for b in snap.blobs if b.kind == "patch"}
    _git("apply", "--index", str(patches["committed"]), cwd=clone)
    _git("commit", "-q", "-m", "work", cwd=clone)
    _git("apply", "--index", str(patches["staged"]), cwd=clone)
    _git("apply", str(patches["unstaged"]), cwd=clone)
    for blob in snap.blobs:
        if blob.kind == "file":
            target = clone / blob.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((sdir / blob.blob).read_bytes())
    (clone / ".gitignore").write_text("out/\n")
    rebuilt = _tree_bytes(clone)
    rebuilt.pop("out/other.txt", None)
    expected = dict(original_tree)
    expected.pop("out/other.txt")
    assert rebuilt == expected
    assert _git("ls-files", "-s", cwd=clone) == original_index
    # Two versions of one file stay distinct.
    assert _git("show", ":two.txt", cwd=clone) == "v1 staged\n"
    assert (clone / "two.txt").read_text() == "v2 unstaged\n"
    assert (clone / "renamed file.bin").read_bytes() == binary
    assert not (clone / "to_delete.txt").exists()


async def test_empty_attempt_is_verified_empty(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "attempt")
    (repo / "a.txt").write_text("a\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    store = RecoveryStore(tmp_path / "durable")
    snap = await store.capture(
        attempt_uid="b" * 32, task_id="T", branch="b", path=str(repo), base_ref=base, declared=["a.txt"]
    )
    assert snap.empty and snap.complete
    assert not (tmp_path / "durable").exists() or not any((tmp_path / "durable").rglob("manifest.json"))


async def test_unsafe_items_are_excluded_and_keep_the_hold(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "attempt")
    (repo / "a.txt").write_text("a\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / ".env").write_text("SECRET=1\n")
    secret_outside = tmp_path / "outside.txt"
    secret_outside.write_text("TOPSECRETDATA\n")
    os.symlink(secret_outside, repo / "link")
    store = RecoveryStore(tmp_path / "durable")
    snap = await store.capture(
        attempt_uid="c" * 32, task_id="T", branch="b", path=str(repo), base_ref=base, declared=[]
    )
    assert not snap.complete
    assert [(e.path, e.reason) for e in snap.excluded] == [(".env", "credential_like")]
    link = [b for b in snap.blobs if b.path == "link"][0]
    assert link.kind == "symlink" and link.link_target == str(secret_outside) and link.blob == ""
    stored = b"".join(p.read_bytes() for p in (tmp_path / "durable").rglob("*") if p.is_file())
    assert b"SECRET=1" not in stored and b"TOPSECRETDATA" not in stored


# --------------------------------------------------------------------------- failure injection


async def test_storage_failure_retains_original(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "attempt")
    (repo / "a.txt").write_text("a\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "wip.py").write_text("print(1)\n")
    before = _tree_bytes(repo)

    def _boom(self, attempt_uid, snapshot, pending):
        raise OSError("disk full")

    monkeypatch.setattr(RecoveryStore, "_publish_sync", _boom)
    store = RecoveryStore(tmp_path / "durable")
    with pytest.raises(RecoveryCaptureError):
        await store.capture(attempt_uid="d" * 32, task_id="T", branch="b", path=str(repo), base_ref=base, declared=[])
    assert _tree_bytes(repo) == before
    assert not list((tmp_path / "durable").rglob("manifest.json"))


async def test_mutation_between_inventory_reads_fails_closed(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "attempt")
    (repo / "a.txt").write_text("a\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "wip.py").write_text("print(1)\n")

    real = recovery_mod._inventory
    calls = {"n": 0}

    async def _mutating(path, declared):
        value = await real(path, declared)
        calls["n"] += 1
        if calls["n"] == 1:
            (Path(path) / "wip.py").write_text("print(2)  # changed mid-capture\n")
        return value

    monkeypatch.setattr(recovery_mod, "_inventory", _mutating)
    store = RecoveryStore(tmp_path / "durable")
    with pytest.raises(RecoveryCaptureError, match="inventory changed"):
        await store.capture(attempt_uid="e" * 32, task_id="T", branch="b", path=str(repo), base_ref=base, declared=[])
    assert (repo / "wip.py").read_text() == "print(2)  # changed mid-capture\n"
    assert not list((tmp_path / "durable").rglob("manifest.json"))


async def test_concurrent_captures_serialize_and_agree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "attempt")
    (repo / "a.txt").write_text("a\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "wip.py").write_text("print(1)\n")
    store = RecoveryStore(tmp_path / "durable")

    async def one() -> RecoverySnapshot:
        return await store.capture(
            attempt_uid="f" * 32, task_id="T", branch="b", path=str(repo), base_ref=base, declared=[]
        )

    first, second = await asyncio.gather(one(), one())
    assert first.digest == second.digest
    assert len(list((tmp_path / "durable").rglob("manifest.json"))) == 1


async def test_hold_is_durable_and_release_is_explicit(tmp_path: Path) -> None:
    store = RecoveryStore(tmp_path / "durable")
    await store.hold("1" * 32, task_id="T", branch="feat--T-a1", path="/x")
    assert await RecoveryStore(tmp_path / "durable").held_branches() == {"feat--T-a1"}
    await store.release("1" * 32)
    assert await RecoveryStore(tmp_path / "durable").held_branches() == set()
    with pytest.raises(RecoveryCaptureError):
        await store.hold("../escape", task_id="T", branch="b", path="/x")


# --------------------------------------------------------------------------- engine lifecycle


async def test_rejected_dirty_attempt_is_held_not_retried_and_survives_cleanup(git_sandbox_feature, noop_probe) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    result = await engine.wait(job.job_id, 10)
    task: TaskResult = result.tasks[0]

    assert task.outcome == "failed"
    assert task.recovery_state == "captured" and task.snapshot_digest and task.attempt_uid
    assert len(task.attempts) == 1 and builder.built == ["nova"], "a held attempt must not be retried on another seat"
    assert "recovery_held" in task.diagnostics
    # Original leftovers are still where the seat left them, and cleanup refuses to remove the held branch.
    leftover = Path(task.worktree_path) / "notes.txt"
    assert leftover.read_text() == "scratch\n"
    report = await engine.cleanup("demo", str(worktree))
    assert task.branch in report.kept and task.branch not in report.removed
    assert Path(task.worktree_path).is_dir()

    snapshot_dir = engine._recovery.snapshot_dir(task.attempt_uid, task.snapshot_digest)
    manifest = RecoverySnapshot.model_validate(json.loads((snapshot_dir / "manifest.json").read_text()))
    assert {b.path for b in manifest.blobs if b.kind == "file"} == {"pkg/t1.py", "notes.txt"}


async def test_verified_empty_failure_still_retries(git_sandbox_feature, noop_probe) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "fail"})
    engine = _engine(base_path, builder, noop_probe)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert builder.built == ["nova", "codex"], "a verified-empty failure keeps the normal retry ladder"
    assert task.outcome == "merged"
    assert task.recovery_state is None
    assert await engine._recovery.held_branches() == set()


async def test_capture_failure_never_retries_or_deletes(git_sandbox_feature, noop_probe, monkeypatch) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)

    def _boom(self, attempt_uid, snapshot, pending):
        raise OSError("disk full")

    monkeypatch.setattr(RecoveryStore, "_publish_sync", _boom)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "capture_failed" and not task.snapshot_digest
    assert builder.built == ["nova"]
    assert (Path(task.worktree_path) / "notes.txt").exists()
    report = await engine.cleanup("demo", str(worktree))
    assert task.branch in report.kept
    with pytest.raises(CoderFailure) as raised:
        await engine.capture_attempt("0" * 32)
    assert raised.value.code == "recovery_capture_failed"
