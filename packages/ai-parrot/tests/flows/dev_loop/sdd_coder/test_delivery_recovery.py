"""Admission and lossless recovery regressions for FEAT-1039."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

import pytest

from parrot.flows.dev_loop.models import DevelopmentOutput, LLMCodeDispatchProfile
from parrot.flows.dev_loop.sdd_coder import recovery as recovery_mod
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy, StrongModelIdentity
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.models import (
    ERROR_CODES,
    PlannedTask,
    RecoveryPathDisposition,
    RecoveryResolution,
    RecoverySnapshot,
    RosterConfig,
    RosterSeat,
    TaskResult,
)
from parrot.flows.dev_loop.sdd_coder.recovery import RecoveryCaptureError, RecoveryReviewError, RecoveryStore
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey, SuspensionRecord
from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe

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
        if self.behaviour == "verify_seed":
            assert (Path(cwd) / f"pkg/t{n}.py").read_text() == "# partial\n"
            assert not (Path(cwd) / "notes.txt").exists()
            assert "read every page" in brief.validation_verdict
        if self.behaviour in ("leave_then_fail", "declared_only"):
            # Uncommitted deliverable plus an undeclared leftover, then the seat dies.
            (Path(cwd) / "pkg").mkdir(parents=True, exist_ok=True)
            (Path(cwd) / f"pkg/t{n}.py").write_text("# partial\n")
            if self.behaviour == "leave_then_fail":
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


async def test_rehold_keeps_the_seat_and_refuses_another_execution(tmp_path: Path) -> None:
    store = RecoveryStore(tmp_path / "durable")
    uid = "2" * 32
    await store.hold(uid, task_id="T", branch="b", path="/x", execution_id="owner", meta={"seat_label": "native"})

    await store.hold(uid, task_id="T", branch="b", path="/x", execution_id="owner", meta={"seat_label": ""})
    assert (await store.inventory())[uid]["meta"]["seat_label"] == "native"

    with pytest.raises(RecoveryCaptureError):
        await store.hold(uid, task_id="T", branch="b", path="/x", execution_id="intruder")
    assert (await store.inventory())[uid]["execution_id"] == "owner"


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
    with pytest.raises(CoderFailure) as blocked:
        await engine.cleanup("demo", str(worktree))
    assert blocked.value.code == "recovery_pending"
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
    with pytest.raises(CoderFailure) as blocked:
        await engine.cleanup("demo", str(worktree))
    assert blocked.value.code == "recovery_pending"
    with pytest.raises(CoderFailure) as raised:
        await engine.capture_attempt("0" * 32)
    assert raised.value.code == "recovery_capture_failed"


# --------------------------------------------------------------------------- review binding (TASK-6535)

OWNER = "11111111-1111-4111-8111-111111111111"
FOREIGN = "22222222-2222-4222-8222-222222222222"
UID = "r" * 32


def _classify(path: str) -> str:
    return "declared"


async def _captured(tmp_path: Path, *, count: int = 11, secret: bool = True) -> RecoveryStore:
    repo = _init_repo(tmp_path / "attempt")
    (repo / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    for i in range(count):
        (repo / f"f{i:02d}.txt").write_text(f"print({i})\n")
    if secret:
        (repo / "conf.txt").write_text("api_key = hunter2hunter2\n")
    (repo / "blob.bin").write_bytes(b"\x00\x01binary")
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    await store.capture(
        attempt_uid=UID, task_id="TASK-1", branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )
    return store


async def _read_all(store: RecoveryStore, owner: str = OWNER):
    items, cursor, last = [], None, {}
    while True:
        last = await store.report(UID, owner, cursor, classify=_classify)
        items += last["items"]
        cursor = last["cursor"]
        if cursor is None:
            return items, last


def _resolution(items, last, **over) -> RecoveryResolution:
    base = dict(
        report_ref=last["report_ref"],
        snapshot_digest=last["snapshot_digest"],
        revision=last["revision"],
        request_id="req-00000001",
        decision="reuse",
        reason="the work is sound",
        review_evidence="read every page",
        paths=[
            RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="reuse", reason="keep it") for i in items
        ],
        remaining_work="the rest of the task remains",
    )
    base.update(over)
    return RecoveryResolution(**base)


async def test_review_pages_are_bounded_redacted_and_explain_unavailable(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    first = await store.report(UID, OWNER, None, classify=_classify)
    assert len(first["items"]) == 8 and first["cursor"] and first["report_ref"] == ""
    items, last = await _read_all(store)
    assert len(items) == 13 and last["report_ref"]
    by_path = {i["path"]: i for i in items}
    assert "hunter2" not in by_path["conf.txt"]["excerpt"] and "[REDACTED]" in by_path["conf.txt"]["excerpt"]
    assert by_path["blob.bin"]["unavailable_reason"] == "binary" and not by_path["blob.bin"]["previewable"]


async def test_review_binding_rejects_foreign_stale_skipped_and_partial(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    first = await store.report(UID, OWNER, None, classify=_classify)
    with pytest.raises(RecoveryReviewError) as raised:
        await store.report(UID, FOREIGN, None, classify=_classify)
    assert raised.value.code == "recovery_scope_mismatch"
    with pytest.raises(RecoveryReviewError) as raised:
        await store.report(UID, OWNER, first["cursor"].rsplit(".", 1)[0] + ".000000000000", classify=_classify)
    assert raised.value.code == "recovery_scope_mismatch"
    digest, rev, _idx, tag = first["cursor"].split(".")
    with pytest.raises(RecoveryReviewError) as raised:  # skipping ahead of the pages actually retrieved
        await store.report(UID, OWNER, f"{digest}.{rev}.12.{tag}", classify=_classify)
    assert raised.value.code == "recovery_stale"
    with pytest.raises(RecoveryReviewError) as raised:
        await store.report(UID, OWNER, f"{'0' * 16}.{rev}.8.{tag}", classify=_classify)
    assert raised.value.code == "recovery_stale"

    # Only the first page was read: there is no report_ref, so nothing can be resolved.
    items, last = await _read_all(store)
    partial = _resolution(items, last, report_ref="0" * 64)
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(UID, OWNER, partial, classify=_classify)
    assert raised.value.code == "recovery_review_required"
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(UID, FOREIGN, _resolution(items, last), classify=_classify)
    assert raised.value.code == "recovery_scope_mismatch"
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(UID, OWNER, _resolution(items, last, revision=last["revision"] + 1), classify=_classify)
    assert raised.value.code == "recovery_stale"
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(UID, OWNER, _resolution(items[:-1], last), classify=_classify)
    assert raised.value.code == "recovery_review_required"
    ghost = RecoveryPathDisposition(path="ghost.py", layer="untracked", action="exclude", reason="not there")
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(
            UID, OWNER, _resolution(items, last, paths=_resolution(items, last).paths + [ghost]), classify=_classify
        )
    assert raised.value.code == "recovery_scope_mismatch"
    assert UID in await store.pending_attempts() and store.is_held(UID)


async def test_review_resolution_replay_conflict_and_concurrency(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    items, last = await _read_all(store)
    reuse = _resolution(items, last)
    other = _resolution(items, last, request_id="req-00000002", reason="a different story")

    results = await asyncio.gather(
        store.resolve(UID, OWNER, reuse, classify=_classify),
        store.resolve(UID, OWNER, other, classify=_classify),
        store.resolve(UID, OWNER, reuse, classify=_classify),
        return_exceptions=True,
    )
    receipts = [r for r in results if not isinstance(r, BaseException)]
    errors = [r for r in results if isinstance(r, RecoveryReviewError)]
    assert len(receipts) + len(errors) == 3 and len(errors) <= 1
    winner = receipts[0][0]
    assert all(r[0].payload_digest == winner.payload_digest for r in receipts), "exactly one decision is recorded"
    assert sum(1 for _r, new in receipts if new) == 1
    assert all(e.code == "recovery_conflict" for e in errors)
    # Non-discard choices stay held and pending transfer.
    assert winner.state == "pending_transfer" and store.is_held(UID) and UID in await store.pending_attempts()
    again, is_new = await store.resolve(
        UID, OWNER, reuse if winner.request_id == reuse.request_id else other, classify=_classify
    )
    assert again == winner and not is_new
    conflicting = other if winner.request_id == reuse.request_id else reuse
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(UID, OWNER, conflicting, classify=_classify)
    assert raised.value.code == "recovery_conflict"
    # Same request id with a different payload is a conflict too.
    with pytest.raises(RecoveryReviewError):
        await store.resolve(
            UID, OWNER, _resolution(items, last, request_id=winner.request_id, reason="changed"), classify=_classify
        )


async def test_discard_needs_consistent_complete_dispositions_and_releases(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    items, last = await _read_all(store)
    with pytest.raises(RecoveryReviewError) as raised:  # discard cannot carry reuse paths
        await store.resolve(UID, OWNER, _resolution(items, last, decision="discard"), classify=_classify)
    assert raised.value.code == "recovery_review_required"
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    receipt, is_new = await store.resolve(
        UID, OWNER, _resolution(items, last, decision="discard", paths=excluded), classify=_classify
    )
    assert is_new and receipt.state == "resolved"
    assert not store.is_held(UID) and UID not in await store.pending_attempts()
    assert await RecoveryStore(tmp_path / "durable").held_branches() == set()


async def test_pending_review_blocks_replacement_and_is_surfaced(git_sandbox_feature, noop_probe) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured"
    assert task.attempt_uid in await engine._recovery.pending_attempts()

    with pytest.raises(CoderFailure) as raised:
        await engine._require_no_pending_recovery(task.task_id)
    assert raised.value.code == "recovery_review_required"
    await engine._require_no_pending_recovery("TASK-0002")  # a different task is unaffected
    assert (await engine.plan("demo", str(worktree))).recovery_pending == [task.attempt_uid]


# --------------------------------------------------------------------------- verified transfer (TASK-6536)

EXEC_ID = "33333333-3333-4333-8333-333333333333"


async def _read_pages(engine: SddCoderEngine, worktree: Path, task) -> tuple:
    items, cursor, last = [], None, {}
    while True:
        last = await engine.recovery_report("demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid, cursor)
        items += last["items"]
        cursor = last["cursor"]
        if cursor is None:
            return items, last


def _decision(items, last, request_id: str, reuse: set) -> RecoveryResolution:
    return RecoveryResolution(
        report_ref=last["report_ref"],
        snapshot_digest=last["snapshot_digest"],
        revision=last["revision"],
        request_id=request_id,
        decision="reuse",
        reason="keep the declared deliverable",
        review_evidence="read every page",
        paths=[
            RecoveryPathDisposition(
                path=i["path"], layer=i["layer"], action="reuse" if i["path"] in reuse else "exclude", reason="reviewed"
            )
            for i in items
        ],
        remaining_work="the rest of the task remains",
    )


async def test_recovery_matrix_failed_handoff_then_selective_transfer(git_sandbox_feature, noop_probe) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured" and task.attempt_uid
    source = Path(task.worktree_path)
    before = _tree_bytes(source)
    assert before["pkg/t1.py"] == b"# partial\n" and before["notes.txt"] == b"scratch\n"

    # 1. A handoff that selects an undeclared file is refused before any write; the source survives.
    items, last = await _read_pages(engine, worktree, task)
    with pytest.raises(CoderFailure) as refused:
        await engine.resolve_recovery(
            "demo",
            str(worktree),
            task.task_id,
            EXEC_ID,
            task.attempt_uid,
            _decision(items, last, "req-bad-0001", {"pkg/t1.py", "notes.txt"}),
        )
    assert refused.value.code == "recovery_scope_mismatch"
    assert _tree_bytes(source) == before
    assert task.attempt_uid in await engine._recovery.pending_attempts(), "the hold must survive a refused transfer"
    attempt_dir = engine._recovery._attempt_dir(task.attempt_uid)
    assert not (attempt_dir / "decision.json").exists(), "the stale receipt must be invalidated"
    assert json.loads((attempt_dir / "transfer.json").read_text())["state"] == "failed"
    assert not list(attempt_dir.glob("candidate-*"))

    # 2. Back in review: only the declared deliverable is selected and transferred, byte for byte.
    items, last = await _read_pages(engine, worktree, task)
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _decision(items, last, "req-good-0001", {"pkg/t1.py"}),
    )
    transfer = out["transfer"]
    candidate = Path(transfer["candidate_dir"])
    assert transfer["state"] == "verified" and set(transfer["files"]) == {"pkg/t1.py"}
    assert _tree_bytes(candidate) == {"pkg/t1.py": b"# partial\n"}, "no unselected or protected byte may enter"
    assert [e["path"] for e in transfer["excluded"]] == ["notes.txt"]
    assert _tree_bytes(source) == before, "the source is never moved or modified"
    assert task.attempt_uid not in await engine._recovery.pending_attempts()
    assert (engine._recovery.snapshot_dir(task.attempt_uid, task.snapshot_digest) / "manifest.json").exists()
    # A transfer alone is never acceptance: the original outcome is unchanged and the replay is idempotent.
    assert task.outcome == "failed"


async def _patch_attempt(tmp_path: Path):
    repo = _init_repo(tmp_path / "attempt")
    (repo / "a.txt").write_text("one\ntwo\n")
    (repo / "b.txt").write_text("keep\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    _git("branch", "other", cwd=repo)
    (repo / "a.txt").write_text("one\nTWO\n")
    _git("add", "a.txt", cwd=repo)
    (repo / "b.txt").write_text("keep\nmore\n")
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    await store.capture(
        attempt_uid=UID, task_id="TASK-1", branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )
    return repo, store


async def _decide(store: RecoveryStore, reuse, layers=None):
    items, last = await _read_all(store)
    res = _resolution(
        items,
        last,
        paths=[
            RecoveryPathDisposition(
                path=i["path"],
                layer=i["layer"],
                action="reuse" if (i["path"], i["layer"]) in reuse else "exclude",
                reason="reviewed",
            )
            for i in items
        ],
    )
    await store.resolve(UID, OWNER, res, classify=_classify)
    return res


async def test_transfer_applies_one_patch_layer_and_refuses_drift_and_ambiguity(tmp_path: Path) -> None:
    repo, store = await _patch_attempt(tmp_path)
    before = _tree_bytes(repo)

    res = await _decide(store, {("a.txt", "staged")})
    transfer = await store.transfer(UID, OWNER, res, base_cwd=str(repo), current_ref="HEAD")
    cand = Path(transfer["candidate_dir"])
    assert _tree_bytes(cand) == {"a.txt": b"one\nTWO\n"} and _tree_bytes(repo) == before
    assert not store.is_held(UID), "a verified transfer releases only its own hold"

    # Base drift: another branch changed the selected path after the recorded base.
    repo2, store2 = await _patch_attempt(tmp_path / "second")
    # Keep the attempt tree intact: commit the drift from a separate worktree on `other`.
    other = tmp_path / "other-wt"
    _git("worktree", "add", str(other), "other", cwd=repo2)
    (other / "a.txt").write_text("drifted\n")
    _git("commit", "-am", "drift", cwd=other)
    res2 = await _decide(store2, {("a.txt", "staged")})
    with pytest.raises(RecoveryReviewError) as drift:
        await store2.transfer(UID, OWNER, res2, base_cwd=str(repo2), current_ref="other")
    assert drift.value.code == "recovery_stale"
    assert store2.is_held(UID), "the last usable copy survives a failed transfer"
    attempt_dir = store2._attempt_dir(UID)
    assert not (attempt_dir / "decision.json").exists() and not list(attempt_dir.glob("candidate-*"))
    assert not list(attempt_dir.glob(".candidate-*"))


async def test_transfer_refuses_patch_layer_when_an_earlier_layer_changed_the_same_path(tmp_path: Path) -> None:
    """A staged patch replayed on the base would drop the committed change and invent a version never held."""
    repo = _init_repo(tmp_path / "attempt")
    lines = [f"line{i}" for i in range(1, 21)]
    (repo / "a.txt").write_text("\n".join(lines) + "\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "a.txt").write_text("\n".join(["COMMITTED"] + lines[1:]) + "\n")
    _git("commit", "-am", "attempt commit", cwd=repo)
    (repo / "a.txt").write_text("\n".join(["COMMITTED"] + lines[1:19] + ["STAGED"]) + "\n")
    _git("add", "a.txt", cwd=repo)
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    await store.capture(
        attempt_uid=UID, task_id="TASK-1", branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )
    res = await _decide(store, {("a.txt", "staged")})
    with pytest.raises(RecoveryReviewError) as refused:
        await store.transfer(UID, OWNER, res, base_cwd=str(repo), current_ref=base)
    assert refused.value.code == "recovery_scope_mismatch"
    assert store.is_held(UID), "the last usable copy survives a refused transfer"
    assert not list(store._attempt_dir(UID).glob("candidate-*"))


async def test_transfer_refuses_foreign_owner_without_invalidating(tmp_path: Path) -> None:
    repo, store = await _patch_attempt(tmp_path)
    res = await _decide(store, {("b.txt", "unstaged")})
    with pytest.raises(RecoveryReviewError) as foreign:
        await store.transfer(UID, FOREIGN, res, base_cwd=str(repo), current_ref="HEAD")
    assert foreign.value.code == "recovery_scope_mismatch"
    assert (store._attempt_dir(UID) / "decision.json").exists() and store.is_held(UID)


# --------------------------------------------------------------------------- retention (TASK-6537)


async def _fail_engine(git_sandbox_feature, noop_probe):
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, _CountingBuilder({"nova": "leave_then_fail"}), noop_probe)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"])
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured"
    return engine, worktree, base_path, task


@pytest.mark.parametrize("keep_conflicted", [True, False])
async def test_cleanup_hold_survives_both_flags_and_restart(git_sandbox_feature, noop_probe, keep_conflicted) -> None:
    engine, worktree, base_path, task = await _fail_engine(git_sandbox_feature, noop_probe)
    with pytest.raises(CoderFailure) as blocked:
        await engine.cleanup("demo", str(worktree), keep_conflicted=keep_conflicted)
    assert blocked.value.code == "recovery_pending"
    assert (Path(task.worktree_path) / "notes.txt").exists()

    restarted = _engine(base_path, _CountingBuilder(), noop_probe)  # new process: nothing in memory
    assert task.attempt_uid in await restarted._recovery.pending_attempts()
    assert task.branch in await restarted._recovery.held_branches()
    assert (Path(task.worktree_path) / "notes.txt").exists()


async def test_end_execution_cannot_abandon_unresolved_work(git_sandbox_feature, noop_probe) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, _CountingBuilder({"nova": "leave_then_fail"}), noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured"
    with pytest.raises(CoderFailure) as raised:
        await engine.end_execution(EXEC_ID)
    assert raised.value.code == "recovery_pending"
    with pytest.raises(CoderFailure) as blocked:
        await engine.cleanup("demo", str(worktree), execution_id=EXEC_ID)
    assert blocked.value.code == "recovery_pending"
    assert Path(task.worktree_path).is_dir()


async def test_unknown_state_blocks_cleanup_before_any_mutation(git_sandbox_feature, noop_probe) -> None:
    engine, worktree, _bp, task = await _fail_engine(git_sandbox_feature, noop_probe)
    broken = engine._recovery.root / ("u" * 32)
    broken.mkdir(parents=True)
    (broken / "hold.json").write_text("{not json")
    with pytest.raises(CoderFailure) as raised:
        await engine.cleanup("demo", str(worktree))
    assert raised.value.code == "recovery_pending"
    assert Path(task.worktree_path).is_dir() and (Path(task.worktree_path) / "notes.txt").exists()


async def test_reconstruct_adopts_only_owned_inactive_holds(tmp_path: Path) -> None:
    store = RecoveryStore(tmp_path / "durable")
    meta = {"task_file": "t.md", "feature_worktree": "/wt", "feature_branch": "feat"}
    await store.hold("a" * 32, task_id="TASK-1", branch="b1", path="/p1", execution_id=OWNER, meta=meta)
    await store.hold("b" * 32, task_id="TASK-2", branch="b2", path="/p2", execution_id=FOREIGN, meta=meta)
    await store.hold("c" * 32, task_id="TASK-3", branch="b3", path="/p3", execution_id=OWNER, meta=meta)
    fresh = RecoveryStore(tmp_path / "durable")
    adopted = await fresh.reconstruct(OWNER, active_tasks={"TASK-3"}, worktree="/wt")
    assert set(adopted) == {"a" * 32}
    assert fresh.is_held("a" * 32) and not fresh.is_held("b" * 32) and not fresh.is_held("c" * 32)
    # Foreign and active holds still block removal through the durable record.
    assert await fresh.held_branches() == {"b1", "b2", "b3"}
    assert await fresh.reconstruct(OWNER, active_tasks=set(), worktree="/elsewhere") == {}


async def test_begin_execution_captures_uncaptured_adopted_native_hold(
    git_sandbox_feature: tuple, noop_probe: RosterProbe, monkeypatch: pytest.MonkeyPatch
) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)
    source = Path(prep.worktree_path)
    (source / "pkg/t1.py").write_text("# recovered\n")

    restarted = _native_engine(base_path, noop_probe)
    view = await restarted.begin_execution("demo", str(worktree), EXEC_ID)
    assert view.recovery_pending == [prep.attempt_uid]
    items, last = await _read_pages(restarted, worktree, prep)
    assert {(item["path"], item["layer"]) for item in items} == {("pkg/t1.py", "untracked")}
    digest = last["snapshot_digest"]
    assert digest and source.is_dir() and (source / "pkg/t1.py").read_text() == "# recovered\n"

    repeated = await restarted.begin_execution("demo", str(worktree), EXEC_ID)
    assert repeated.recovery_pending == [prep.attempt_uid]
    assert (await restarted._recovery.inventory())[prep.attempt_uid]["snapshot_digest"] == digest

    restarted_again = _native_engine(base_path, noop_probe)

    async def _unexpected_capture(_attempt_uid: str) -> RecoverySnapshot:
        raise AssertionError("an existing immutable snapshot must not be captured again")

    monkeypatch.setattr(restarted_again, "capture_attempt", _unexpected_capture)
    replay = await restarted_again.begin_execution("demo", str(worktree), EXEC_ID)
    assert replay.recovery_pending == [prep.attempt_uid]
    items, last = await _read_pages(restarted_again, worktree, prep)
    resolution = _decision(items, last, "adopted-native-review", {"pkg/t1.py"}).model_copy(
        update={"decision": "repair"}
    )
    await restarted_again.resolve_recovery("demo", str(worktree), prep.task_id, EXEC_ID, prep.attempt_uid, resolution)
    repair = await restarted_again.prepare_native("demo", str(worktree), prep.task_id, EXEC_ID)
    assert Path(repair.worktree_path, "pkg/t1.py").read_text() == "# recovered\n"
    assert "read every page" in repair.validation_verdict


async def test_begin_execution_does_not_capture_live_native_hold(
    git_sandbox_feature: tuple, noop_probe: RosterProbe, monkeypatch: pytest.MonkeyPatch
) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)
    Path(prep.worktree_path, "pkg/t1.py").write_text("# still live\n")

    async def _unexpected_capture(_attempt_uid: str) -> RecoverySnapshot:
        raise AssertionError("ordinary resume must not capture a live native attempt")

    monkeypatch.setattr(engine, "capture_attempt", _unexpected_capture)
    view = await engine.begin_execution("demo", str(worktree), EXEC_ID)
    assert prep.attempt_uid not in view.recovery_pending
    assert not (await engine._recovery.inventory())[prep.attempt_uid]["snapshot_digest"]


async def test_adopted_native_capture_failure_is_retryable(
    git_sandbox_feature: tuple, noop_probe: RosterProbe, monkeypatch: pytest.MonkeyPatch
) -> None:
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)
    source = Path(prep.worktree_path)
    (source / "pkg/t1.py").write_text("# retry me\n")

    restarted = _native_engine(base_path, noop_probe)
    capture = restarted._recovery.capture

    async def _fail_capture(**_kwargs: object) -> RecoverySnapshot:
        raise RecoveryCaptureError("temporary capture failure")

    monkeypatch.setattr(restarted._recovery, "capture", _fail_capture)
    view = await restarted.begin_execution("demo", str(worktree), EXEC_ID)
    assert view.recovery_pending == [prep.attempt_uid]
    with pytest.raises(CoderFailure) as raised:
        await _read_pages(restarted, worktree, prep)
    assert raised.value.code == "recovery_capture_failed"
    assert "temporary capture failure" in raised.value.message
    record = (await restarted._recovery.inventory())[prep.attempt_uid]
    assert record["state"] == "held" and not record["snapshot_digest"]
    assert source.is_dir() and (source / "pkg/t1.py").read_text() == "# retry me\n"

    monkeypatch.setattr(restarted._recovery, "capture", capture)
    items, _last = await _read_pages(restarted, worktree, prep)
    assert {item["path"] for item in items} == {"pkg/t1.py"}
    assert (await restarted._recovery.inventory())[prep.attempt_uid]["snapshot_digest"]


async def _restarted_native(git_sandbox_feature: tuple, noop_probe: RosterProbe) -> tuple:
    """A prepared native attempt and a fresh engine that resumed its execution."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)
    return worktree, prep, _native_engine(base_path, noop_probe)


async def test_restart_adoption_neither_captures_nor_releases_a_native_hold(
    git_sandbox_feature: tuple, noop_probe: RosterProbe
) -> None:
    """The native agent may still be running, so an empty tree at restart proves nothing."""
    worktree, prep, restarted = await _restarted_native(git_sandbox_feature, noop_probe)

    view = await restarted.begin_execution("demo", str(worktree), EXEC_ID)

    assert view.recovery_pending == [prep.attempt_uid]
    record = (await restarted._recovery.inventory())[prep.attempt_uid]
    assert record["state"] == "held" and not record["snapshot_digest"]


async def test_adopted_hold_with_deleted_empty_worktree_does_not_block_resume(
    git_sandbox_feature: tuple, noop_probe: RosterProbe
) -> None:
    worktree, prep, restarted = await _restarted_native(git_sandbox_feature, noop_probe)
    _git("worktree", "remove", "--force", prep.worktree_path, cwd=worktree)

    view = await restarted.begin_execution("demo", str(worktree), EXEC_ID)
    assert view.recovery_pending == [prep.attempt_uid]
    with pytest.raises(CoderFailure) as raised:
        await _read_pages(restarted, worktree, prep)

    assert raised.value.code == "recovery_scope_mismatch"
    assert (await restarted._recovery.inventory())[prep.attempt_uid]["state"] == "released"
    assert (await restarted.begin_execution("demo", str(worktree), EXEC_ID)).recovery_pending == []


async def test_adopted_hold_with_deleted_worktree_keeps_its_commits(
    git_sandbox_feature: tuple, noop_probe: RosterProbe
) -> None:
    worktree, prep, restarted = await _restarted_native(git_sandbox_feature, noop_probe)
    source = Path(prep.worktree_path)
    (source / "pkg/t1.py").write_text("# committed\n")
    _git("add", "pkg/t1.py", cwd=source)
    _git("commit", "-m", "work", cwd=source)
    _git("worktree", "remove", "--force", str(source), cwd=worktree)

    await restarted.begin_execution("demo", str(worktree), EXEC_ID)
    items, _last = await _read_pages(restarted, worktree, prep)

    assert {(item["path"], item["layer"]) for item in items} == {("pkg/t1.py", "committed")}


async def test_capture_refuses_a_worktree_on_another_branch(
    git_sandbox_feature: tuple, noop_probe: RosterProbe
) -> None:
    worktree, prep, restarted = await _restarted_native(git_sandbox_feature, noop_probe)
    source = Path(prep.worktree_path)
    (source / "pkg/t1.py").write_text("# elsewhere\n")
    _git("switch", "-c", "other-work", cwd=source)

    await restarted.begin_execution("demo", str(worktree), EXEC_ID)
    with pytest.raises(CoderFailure) as raised:
        await _read_pages(restarted, worktree, prep)

    assert raised.value.code == "recovery_capture_failed"
    assert "other-work" in raised.value.message
    assert (await restarted._recovery.inventory())[prep.attempt_uid]["state"] == "held"


async def test_return_to_review_refuses_a_damaged_snapshot(tmp_path: Path) -> None:
    uid = "d" * 32
    store, _res, _repo = await _released_handoff(tmp_path, uid, decision="adopt")
    attempt_dir = store._attempt_dir(uid)
    decision = (attempt_dir / "decision.json").read_bytes()
    snapshot_dir = store.snapshot_dir(uid, str(store.hold_record(uid)["snapshot_digest"]))
    blob = next(p for p in snapshot_dir.rglob("*") if p.is_file() and p.name != "manifest.json")
    blob.chmod(0o600)
    blob.write_bytes(b"damaged")

    with pytest.raises(RecoveryReviewError) as raised:
        await store.return_to_review(uid, OWNER, code="recovery_scope_mismatch", cause="drift")

    assert raised.value.code == "recovery_stale"
    assert (attempt_dir / "decision.json").read_bytes() == decision


async def test_cleanup_gate_serializes_with_resolution_and_purges_after_removal(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    items, last = await _read_all(store)
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    resolution = _resolution(items, last, decision="discard", paths=excluded)
    order: List[str] = []

    async def _resolve() -> None:
        await store.resolve(UID, OWNER, resolution, classify=_classify)
        order.append("resolved")

    async with store.retention_gate(OWNER) as inventory:
        assert inventory[UID]["state"] == "held"
        task = asyncio.create_task(_resolve())
        await asyncio.sleep(0.05)
        assert order == [], "resolution waits for the gate holder"
        order.append("gate-done")
    await task
    assert order == ["gate-done", "resolved"]

    snapshots = store._attempt_dir(UID) / "snapshots"
    assert snapshots.is_dir()
    assert await store.purge([UID]) == 1
    assert not snapshots.exists() and (store._attempt_dir(UID) / "audit.json").exists()
    assert await store.purge(["z" * 32]) == 0  # nothing to purge never errors


async def test_purge_refuses_a_hold_that_is_not_released(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    assert await store.purge([UID]) == 0
    assert store.snapshot_dir(UID, (await store.inventory())[UID]["snapshot_digest"]).is_dir()


async def test_metrics_count_each_unique_receipt_once(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    await store.annotate(UID, cause="implementation_defect", backend="mcp", model="nova")
    pending = await store.metrics()
    assert pending["pending"] == 1 and pending["by"] == [] and pending["unknown"] == 0
    items, last = await _read_all(store)
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    resolution = _resolution(items, last, decision="discard", paths=excluded)
    await store.resolve(UID, OWNER, resolution, classify=_classify)
    (store.root / ("u" * 32)).mkdir()
    data = await store.metrics()
    assert data["by"] == [
        {"cause": "implementation_defect", "decision": "discard", "backend": "mcp", "model": "nova", "count": 1}
    ]
    assert data["pending"] == 0 and data["unknown"] == 1 and data["feedback_eligible"] == 1
    await store.purge([UID])
    assert (await store.metrics())["by"] == data["by"], "counts are stable across the private-byte purge"


async def test_metrics_report_selected_excluded_and_failed_transfers(tmp_path: Path) -> None:
    repo, store = await _patch_attempt(tmp_path)
    await store.annotate(UID, cause="invalid_contract", backend="native", model="haiku")
    res = await _decide(store, {("a.txt", "staged")})
    for _ in range(2):  # a repeated identical resolution is a replay, never a second count
        replay, is_new = await store.resolve(UID, OWNER, res, classify=_classify)
        assert not is_new
    await store.transfer(UID, OWNER, res, base_cwd=str(repo), current_ref="HEAD")
    data = await store.metrics()
    assert data["by"][0]["count"] == 1
    assert data["selected"] == 1 and data["excluded"] >= 1 and data["failed_transfers"] == 0
    assert data["feedback_eligible"] == 0, "an invalid contract alone never justifies model feedback"
    assert data["by"][0]["cause"] == "invalid_contract" and data["by"][0]["decision"] == "reuse"


def _repo_root() -> Path:
    return next(p for p in Path(__file__).resolve().parents if (p / "sdd").is_dir() and (p / "packages").is_dir())


_WORKER_PAIRS = (
    (".claude/agents/sdd-worker.md", "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md"),
    (".codex/agents/sdd-worker.toml", "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml"),
)


@pytest.mark.parametrize("host_path,packaged_path", _WORKER_PAIRS)
def test_worker_recovery_guidance_parity(host_path: str, packaged_path: str) -> None:
    """Host and packaged worker prompts carry identical, recovery-first rejection guidance."""
    root = _repo_root()
    host = (root / host_path).read_text(encoding="utf-8")
    packaged = (root / packaged_path).read_text(encoding="utf-8")
    assert host == packaged
    assert "coder_recovery_report" in host
    assert "coder_resolve_recovery" in host


def test_claude_worker_allows_both_recovery_tools() -> None:
    """The Claude worker frontmatter permits both recovery MCP tools."""
    text = (_repo_root() / ".claude/agents/sdd-worker.md").read_text(encoding="utf-8")
    frontmatter = text.split("---", 2)[1]
    assert "mcp__parrot-sdd-coder__coder_recovery_report" in frontmatter
    assert "mcp__parrot-sdd-coder__coder_resolve_recovery" in frontmatter


async def test_tracked_credentials_never_enter_patches(tmp_path: Path) -> None:
    """Filter every tracked layer and both sides of a credential rename."""
    repo = _init_repo(tmp_path / "attempt")
    (repo / ".env").write_text("private-base")
    (repo / "credentials.json").write_text("private-rename")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    _git("mv", "credentials.json", "ordinary.txt", cwd=repo)
    (repo / ".env").write_text("private-commit")
    (repo / "ok.txt").write_text("authorized")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "update", cwd=repo)
    _git("mv", "ordinary.txt", "renamed.txt", cwd=repo)
    (repo / "renamed.txt").write_text("edited after rename")
    (repo / ".env").write_text("private-index")
    _git("add", ".env", cwd=repo)
    (repo / ".env").write_text("private-worktree")
    store = RecoveryStore(tmp_path / "durable")
    snap = await store.capture(attempt_uid=UID, task_id="T", branch="b", path=str(repo), base_ref=base, declared=[])
    assert not snap.complete
    assert {e.layer for e in snap.excluded if e.path == ".env"} == {"committed", "staged", "unstaged"}
    assert {"ordinary.txt", "credentials.json", "renamed.txt"} <= {e.path for e in snap.excluded}
    stored = b"".join(_tree_bytes(store.snapshot_dir(UID, snap.digest)).values())
    assert b"private-" not in stored and b"authorized" in stored


@pytest.mark.parametrize("decision", ["repair", "redispatch", "salvage", "discard", "adopt"])
async def test_resolution_replay_and_dispatch(git_sandbox_feature, noop_probe, decision: str) -> None:
    """A lost response must not trigger a second transfer or route to an unauthorized seat."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "declared_only" if decision == "adopt" else "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    items, last = await _read_pages(engine, worktree, task)
    args = ("demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid)
    selected = set() if decision == "discard" else {"pkg/t1.py"}
    extra = {"repair_unsuitable": "same seat cannot fix this"} if decision == "redispatch" else {}
    request = _decision(items, last, "request-123", selected).model_copy(update={"decision": decision, **extra})
    if decision != "adopt":
        with pytest.raises(CoderFailure) as partial:
            await engine.resolve_recovery(*args, request.model_copy(update={"decision": "adopt"}))
        assert partial.value.code == "recovery_review_required"
    replies = await asyncio.gather(engine.resolve_recovery(*args, request), engine.resolve_recovery(*args, request))
    result, duplicate = sorted(replies, key=lambda reply: reply["replayed"])
    assert not result["replayed"]
    assert duplicate == dict(result, replayed=True)
    with pytest.raises(CoderFailure) as foreign:
        await engine.resolve_recovery("demo", str(worktree), "TASK-0002", EXEC_ID, task.attempt_uid, request)
    assert foreign.value.code == "recovery_scope_mismatch"
    assert result["receipt"]["decision"] == decision
    await engine._recovery.purge([task.attempt_uid])
    assert await engine.resolve_recovery(*args, request) == dict(result, replayed=True)
    with pytest.raises(CoderFailure) as conflict:
        await engine.resolve_recovery(*args, request.model_copy(update={"reason": "changed reason"}))
    assert conflict.value.code == "recovery_conflict"
    if decision != "discard":
        builder.behaviour = {"nova": "verify_seed", "codex": "verify_seed"}
        job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
        retry = (await engine.wait(job.job_id, 10)).tasks[0]
        assert retry.outcome == "merged", retry.diagnostics
        assert builder.built == ["nova", "codex" if decision == "redispatch" else "nova"]
        assert engine._recovery.pending_seed(EXEC_ID, task.task_id, str(worktree)) is None


@pytest.mark.parametrize("decision", ["repair", "discard"])
async def test_native_repair_seeds_fresh_worktree(git_sandbox_feature, noop_probe, decision: str) -> None:
    """A native repair receives only the reviewed subset, in a different worktree."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="native", kind="native", model="haiku")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    args = ("demo", str(worktree), "TASK-0001", EXEC_ID)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native(*args)
    source = Path(prep.worktree_path)
    (source / "pkg/t1.py").write_text("# keep\n")
    (source / "notes.txt").write_text("omit")
    _git("add", "pkg/t1.py", "notes.txt", cwd=source)
    _git("commit", "-m", "out of scope", cwd=source)
    task = await engine.merge(*args)
    assert task.recovery_state == "captured"
    items, last = await _read_pages(engine, worktree, task)
    selected = {"pkg/t1.py"} if decision == "repair" else set()
    request = _decision(items, last, "native-repair", selected).model_copy(update={"decision": decision})
    engine._validation_reds[(EXEC_ID, task.task_id)] = (prep.branch, 1, "failed gate")
    await engine.resolve_recovery(*args, task.attempt_uid, request)
    repair = await engine.prepare_native(*args)
    target = Path(repair.worktree_path)
    assert target != source and repair.seat_label == prep.seat_label
    if decision == "discard":
        assert not (target / "pkg/t1.py").exists() and not (target / "notes.txt").exists()
        assert not repair.validation_verdict
        return
    assert (target / "pkg/t1.py").read_text() == "# keep\n"
    assert not (target / "notes.txt").exists()
    assert "read every page" in repair.validation_verdict


# --------------------------------------------------------------------------- one handoff per task (TASK-6594)


async def _captured_uid(tmp_path: Path, uid: str, *, task_id: str = "TASK-1", worktree: str = "") -> RecoveryStore:
    """Hold + capture one attempt under *uid*; meta carries the feature worktree like the engine records it."""
    repo = _init_repo(tmp_path / f"attempt-{uid[:4]}")
    (repo / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "f00.txt").write_text("print(0)\n")
    store = RecoveryStore(tmp_path / "durable")
    meta = {"feature_worktree": worktree} if worktree else {}
    await store.hold(uid, task_id=task_id, branch="b", path=str(repo), execution_id=OWNER, meta=meta)
    await store.capture(
        attempt_uid=uid, task_id=task_id, branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )
    return store


async def _read_all_uid(store: RecoveryStore, uid: str, owner: str = OWNER):
    items, cursor, last = [], None, {}
    while True:
        last = await store.report(uid, owner, cursor, classify=_classify)
        items += last["items"]
        cursor = last["cursor"]
        if cursor is None:
            return items, last


async def test_second_non_discard_handoff_for_task_is_refused(tmp_path: Path) -> None:
    """Two held attempts of task T: A repair (transfer verified), then B repair -> recovery_conflict naming A;
    B discard -> accepted; pending_seed(OWNER, "T", wt) returns A."""
    uid_a, uid_b = "a" * 32, "b" * 32
    worktree = str(tmp_path / "feature-wt")
    store = await _captured_uid(tmp_path, uid_a, task_id="T", worktree=worktree)
    repo_b = _init_repo(tmp_path / "attempt-bbbb")
    (repo_b / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=repo_b)
    _git("commit", "-m", "base", cwd=repo_b)
    base_b = _git("rev-parse", "HEAD", cwd=repo_b).strip()
    (repo_b / "f00.txt").write_text("print(0)\n")
    await store.hold(
        uid_b, task_id="T", branch="b2", path=str(repo_b), execution_id=OWNER, meta={"feature_worktree": worktree}
    )
    await store.capture(
        attempt_uid=uid_b, task_id="T", branch="b2", path=str(repo_b), base_ref=base_b, declared=[], execution_id=OWNER
    )

    # A: repair decision, then a verified transfer (the handoff is live and unspent).
    items_a, last_a = await _read_all_uid(store, uid_a)
    res_a = _resolution(items_a, last_a, request_id="req-a-repair", decision="repair")
    await store.resolve(uid_a, OWNER, res_a, classify=_classify)
    repo_a = tmp_path / "attempt-aaaa"
    transfer = await store.transfer(uid_a, OWNER, res_a, base_cwd=str(repo_a), current_ref="HEAD")
    assert transfer["state"] == "verified"

    # B: a second non-discard decision is refused, names A, and writes nothing.
    items_b, last_b = await _read_all_uid(store, uid_b)
    res_b = _resolution(items_b, last_b, request_id="req-b-repair", decision="repair")
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(uid_b, OWNER, res_b, classify=_classify)
    assert raised.value.code == "recovery_conflict"
    assert uid_a in str(raised.value)
    assert not (store._attempt_dir(uid_b) / "decision.json").exists()

    # B: a discard is accepted and releases the hold.
    excluded_b = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted")
        for i in items_b
    ]
    receipt_b, is_new_b = await store.resolve(
        uid_b,
        OWNER,
        _resolution(items_b, last_b, request_id="req-b-discard", decision="discard", paths=excluded_b),
        classify=_classify,
    )
    assert is_new_b and receipt_b.state == "resolved"
    assert uid_b not in await store.pending_attempts()

    # The seed for the next attempt of T is A's verified handoff.
    seed = store.pending_seed(OWNER, "T", worktree)
    assert seed is not None and seed["uid"] == uid_a and seed["decision"] == "repair"


# --------------------------------------------------------------------------- AC5 decision rules (TASK-6595)


async def test_redispatch_requires_repair_unsuitable(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    items, last = await _read_all(store)
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(UID, OWNER, _resolution(items, last, decision="redispatch"), classify=_classify)
    assert raised.value.code == "recovery_review_required"
    assert not (store._attempt_dir(UID) / "decision.json").exists()


async def test_salvage_requires_remaining_work(tmp_path: Path) -> None:
    store = await _captured(tmp_path)
    items, last = await _read_all(store)
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(
            UID, OWNER, _resolution(items, last, decision="salvage", remaining_work=""), classify=_classify
        )
    assert raised.value.code == "recovery_review_required"
    assert not (store._attempt_dir(UID) / "decision.json").exists()


def test_pre_change_payload_replays_unchanged() -> None:
    """A RecoveryResolution built without the new fields hashes to the digest dev computed and replays its receipt."""
    res = RecoveryResolution(
        report_ref="a" * 64,
        snapshot_digest="b" * 64,
        revision=1,
        request_id="req-00000001",
        decision="discard",
        reason="not wanted",
        review_evidence="read every page",
        paths=[RecoveryPathDisposition(path="f.py", layer="untracked", action="exclude", reason="not wanted")],
    )
    payload = recovery_mod._resolution_payload(res)
    assert "repair_unsuitable" not in payload and "remaining_work" not in payload
    digest = hashlib.sha256(recovery_mod._canonical(payload)).hexdigest()
    legacy = res.model_dump(mode="json")
    legacy.pop("repair_unsuitable")
    legacy.pop("remaining_work")
    assert digest == hashlib.sha256(recovery_mod._canonical(legacy)).hexdigest()


async def test_reviewed_route_unavailable_is_refused_at_decision(git_sandbox_feature, noop_probe) -> None:
    """redispatch with a one-seat pool: no other seat can run it -> recovery_route_unavailable, no decision.json."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="a", backend="nova", model="model-a")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
        dispatcher_builder=_CountingBuilder({"nova": "leave_then_fail"}),
    )
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured"
    items, last = await _read_pages(engine, worktree, task)
    request = _decision(items, last, "req-route-0001", {"pkg/t1.py"}).model_copy(
        update={"decision": "redispatch", "repair_unsuitable": "same seat cannot fix this"}
    )
    with pytest.raises(CoderFailure) as raised:
        await engine.resolve_recovery("demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid, request)
    assert raised.value.code == "recovery_route_unavailable"
    assert not (engine._recovery._attempt_dir(task.attempt_uid) / "decision.json").exists()


async def test_reviewed_decision_refused_when_budget_spent(git_sandbox_feature, noop_probe) -> None:
    """Every attempt slot taken -> a non-discard decision is recovery_budget_exhausted; discard still accepted."""
    worktree, feature_branch, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, _CountingBuilder({"nova": "leave_then_fail"}), noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured"
    exec_hex = EXEC_ID.replace("-", "")
    for n in range(2, 21):  # attempt 1 is already held by the failed attempt
        _git("branch", f"{feature_branch}--TASK-0001-a{n}-{exec_hex}", cwd=worktree)
    items, last = await _read_pages(engine, worktree, task)
    request = _decision(items, last, "req-budget-001", {"pkg/t1.py"}).model_copy(update={"decision": "salvage"})
    with pytest.raises(CoderFailure) as raised:
        await engine.resolve_recovery("demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid, request)
    assert raised.value.code == "recovery_budget_exhausted"
    assert not (engine._recovery._attempt_dir(task.attempt_uid) / "decision.json").exists()
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    discard = _decision(items, last, "req-budget-002", set()).model_copy(
        update={"decision": "discard", "paths": excluded}
    )
    out = await engine.resolve_recovery("demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid, discard)
    assert out["receipt"]["decision"] == "discard"


async def test_pending_recovery_error_lists_every_attempt(git_sandbox_feature, noop_probe) -> None:
    """Two pending holds for T -> one CoderFailure recovery_review_required, details['attempt_uids'] == sorted both."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, _CountingBuilder(), noop_probe)
    uid_a, uid_b = "a" * 32, "b" * 32
    for uid in (uid_b, uid_a):  # register out of order: the error must sort them
        await engine._recovery.hold(
            uid,
            task_id="TASK-0001",
            branch=f"br-{uid[:2]}",
            path=str(worktree),
            execution_id=EXEC_ID,
            meta={"feature_worktree": str(worktree)},
        )
        engine._recovery._held[uid]["snapshot_digest"] = "d" * 64
    with pytest.raises(CoderFailure) as raised:
        await engine._require_no_pending_recovery("TASK-0001")
    assert raised.value.code == "recovery_review_required"
    assert raised.value.details["attempt_uids"] == sorted([uid_a, uid_b])
    assert raised.value.details["attempt_uid"] == sorted([uid_a, uid_b])[0]
    assert uid_a in raised.value.message and uid_b in raised.value.message
    await engine._require_no_pending_recovery("TASK-0002")  # a different task is unaffected


async def test_recovery_held_diagnostic_names_sibling_attempts(git_sandbox_feature, noop_probe, monkeypatch) -> None:
    """A task whose same-seat repair is red again -> the recovery_held line names both attempt uids."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "ok"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)

    from parrot.flows.dev_loop.test_scope.datatypes import ValidationVerdict

    gate_calls = 0

    async def _red_gate(self, ctx, task, **kwargs):
        nonlocal gate_calls
        gate_calls += 1
        return ValidationVerdict(
            schema=1, status="failed", tier="task", runners=(), failures=(), notes=(f"red gate {gate_calls}",)
        )

    monkeypatch.setattr(SddCoderEngine, "_task_tier_gate", _red_gate)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.outcome == "validation_failed" and task.recovery_state == "captured"
    assert "recovery_held: attempt " in task.diagnostics
    uids = sorted(a.attempt_uid for a in task.attempts)
    assert len(uids) == 2, "the red first attempt plus its same-seat repair"
    # The line names the retained attempt in its prefix and the sibling pending attempt in the suffix.
    assert f"recovery_held: attempt {task.attempt_uid}" in task.diagnostics
    sibling = next(u for u in uids if u != task.attempt_uid)
    assert f"also pending review for TASK-0001: {sibling}" in task.diagnostics
    assert "at most one may hand off work" in task.diagnostics


# --------------------------------------------------------------------------- metrics + feedback gate (TASK-6596)


def _feedback(**overrides: object) -> CoderFeedback:
    """Build a confirmed defect with a reusable regression check (mirrors test_feedback.feedback)."""
    data = dict(
        task_id="TASK-0001",
        attempt_uid="attempt-1",
        backend="native",
        model="haiku",
        source="code_review",
        pattern="fail-open-authorization",
        files=["pkg/t1.py"],
        defect="Exception handler allowed access when authorization failed.",
        evidence="commit abc123, pkg/t1.py:authorize; failing exception-path test.",
        correction="Reject the operation when authorization cannot be verified.",
        verification="pytest test_auth.py::test_lookup_failure_denies: passed after fix.",
    )
    data.update(overrides)
    return CoderFeedback(**data)


def _native_engine(base_path: Path, noop_probe) -> SddCoderEngine:
    return SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="native", kind="native", model="haiku")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )


async def test_delivery_report_exposes_recovery_metrics(git_sandbox_feature, noop_probe, monkeypatch) -> None:
    """recovery_metrics has every metrics() key and feedback_eligible == 0; metrics() raising -> {"status": "unknown"}."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)

    report = await engine.delivery_report("demo", str(worktree), "TASK-0001", EXEC_ID)

    metrics = report["recovery_metrics"]
    for key in ("pending", "unknown", "selected", "excluded", "failed_transfers", "by", "feedback_eligible"):
        assert key in metrics, key
    # The held attempt has no cause, so it is pending and never feedback-eligible.
    assert metrics["feedback_eligible"] == 0
    assert metrics["pending"] >= 1

    async def _boom():
        raise OSError("metrics store unreadable")

    monkeypatch.setattr(engine._recovery, "metrics", _boom)
    degraded = await engine.delivery_report("demo", str(worktree), "TASK-0001", EXEC_ID)
    assert degraded["recovery_metrics"] == {"status": "unknown"}


async def test_feedback_refused_for_non_defect_recovery_cause(git_sandbox_feature, noop_probe) -> None:
    """Hold cause infrastructure -> feedback_ineligible; implementation_defect -> recorded; no hold -> recorded."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _native_engine(base_path, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001", EXEC_ID)

    # A non-defect recovery cause refuses the feedback and writes nothing.
    await engine._recovery.annotate(prep.attempt_uid, cause="infrastructure")
    with pytest.raises(CoderFailure) as raised:
        await engine.record_feedback(
            "demo", str(worktree), _feedback(attempt_uid=prep.attempt_uid, backend="native", model=prep.model)
        )
    assert raised.value.code == "feedback_ineligible"
    assert raised.value.details["attempt_uid"] == prep.attempt_uid
    assert raised.value.details["cause"] == "infrastructure"

    # A verified implementation defect is still recorded.
    await engine._recovery.annotate(prep.attempt_uid, cause="implementation_defect")
    receipt = await engine.record_feedback(
        "demo", str(worktree), _feedback(attempt_uid=prep.attempt_uid, backend="native", model=prep.model)
    )
    assert receipt.feedback_id.startswith("coder-feedback:")

    # No hold at all: today's behaviour (recorded).
    no_hold_uid = "f" * 32
    engine._feedback_sources[no_hold_uid] = engine._feedback_sources[prep.attempt_uid]
    receipt2 = await engine.record_feedback(
        "demo", str(worktree), _feedback(attempt_uid=no_hold_uid, backend="native", model=prep.model)
    )
    assert receipt2.feedback_id.startswith("coder-feedback:")


async def test_hold_cause_reads_memory_then_durable_hold(tmp_path) -> None:
    """None without hold or cause; the annotated cause from memory and from hold.json after a restart."""
    uid = "c" * 32
    store = RecoveryStore(tmp_path / "durable")

    # No hold at all.
    assert store.hold_cause(uid) is None

    repo = _init_repo(tmp_path / "attempt-cccc")
    (repo / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    await store.hold(uid, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)

    # A hold without a cause.
    assert store.hold_cause(uid) is None

    # The annotated cause is read from the in-memory hold.
    await store.annotate(uid, cause="infrastructure")
    assert store.hold_cause(uid) == "infrastructure"

    # After a restart (empty memory) the cause is read back from hold.json.
    restarted = RecoveryStore(tmp_path / "durable")
    assert restarted.hold_cause(uid) == "infrastructure"


# --------------------------------------------------------------------------- recovery hardening (TASK-6597)


def test_unsafe_reason_rejects_pathspec_magic() -> None:
    """ ":!x", ":(exclude)x" and ":x" are refused; "a:b" is allowed. Fails on dev."""
    for rel in (":!x", ":(exclude)x", ":x"):
        assert RecoveryStore._unsafe_reason(rel) == "reserved or pattern path"
    assert RecoveryStore._unsafe_reason("a:b") == ""


async def test_quoted_non_ascii_path_transfers(tmp_path: Path) -> None:
    """core.quotePath true: staged "é.txt" and unstaged "a b.txt" preview by real name and transfer. Fails on dev."""
    repo = _init_repo(tmp_path / "attempt")
    (repo / "é.txt").write_text("base\n")
    (repo / "a b.txt").write_text("base\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "é.txt").write_text("staged\n")
    _git("add", "é.txt", cwd=repo)
    (repo / "a b.txt").write_text("unstaged\n")
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    await store.capture(
        attempt_uid=UID, task_id="TASK-1", branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )

    items, _last = await _read_all(store)
    previewed = {(i["path"], i["layer"]) for i in items}
    assert ("é.txt", "staged") in previewed
    assert ("a b.txt", "unstaged") in previewed

    res = await _decide(store, {("é.txt", "staged"), ("a b.txt", "unstaged")})
    transfer = await store.transfer(UID, OWNER, res, base_cwd=str(repo), current_ref="HEAD")
    assert _tree_bytes(Path(transfer["candidate_dir"])) == {"é.txt": b"staged\n", "a b.txt": b"unstaged\n"}


async def test_materialize_bad_base_ref_is_refused(tmp_path: Path) -> None:
    """Staged new file, base_ref "0" * 40: recovery_stale, nothing written; the real base writes it. Fails on dev."""
    repo = _init_repo(tmp_path / "attempt")
    (repo / "seed.txt").write_text("seed\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "new.txt").write_text("created\n")
    _git("add", "new.txt", cwd=repo)
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    snapshot = await store.capture(
        attempt_uid=UID, task_id="TASK-1", branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )
    directory = store.snapshot_dir(UID, snapshot.digest)
    cand = tmp_path / "candidate"

    bad = snapshot.model_copy(update={"base_ref": "0" * 40})
    with pytest.raises(RecoveryReviewError) as refused:
        await store._materialize(bad, directory, cand, "staged", "new.txt", str(repo))
    assert refused.value.code == "recovery_stale"
    assert list(cand.iterdir()) == []

    await store._materialize(snapshot, directory, cand, "staged", "new.txt", str(repo))
    assert (cand / "new.txt").read_text() == "created\n"


async def test_outside_symlink_never_materialized_outside_candidate(tmp_path: Path) -> None:
    """Reusing an outside-root symlink is refused, outside dir unchanged; excluding it transfers the file. Green on dev."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside\n")
    before = _tree_bytes(outside)
    repo = _init_repo(tmp_path / "attempt")
    (repo / "keep.txt").write_text("base\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "keep.txt").write_text("changed\n")
    os.symlink(outside, repo / "link", target_is_directory=True)
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    snapshot = await store.capture(
        attempt_uid=UID, task_id="TASK-1", branch="b", path=str(repo), base_ref=base, declared=[], execution_id=OWNER
    )
    assert any(b.kind == "symlink" and b.path == "link" for b in snapshot.blobs)

    items, last = await _read_all(store)
    assert next(i for i in items if i["path"] == "link")["unavailable_reason"] == "symlink"
    link_only = _resolution(
        items,
        last,
        request_id="req-symlink-1",
        paths=[
            RecoveryPathDisposition(
                path=i["path"],
                layer=i["layer"],
                action="reuse" if i["path"] == "link" else "exclude",
                reason="reviewed",
            )
            for i in items
        ],
    )
    await store.resolve(UID, OWNER, link_only, classify=_classify)
    with pytest.raises(RecoveryReviewError) as refused:
        await store.transfer(UID, OWNER, link_only, base_cwd=str(repo), current_ref="HEAD")
    assert refused.value.code == "recovery_scope_mismatch", refused.value.message
    assert _tree_bytes(outside) == before
    assert not list(store._attempt_dir(UID).glob("candidate-*"))

    # Excluding the symlink transfers the regular file and still leaves the outside directory untouched.
    items, last = await _read_all(store)
    selected = _resolution(
        items,
        last,
        request_id="req-symlink-2",
        paths=[
            RecoveryPathDisposition(
                path=i["path"],
                layer=i["layer"],
                action="exclude" if i["path"] == "link" else "reuse",
                reason="reviewed",
            )
            for i in items
        ],
    )
    await store.resolve(UID, OWNER, selected, classify=_classify)
    transfer = await store.transfer(UID, OWNER, selected, base_cwd=str(repo), current_ref="HEAD")
    assert _tree_bytes(Path(transfer["candidate_dir"])) == {"keep.txt": b"changed\n"}
    assert _tree_bytes(outside) == before


async def test_literal_pathspecs_scoped_to_seat_paths(tmp_path: Path, monkeypatch) -> None:
    """Spy _git_bytes: ls-files --ignored / diff --name-only carry GIT_LITERAL_PATHSPECS; filter diffs do not. Fails on dev."""
    calls = []
    real = recovery_mod._git_bytes

    async def _spy(args, cwd, *, cap=recovery_mod.MAX_BLOB_BYTES, env_extra=None):
        calls.append((list(args), dict(env_extra) if env_extra else None))
        return await real(args, cwd, cap=cap, env_extra=env_extra)

    monkeypatch.setattr(recovery_mod, "_git_bytes", _spy)

    # Capture: declared ignored paths use literal pathspecs, credential filters keep their magic.
    repo = _init_repo(tmp_path / "attempt")
    (repo / ".gitignore").write_text("out/\n")
    (repo / ".env").write_text("private-base")
    (repo / "a.txt").write_text("base\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "base", cwd=repo)
    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / ".env").write_text("private-change")
    (repo / "a.txt").write_text("staged\n")
    _git("add", "a.txt", cwd=repo)
    (repo / "out").mkdir()
    (repo / "out" / "ignored.txt").write_text("ignored\n")
    store = RecoveryStore(tmp_path / "durable")
    await store.hold(UID, task_id="TASK-1", branch="b", path=str(repo), execution_id=OWNER)
    await store.capture(
        attempt_uid=UID,
        task_id="TASK-1",
        branch="b",
        path=str(repo),
        base_ref=base,
        declared=["out/ignored.txt"],
        execution_id=OWNER,
    )
    literal = [args for args, env in calls if env == {"GIT_LITERAL_PATHSPECS": "1"}]
    assert any("--ignored" in args for args in literal)
    filter_calls = [(args, env) for args, env in calls if any(a.startswith(":(top,exclude,literal)") for a in args)]
    assert filter_calls, "capture must still use its magic credential filters"
    assert all(env is None for _args, env in filter_calls)

    # Transfer + seed: the two base-drift diffs are literal too; merge-base is untouched.
    calls.clear()
    clean_repo, clean_store = await _patch_attempt(tmp_path / "clean")
    res = await _decide(clean_store, {("a.txt", "staged")})
    transfer = await clean_store.transfer(UID, OWNER, res, base_cwd=str(clean_repo), current_ref="HEAD")
    dest = tmp_path / "dest"
    _git("worktree", "add", str(dest), "-b", "seeded", cwd=clean_repo)
    await clean_store.seed_attempt({"uid": UID, "transfer": transfer, "brief": "b"}, str(dest), "s" * 32)
    assert (dest / "a.txt").read_text() == "one\nTWO\n"

    name_only = [(args, env) for args, env in calls if "--name-only" in args]
    assert len(name_only) >= 2
    assert all(env == {"GIT_LITERAL_PATHSPECS": "1"} for _args, env in name_only)
    merge_base = [(args, env) for args, env in calls if "merge-base" in args]
    assert merge_base and all(env is None for _args, env in merge_base)


# --------------------------------------------------------------------------- reviewed route dispatchability (FEAT-1055)


async def _suspend_seat(engine: SddCoderEngine, label: str, task_id: str) -> None:
    """Suspend *label*'s model in EXEC_ID's pool for the rest of the execution (FEAT-1055 tests)."""
    pool = engine._executions[EXEC_ID]  # noqa: SLF001
    seat = next(s for s in pool.seats if s.label == label)
    key = ModelKey(backend=seat.backend, model=seat.model)
    now = datetime.now(timezone.utc)
    record = SuspensionRecord(
        execution_id=EXEC_ID,
        feature_id=pool.feature_id,
        task_id=task_id,
        attempt_uid="s" * 32,
        source="engine",
        seat_label=label,
        backend=seat.backend,
        configured_model=seat.model,
        blocked_keys=[key],
        reason="dispatch_error",
        occurred_at=now,
        expires_at=now + timedelta(hours=1),
        duration_s=0.0,
        explanation="FEAT-1055 test suspension",
    )
    await pool.suspend(record)


async def test_reviewed_repair_refused_when_its_seat_is_suspended(git_sandbox_feature, noop_probe) -> None:
    """FEAT-1055 AC3: a repair whose only seat is suspended is refused at decision time, before any receipt."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured" and task.attempt_uid
    seat = task.attempts[-1].seat_label

    await _suspend_seat(engine, seat, task.task_id)
    items, last = await _read_pages(engine, worktree, task)
    request = _decision(items, last, "req-susp-000001", {"pkg/t1.py"}).model_copy(update={"decision": "repair"})
    with pytest.raises(CoderFailure) as raised:
        await engine.resolve_recovery("demo", str(worktree), task.task_id, EXEC_ID, task.attempt_uid, request)
    assert raised.value.code == "recovery_route_unavailable"
    attempt_dir = engine._recovery._attempt_dir(task.attempt_uid)  # noqa: SLF001
    assert not (attempt_dir / "decision.json").exists(), "a refused route must never write a receipt"


# --------------------------------------------------------------------------- return to review (TASK-6663, FEAT-1055 M2)


async def _released_handoff(
    tmp_path: Path, uid: str, *, task_id: str = "T", worktree: str = "", decision: str = "repair"
) -> tuple:
    """Resolve and transfer a captured attempt, so the reviewed handoff is released and unspent."""
    store = await _captured_uid(tmp_path, uid, task_id=task_id, worktree=worktree)
    items, last = await _read_all_uid(store, uid)
    res = _resolution(items, last, request_id=f"req-{uid[:4]}-{decision}", decision=decision)
    await store.resolve(uid, OWNER, res, classify=_classify)
    repo = tmp_path / f"attempt-{uid[:4]}"
    transfer = await store.transfer(uid, OWNER, res, base_cwd=str(repo), current_ref="HEAD")
    assert transfer["state"] == "verified"
    assert store.hold_record(uid)["state"] == "released"
    return store, res, repo


async def test_return_to_review_reopens_an_unspent_handoff(tmp_path: Path) -> None:
    """FEAT-1055 M2: a released, unspent repair handoff is re-held, its receipt voided, and can be decided again."""
    uid = "d" * 32
    worktree = str(tmp_path / "feature-wt")
    store, res, _repo = await _released_handoff(tmp_path, uid, task_id="T", worktree=worktree)
    attempt_dir = store._attempt_dir(uid)
    before = store.hold_record(uid)
    payload_digest = hashlib.sha256(recovery_mod._canonical(recovery_mod._resolution_payload(res))).hexdigest()

    record = await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="seat suspended")

    assert record["state"] == "held"
    assert record["revision"] == int(before.get("revision", 1)) + 1
    assert record["returned_digest"] == payload_digest
    assert store.hold_record(uid) == record and store.is_held(uid)
    assert not (attempt_dir / "decision.json").exists()
    assert not (attempt_dir / "review.json").exists()
    returned = json.loads((attempt_dir / f"returned-{payload_digest}.json").read_text("utf-8"))
    assert returned["code"] == "recovery_route_unavailable" and returned["cause"] == "seat suspended"
    assert returned["receipt"]["payload_digest"] == payload_digest and returned["returned_at"]
    transfer = json.loads((attempt_dir / "transfer.json").read_text("utf-8"))
    assert transfer["state"] == "returned" and transfer["request_id"] == res.request_id
    # The candidate directory and the private review evidence stay.
    assert list(attempt_dir.glob("candidate-*")) and (attempt_dir / f"review-{payload_digest}.json").exists()
    assert uid in await store.pending_attempts()
    assert store.pending_seed(OWNER, "T", worktree) is None

    # Replaying the old resolution fails: the revision moved.
    with pytest.raises(RecoveryReviewError) as raised:
        await store.resolve(uid, OWNER, res, classify=_classify)
    assert raised.value.code == "recovery_stale"

    # A full report at the new revision plus a discard is accepted and releases the hold.
    items, last = await _read_all_uid(store, uid)
    assert last["revision"] == record["revision"]
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    receipt, is_new = await store.resolve(
        uid,
        OWNER,
        _resolution(items, last, request_id="req-dddd-discard", decision="discard", paths=excluded),
        classify=_classify,
    )
    assert is_new and receipt.decision == "discard"
    assert store.hold_record(uid)["state"] == "released" and not store.is_held(uid)


async def test_return_to_review_refuses_spent_foreign_or_routeless_handoffs(tmp_path: Path) -> None:
    """Seeded -> recovery_conflict; discard/adopt/salvage routeless -> conflict; FOREIGN -> scope mismatch;
    snapshots/ removed -> recovery_stale; hold.json and decision.json bytes unchanged after each refusal."""
    uid = "e" * 32
    store, res, _repo = await _released_handoff(tmp_path, uid)
    attempt_dir = store._attempt_dir(uid)
    hold_bytes = (attempt_dir / "hold.json").read_bytes()
    decision_bytes = (attempt_dir / "decision.json").read_bytes()

    def _unchanged() -> None:
        assert (attempt_dir / "hold.json").read_bytes() == hold_bytes
        assert (attempt_dir / "decision.json").read_bytes() == decision_bytes

    # A foreign execution is refused before anything else.
    with pytest.raises(RecoveryReviewError) as raised:
        await store.return_to_review(uid, FOREIGN, code="recovery_route_unavailable", cause="foreign")
    assert raised.value.code == "recovery_scope_mismatch"
    _unchanged()

    # A seeded handoff is spent.
    (attempt_dir / "seeded.json").write_text("{}")
    with pytest.raises(RecoveryReviewError) as raised:
        await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="spent")
    assert raised.value.code == "recovery_conflict"
    _unchanged()
    (attempt_dir / "seeded.json").unlink()

    # A discard receipt carries no route.
    payload_digest = hashlib.sha256(recovery_mod._canonical(recovery_mod._resolution_payload(res))).hexdigest()
    stored = json.loads((attempt_dir / "decision.json").read_text("utf-8"))
    (attempt_dir / "decision.json").write_text(json.dumps(dict(stored, decision="discard")))
    with pytest.raises(RecoveryReviewError) as raised:
        await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="no route")
    assert raised.value.code == "recovery_conflict"
    (attempt_dir / "decision.json").write_bytes(decision_bytes)

    # Adopt and salvage carry no seat route; only verified contract drift may return them.
    for decision in ("adopt", "salvage"):
        (attempt_dir / "decision.json").write_text(json.dumps(dict(stored, decision=decision)))
        with pytest.raises(RecoveryReviewError) as raised:
            await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="no route")
        assert raised.value.code == "recovery_conflict"
        assert (attempt_dir / "hold.json").read_bytes() == hold_bytes
    (attempt_dir / "decision.json").write_bytes(decision_bytes)
    _unchanged()

    # The reviewed snapshot is gone.
    snapshot_dir = store.snapshot_dir(uid, str(store.hold_record(uid)["snapshot_digest"]))
    moved = snapshot_dir.rename(tmp_path / "snapshots-aside")
    with pytest.raises(RecoveryReviewError) as raised:
        await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="gone")
    assert raised.value.code == "recovery_stale"
    _unchanged()
    moved.rename(snapshot_dir)
    assert (attempt_dir / f"review-{payload_digest}.json").exists()


@pytest.mark.parametrize("decision", ["adopt", "salvage"])
async def test_contract_drift_returns_unspent_adopt_or_salvage(tmp_path: Path, decision: str) -> None:
    """Contract drift alone re-holds adopt/salvage, retaining evidence and making the old request stale."""
    uid = ("a" if decision == "adopt" else "s") * 32
    store, res, _repo = await _released_handoff(tmp_path, uid, decision=decision)
    attempt_dir = store._attempt_dir(uid)
    before = store.hold_record(uid)
    hold_bytes = (attempt_dir / "hold.json").read_bytes()
    decision_bytes = (attempt_dir / "decision.json").read_bytes()
    snapshot_dir = store.snapshot_dir(uid, str(before["snapshot_digest"]))

    async def _refused(owner: str, code: str, expected: str) -> None:
        with pytest.raises(RecoveryReviewError) as raised:
            await store.return_to_review(uid, owner, code=code, cause="refused")
        assert raised.value.code == expected
        assert (attempt_dir / "hold.json").read_bytes() == hold_bytes
        assert (attempt_dir / "decision.json").read_bytes() == decision_bytes

    await _refused(FOREIGN, "recovery_scope_mismatch", "recovery_scope_mismatch")
    await _refused(OWNER, "recovery_route_unavailable", "recovery_conflict")
    (attempt_dir / "seeded.json").write_text("{}")
    await _refused(OWNER, "recovery_scope_mismatch", "recovery_conflict")
    (attempt_dir / "seeded.json").unlink()
    moved = snapshot_dir.rename(tmp_path / f"{decision}-snapshot-aside")
    await _refused(OWNER, "recovery_scope_mismatch", "recovery_stale")
    moved.rename(snapshot_dir)

    record = await store.return_to_review(
        uid, OWNER, code="recovery_scope_mismatch", cause="candidate no longer matches the task contract"
    )
    assert store.root is not None
    restarted = RecoveryStore(store.root.parent)
    replay = await restarted.return_to_review(
        uid, OWNER, code="recovery_scope_mismatch", cause="candidate no longer matches the task contract"
    )

    assert replay == record
    assert record["state"] == "held" and record["revision"] == int(before.get("revision", 1)) + 1
    assert record["branch"] == before["branch"] and snapshot_dir.is_dir()
    assert not (attempt_dir / "decision.json").exists()
    with pytest.raises(RecoveryReviewError) as stale:
        await restarted.resolve(uid, OWNER, res, classify=_classify)
    assert stale.value.code == "recovery_stale"


async def test_return_to_review_is_idempotent(tmp_path: Path) -> None:
    """Two calls return the same record; the revision moves once."""
    uid = "f" * 32
    store, _res, _repo = await _released_handoff(tmp_path, uid)

    first = await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="seat suspended")
    second = await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="seat suspended")

    assert second == first
    assert second["revision"] == first["revision"]
    assert store.hold_record(uid)["revision"] == first["revision"]


@pytest.mark.parametrize("decision", ["repair", "adopt", "salvage"])
async def test_interrupted_return_is_completed_by_the_next_resolution(tmp_path: Path, decision: str) -> None:
    """Simulate step 1 only (re-held hold with returned_digest; decision.json kept); a full report + a new discard
    decision is accepted (not recovery_conflict), and review.json survives the void."""
    uid = "1" * 32
    store, res, _repo = await _released_handoff(tmp_path, uid, decision=decision)
    attempt_dir = store._attempt_dir(uid)
    hold = store.hold_record(uid)
    payload_digest = hashlib.sha256(recovery_mod._canonical(recovery_mod._resolution_payload(res))).hexdigest()

    # Step 1 of the return only: the process dies before voiding the receipt.
    record = dict(hold, state="held", revision=int(hold.get("revision", 1)) + 1, returned_digest=payload_digest)
    store._write_hold_sync(uid, record)
    store._held[uid] = record
    assert (attempt_dir / "decision.json").exists()

    # The reviewer reads the full report at the new revision, then decides discard.
    items, last = await _read_all_uid(store, uid)
    assert last["revision"] == record["revision"]
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    receipt, is_new = await store.resolve(
        uid,
        OWNER,
        _resolution(items, last, request_id="req-1111-discard", decision="discard", paths=excluded),
        classify=_classify,
    )
    assert is_new and receipt.decision == "discard"
    stored = json.loads((attempt_dir / "decision.json").read_text("utf-8"))
    assert stored["decision"] == "discard" and stored["payload_digest"] != payload_digest
    assert (attempt_dir / "review.json").exists(), "the void never deletes the reviewer's fresh report"
    assert store.hold_record(uid)["state"] == "released"


async def test_unspent_handoff_branches(tmp_path: Path) -> None:
    """Lists a released, unseeded repair handoff's branch; omits discard, seeded and held attempts."""
    uid_repair, uid_discard, uid_seeded, uid_held = "2" * 32, "3" * 32, "4" * 32, "5" * 32
    store, _res, _repo = await _released_handoff(tmp_path, uid_repair, task_id="T-repair")
    await store.annotate(uid_repair, branch="br-repair")

    # A released discard handoff is not kept.
    store = await _captured_uid(tmp_path, uid_discard, task_id="T-discard")
    items, last = await _read_all_uid(store, uid_discard)
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="not wanted") for i in items
    ]
    await store.resolve(
        uid_discard,
        OWNER,
        _resolution(items, last, request_id="req-3333-discard", decision="discard", paths=excluded),
        classify=_classify,
    )
    await store.annotate(uid_discard, branch="br-discard")

    # A seeded repair handoff is spent.
    store, _res2, _repo2 = await _released_handoff(tmp_path, uid_seeded, task_id="T-seeded")
    (store._attempt_dir(uid_seeded) / "seeded.json").write_text("{}")
    await store.annotate(uid_seeded, branch="br-seeded")

    # A held attempt is not listed (it is not a released handoff).
    store = await _captured_uid(tmp_path, uid_held, task_id="T-held")
    await store.annotate(uid_held, branch="br-held")

    inventory = await store.inventory()
    assert store.unspent_handoff_branches(inventory) == {"br-repair"}


# --------------------------------------------------------------------------- dispatch returns a handoff to review (TASK-6664, FEAT-1055)


async def test_undispatchable_recorded_repair_returns_to_review(git_sandbox_feature, noop_probe) -> None:
    """FEAT-1055: hold -> repair recorded and transferred -> its seat suspended -> returned to review -> redispatch merges."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured" and task.attempt_uid
    assert task.attempts[-1].seat_label == "a"

    # Record a repair and verify its transfer; the handoff is live and unspent.
    items, last = await _read_pages(engine, worktree, task)
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _decision(items, last, "req-ret-000001", {"pkg/t1.py"}).model_copy(update={"decision": "repair"}),
    )
    assert out["transfer"]["state"] == "verified"
    assert task.attempt_uid not in engine._recovery_meta, "_resolve_owned pops the meta after the decision"

    # Its only route (seat "a") becomes undispatchable AFTER the decision.
    await _suspend_seat(engine, "a", task.task_id)
    await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    with pytest.raises(CoderFailure) as raised:
        await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    assert raised.value.code == "recovery_review_required"
    assert raised.value.details["attempt_uids"] == [task.attempt_uid]
    assert "coder_recovery_report" in str(raised.value) and "coder_resolve_recovery" in str(raised.value)
    assert engine._recovery_meta[task.attempt_uid]["task_file"] == "sdd/tasks/active/TASK-0001-demo.md"

    # The attempt is back in review at a bumped revision; a redispatch is recorded and merges on seat "b".
    items, last = await _read_pages(engine, worktree, task)
    assert last["revision"] == 2  # capture (1) -> return (2); the transfer never bumps the revision
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _decision(items, last, "req-ret-000002", {"pkg/t1.py"}).model_copy(
            update={"decision": "redispatch", "repair_unsuitable": "seat a is suspended"}
        ),
    )
    assert out["transfer"]["state"] == "verified"
    builder.behaviour = {"codex": "verify_seed"}
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    retry = (await engine.wait(job.job_id, 10)).tasks[0]
    assert retry.outcome == "merged", retry.diagnostics
    assert retry.attempts[-1].seat_label == "b"
    assert engine._recovery.pending_seed(EXEC_ID, task.task_id, str(worktree)) is None


async def test_return_falls_back_to_route_unavailable_without_snapshot(git_sandbox_feature, noop_probe) -> None:
    """Same as above, but snapshots/ of the attempt is deleted before dispatch -> recovery_route_unavailable whose
    message names coder_end_execution; the decision is unchanged (no hold.json state change)."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    items, last = await _read_pages(engine, worktree, task)
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _decision(items, last, "req-ret-000003", {"pkg/t1.py"}).model_copy(update={"decision": "repair"}),
    )
    assert out["transfer"]["state"] == "verified"

    attempt_dir = engine._recovery._attempt_dir(task.attempt_uid)  # noqa: SLF001
    hold_bytes = (attempt_dir / "hold.json").read_bytes()
    decision_bytes = (attempt_dir / "decision.json").read_bytes()
    shutil.rmtree(attempt_dir / "snapshots")
    await _suspend_seat(engine, "a", task.task_id)
    await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    with pytest.raises(CoderFailure) as raised:
        await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    assert raised.value.code == "recovery_route_unavailable"
    assert "coder_end_execution" in str(raised.value)
    assert raised.value.details["attempt_uid"] == task.attempt_uid
    # The store refused: nothing changed -- the recorded decision and the released hold survive byte for byte.
    assert (attempt_dir / "hold.json").read_bytes() == hold_bytes
    assert (attempt_dir / "decision.json").read_bytes() == decision_bytes


async def test_cleanup_keeps_the_source_of_an_unspent_handoff(git_sandbox_feature, noop_probe) -> None:
    """After the repair's transfer, engine.cleanup(..., execution_id=EXEC_ID) keeps the source branch (report.kept) and
    the snapshot directory; after the seeded attempt merges, the next cleanup removes it (report.removed) and the snapshot
    is purged (audit.json written). On dev the first cleanup already removes and purges it."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _engine(base_path, builder, noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    source_branch = task.branch
    items, last = await _read_pages(engine, worktree, task)
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _decision(items, last, "req-ret-000004", {"pkg/t1.py"}).model_copy(update={"decision": "repair"}),
    )
    assert out["transfer"]["state"] == "verified"
    attempt_dir = engine._recovery._attempt_dir(task.attempt_uid)  # noqa: SLF001
    digest = last["snapshot_digest"]
    snapshot_dir = engine._recovery.snapshot_dir(task.attempt_uid, digest)
    assert snapshot_dir.is_dir()

    # The unspent handoff's source survives cleanup, snapshot included.
    report = await engine.cleanup("demo", str(worktree), execution_id=EXEC_ID)
    assert source_branch in report.kept and source_branch not in report.removed
    assert snapshot_dir.is_dir() and not (attempt_dir / "audit.json").exists()

    # The handoff is seeded and merged; the next cleanup removes the source and purges the snapshot.
    builder.behaviour = {"nova": "verify_seed"}
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    retry = (await engine.wait(job.job_id, 10)).tasks[0]
    assert retry.outcome == "merged", retry.diagnostics
    report = await engine.cleanup("demo", str(worktree), execution_id=EXEC_ID)
    assert source_branch in report.removed
    assert not snapshot_dir.exists() and (attempt_dir / "audit.json").exists()


# --------------------------------------------------------------------------- follow-up fixes (FEAT-1055 ledger)


def _plain_strong_engine(base_path: Path, builder: _CountingBuilder, noop_probe) -> SddCoderEngine:
    """Seat "a" is the only plain seat and "b" the only strong one, so "a" has no plain stand-in."""
    roster = _roster().model_copy(
        update={
            "complexity": ComplexityPolicy(
                strong_models=(StrongModelIdentity(canonical_model="model-b", backend="codex", model="model-b"),)
            )
        }
    )
    return SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )


async def _recorded_handoff(engine: SddCoderEngine, worktree: Path, decision: str, request_id: str):
    """Fail TASK-0001 on seat "a" leaving work, then record *decision* and verify its transfer."""
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    job = await engine.run_chunk("demo", str(worktree), ["TASK-0001"], execution_id=EXEC_ID)
    task = (await engine.wait(job.job_id, 10)).tasks[0]
    assert task.recovery_state == "captured" and task.attempt_uid, task.diagnostics
    assert task.attempts[-1].seat_label == "a"
    items, last = await _read_pages(engine, worktree, task)
    extra = {"repair_unsuitable": "needs another seat"} if decision == "redispatch" else {}
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _decision(items, last, request_id, {"pkg/t1.py"}).model_copy(update={"decision": decision, **extra}),
    )
    assert out["transfer"]["state"] == "verified"
    return task


async def test_plan_returns_an_unplaceable_handoff_to_review(git_sandbox_feature, noop_probe) -> None:
    """issue:a5ca66813c2d: the repair's seat was the only plain one -- plan() blocks and returns it, never raises."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _plain_strong_engine(base_path, _CountingBuilder({"nova": "leave_then_fail"}), noop_probe)
    task = await _recorded_handoff(engine, worktree, "repair", "req-plan-000001")

    await _suspend_seat(engine, "a", task.task_id)
    plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)

    block = next(b for b in plan.routing_blocks if b.task_id == task.task_id)
    assert block.code == "recovery_review_required", block.message
    assert block.details["attempt_uids"] == [task.attempt_uid]
    assert "coder_resolve_recovery" in block.message
    assert task.attempt_uid in plan.recovery_pending
    assert not any(t.task_id == task.task_id for c in plan.chunks for t in c.tasks)


async def test_plan_places_a_reviewed_redispatch_on_its_strong_route(git_sandbox_feature, noop_probe) -> None:
    """issue:a5ca66813c2d: a redispatch routed to a strong seat stays dispatchable with the plain seat suspended."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = _plain_strong_engine(base_path, builder, noop_probe)
    task = await _recorded_handoff(engine, worktree, "redispatch", "req-plan-000002")

    await _suspend_seat(engine, "a", task.task_id)
    plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    planned = next(t for c in plan.chunks for t in c.tasks if t.task_id == task.task_id)
    assert planned.seat_label == "b"

    builder.behaviour = {"codex": "verify_seed"}
    job = await engine.run_chunk("demo", str(worktree), [task.task_id], execution_id=EXEC_ID)
    retry = (await engine.wait(job.job_id, 10)).tasks[0]
    assert retry.outcome == "merged", retry.diagnostics


async def test_busy_only_reviewed_route_is_seat_busy(git_sandbox_feature, noop_probe) -> None:
    """issue:c13ccdd4548f: a route whose only seat is busy is transient -- seat_busy, the handoff is untouched."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _engine(base_path, _CountingBuilder({"nova": "leave_then_fail"}), noop_probe)
    task = await _recorded_handoff(engine, worktree, "repair", "req-busy-000001")

    await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    await engine._executions[EXEC_ID].admit("TASK-9", ModelKey(backend="nova", model="model-a"))  # noqa: SLF001
    with pytest.raises(CoderFailure) as raised:
        await engine.run_chunk("demo", str(worktree), [task.task_id], execution_id=EXEC_ID)
    assert raised.value.code == "seat_busy"
    assert engine._recovery.pending_seed(EXEC_ID, task.task_id, str(worktree)) is not None  # noqa: SLF001


async def test_plan_blocks_a_task_whose_only_eligible_seat_is_busy(git_sandbox_feature, noop_probe) -> None:
    """issue:a5ca66813c2d: a busy-only plain seat blocks the task as seat_busy instead of raising ValueError."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    engine = _plain_strong_engine(base_path, _CountingBuilder({}), noop_probe)
    await engine.begin_execution("demo", str(worktree), EXEC_ID)
    await engine._executions[EXEC_ID].admit("TASK-9", ModelKey(backend="nova", model="model-a"))  # noqa: SLF001

    plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)

    assert [b.code for b in plan.routing_blocks if b.task_id == "TASK-0001"] == ["seat_busy"]

    # Once the seat is released, a replan places the task: the cached assigner must not keep leaving it out.
    pool = engine._executions[EXEC_ID]  # noqa: SLF001
    await pool.release(next(iter(pool._admitted)))  # noqa: SLF001
    plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    assert any(t.task_id == "TASK-0001" for c in plan.chunks for t in c.tasks), plan.routing_blocks


@pytest.mark.parametrize("decision", ["repair", "adopt", "salvage"])
async def test_changed_task_contract_returns_the_handoff_to_review(
    git_sandbox_feature: tuple, noop_probe: RosterProbe, decision: str
) -> None:
    """A reviewed handoff whose files left the task contract returns for a new owner decision."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    behaviour = "declared_only" if decision == "adopt" else "leave_then_fail"
    engine = _engine(base_path, _CountingBuilder({"nova": behaviour}), noop_probe)
    task = await _recorded_handoff(engine, worktree, decision, f"req-scope-{decision}")
    held = engine._recovery.hold_record(task.attempt_uid)  # noqa: SLF001
    snapshot_dir = engine._recovery.snapshot_dir(task.attempt_uid, held["snapshot_digest"])  # noqa: SLF001

    task_file = worktree / "sdd/tasks/active/TASK-0001-demo.md"
    task_file.write_text(task_file.read_text("utf-8").replace("pkg/t1.py", "pkg/renamed.py"), "utf-8")
    _git("commit", "-am", "narrow the contract", cwd=worktree)
    plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)

    block = next(b for b in plan.routing_blocks if b.task_id == task.task_id)
    assert block.code == "recovery_review_required", block.message
    assert block.details["attempt_uids"] == [task.attempt_uid]
    assert task.attempt_uid in await engine._recovery.pending_attempts()  # noqa: SLF001
    returned = engine._recovery.hold_record(task.attempt_uid)  # noqa: SLF001
    assert returned["revision"] == int(held.get("revision", 1)) + 1
    assert returned["branch"] == task.branch and snapshot_dir.is_dir()

    items, last = await _read_pages(engine, worktree, task)
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="contract changed")
        for i in items
    ]
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _resolution(
            items,
            last,
            request_id=f"req-scope-{decision}-discard",
            decision="discard",
            paths=excluded,
        ),
    )
    assert out["receipt"]["decision"] == "discard" and EXEC_ID in engine._executions  # noqa: SLF001


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("first_decision", ["repair", "discard"])
async def test_holding_a_decided_attempt_starts_a_new_review(
    tmp_path: Path, changed: bool, first_decision: str
) -> None:
    """A re-hold voids either old decision, then capture advances the revision and accepts a fresh handoff."""
    uid = f"{first_decision[0]}{'c' if changed else 'u'}" * 16
    worktree = str(tmp_path / "feature-wt")
    if first_decision == "repair":
        store, old_resolution, repo = await _released_handoff(
            tmp_path, uid, task_id="T", worktree=worktree, decision=first_decision
        )
    else:
        store = await _captured_uid(tmp_path, uid, task_id="T", worktree=worktree)
        items, last = await _read_all_uid(store, uid)
        excluded = [
            RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="discarded")
            for i in items
        ]
        old_resolution = _resolution(
            items,
            last,
            request_id=f"req-{uid[:4]}-discard",
            decision="discard",
            paths=excluded,
        )
        await store.resolve(uid, OWNER, old_resolution, classify=_classify)
        repo = tmp_path / f"attempt-{uid[:4]}"

    attempt_dir = store._attempt_dir(uid)
    old_hold = store.hold_record(uid)
    old_digest = hashlib.sha256(recovery_mod._canonical(recovery_mod._resolution_payload(old_resolution))).hexdigest()
    if changed:
        (repo / "f00.txt").write_text("print('changed')\n")

    await store.hold(
        uid,
        task_id="T",
        branch="b",
        path=str(repo),
        execution_id=OWNER,
        meta={"feature_worktree": worktree},
    )
    reheld = store.hold_record(uid)
    assert reheld["revision"] == old_hold["revision"]
    assert reheld["returned_digest"] == old_digest
    assert not (attempt_dir / "decision.json").exists()
    assert (attempt_dir / f"returned-{old_digest}.json").exists()

    base = _git("rev-parse", "HEAD", cwd=repo).strip()
    snapshot = await store.capture(
        attempt_uid=uid,
        task_id="T",
        branch="b",
        path=str(repo),
        base_ref=base,
        declared=[],
        execution_id=OWNER,
    )
    pending = store.hold_record(uid)
    assert pending["revision"] == old_hold["revision"] + 1
    assert pending["snapshot_digest"] == snapshot.digest
    with pytest.raises(RecoveryReviewError) as stale:
        await store.resolve(uid, OWNER, old_resolution, classify=_classify)
    assert stale.value.code == "recovery_stale"

    items, last = await _read_all_uid(store, uid)
    fresh = _resolution(items, last, request_id=f"req-{uid[:4]}-fresh", decision="repair")
    await store.resolve(uid, OWNER, fresh, classify=_classify)
    transfer = await store.transfer(uid, OWNER, fresh, base_cwd=str(repo), current_ref="HEAD")
    assert transfer["state"] == "verified"
    assert store.hold_record(uid)["state"] == "released"


async def test_rehold_archives_seeded_marker_and_new_handoff_seeds_once(tmp_path: Path) -> None:
    """The spent marker belongs to the old receipt; a fresh decision is pending and can be seeded exactly once."""
    uid = "6" * 32
    worktree = str(tmp_path / "feature-wt")
    store, old_resolution, repo = await _released_handoff(tmp_path, uid, task_id="T", worktree=worktree)
    attempt_dir = store._attempt_dir(uid)
    old_digest = hashlib.sha256(recovery_mod._canonical(recovery_mod._resolution_payload(old_resolution))).hexdigest()
    (attempt_dir / "seeded.json").write_text("{}")

    await store.hold(
        uid,
        task_id="T",
        branch="b",
        path=str(repo),
        execution_id=OWNER,
        meta={"feature_worktree": worktree},
    )
    assert not (attempt_dir / "seeded.json").exists()
    assert (attempt_dir / f"seeded-{old_digest}.json").exists()
    await store.capture(
        attempt_uid=uid,
        task_id="T",
        branch="b",
        path=str(repo),
        base_ref=_git("rev-parse", "HEAD", cwd=repo).strip(),
        declared=[],
        execution_id=OWNER,
    )
    items, last = await _read_all_uid(store, uid)
    fresh = _resolution(items, last, request_id="req-6666-fresh", decision="repair")
    await store.resolve(uid, OWNER, fresh, classify=_classify)
    await store.transfer(uid, OWNER, fresh, base_cwd=str(repo), current_ref="HEAD")

    seed = store.pending_seed(OWNER, "T", worktree)
    assert seed is not None
    destination = tmp_path / "seed-destination"
    _git("worktree", "add", str(destination), "-b", "seed-destination", cwd=repo)
    await store.seed_attempt(seed, str(destination), "7" * 32)
    with pytest.raises(RecoveryReviewError) as spent:
        await store.seed_attempt(seed, str(destination), "8" * 32)
    assert spent.value.code == "recovery_conflict"


async def test_rehold_void_failure_is_finished_after_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed post-commit void remains reviewable; resolving after restart archives the old seeded marker."""
    uid = "9" * 32
    store, old_resolution, repo = await _released_handoff(tmp_path, uid)
    attempt_dir = store._attempt_dir(uid)
    old_digest = hashlib.sha256(recovery_mod._canonical(recovery_mod._resolution_payload(old_resolution))).hexdigest()
    (attempt_dir / "seeded.json").write_text("{}")

    def _fail_void(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(RecoveryStore, "_void_receipt_sync", staticmethod(_fail_void))
    await store.hold(uid, task_id="T", branch="b", path=str(repo), execution_id=OWNER)
    monkeypatch.undo()
    assert (attempt_dir / "decision.json").exists()
    assert (attempt_dir / "seeded.json").exists()

    assert store.root is not None
    restarted = RecoveryStore(store.root.parent)
    await restarted.capture(
        attempt_uid=uid,
        task_id="T",
        branch="b",
        path=str(repo),
        base_ref=_git("rev-parse", "HEAD", cwd=repo).strip(),
        declared=[],
        execution_id=OWNER,
    )
    items, last = await _read_all_uid(restarted, uid)
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="done") for i in items
    ]
    fresh = _resolution(
        items,
        last,
        request_id="req-9999-discard",
        decision="discard",
        paths=excluded,
    )
    receipt, is_new = await restarted.resolve(uid, OWNER, fresh, classify=_classify)
    assert is_new and receipt.decision == "discard"
    assert not (attempt_dir / "seeded.json").exists()
    assert (attempt_dir / f"seeded-{old_digest}.json").exists()
    # The interrupted void is finished, not dropped.
    assert (attempt_dir / f"returned-{old_digest}.json").exists()


async def test_verified_transfer_replay_releases_a_still_held_attempt(tmp_path: Path) -> None:
    """A transfer interrupted after publication is released on an identical replay without rewriting its candidate."""
    uid = "0" * 32
    store, resolution, _repo = await _released_handoff(tmp_path, uid)
    attempt_dir = store._attempt_dir(uid)
    transfer_before = (attempt_dir / "transfer.json").read_bytes()
    hold = store.hold_record(uid)
    held = dict(hold, state="held")
    store._write_hold_sync(uid, held)
    store._held[uid] = held

    replay = await store.transfer(uid, OWNER, resolution, base_cwd=str(tmp_path), current_ref="HEAD")

    assert replay["state"] == "verified"
    assert (attempt_dir / "transfer.json").read_bytes() == transfer_before
    assert store.hold_record(uid)["state"] == "released"
    assert not store.is_held(uid)


async def test_failed_merge_of_transferred_attempt_returns_to_review(
    git_sandbox_feature: tuple, noop_probe: RosterProbe, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A red re-merge takes and captures a fresh hold; after review the task is dispatchable again."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    builder = _CountingBuilder({"nova": "declared_only"})
    engine = _engine(base_path, builder, noop_probe)
    task = await _recorded_handoff(engine, worktree, "adopt", "req-reheld-adopt")
    old_hold = engine._recovery.hold_record(task.attempt_uid)  # noqa: SLF001

    from parrot.flows.dev_loop.test_scope.datatypes import ValidationVerdict

    async def _red_gate(self: SddCoderEngine, ctx: object, planned: PlannedTask, **kwargs: object) -> ValidationVerdict:
        return ValidationVerdict(
            schema=1, status="failed", tier="task", runners=(), failures=(), notes=("red re-merge",)
        )

    monkeypatch.setattr(SddCoderEngine, "_task_tier_gate", _red_gate)
    merged = await engine.merge("demo", str(worktree), task.task_id, execution_id=EXEC_ID)
    assert merged.outcome == "validation_failed" and merged.recovery_state == "captured"
    reheld = engine._recovery.hold_record(task.attempt_uid)  # noqa: SLF001
    assert reheld["state"] == "held" and reheld["revision"] > old_hold["revision"]

    items, last = await _read_pages(engine, worktree, merged)
    excluded = [
        RecoveryPathDisposition(path=i["path"], layer=i["layer"], action="exclude", reason="reject re-merge")
        for i in items
    ]
    out = await engine.resolve_recovery(
        "demo",
        str(worktree),
        task.task_id,
        EXEC_ID,
        task.attempt_uid,
        _resolution(items, last, request_id="req-reheld-discard", decision="discard", paths=excluded),
    )
    assert out["receipt"]["decision"] == "discard"
    plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
    assert any(planned.task_id == task.task_id for chunk in plan.chunks for planned in chunk.tasks)


async def test_return_to_review_survives_a_failed_receipt_void(tmp_path: Path, monkeypatch) -> None:
    """issue:4dbfbf57fbcc: an OSError after the commit point still returns the re-held record."""
    uid = "a" * 32
    store, res, repo = await _released_handoff(tmp_path, uid)
    original_write = recovery_mod._atomic_write

    def _failing_write(path, data):
        if path.name.startswith("returned-"):
            raise OSError("disk full")
        original_write(path, data)

    monkeypatch.setattr(recovery_mod, "_atomic_write", _failing_write)
    record = await store.return_to_review(uid, OWNER, code="recovery_route_unavailable", cause="seat suspended")
    assert record["state"] == "held" and store.is_held(uid)
    monkeypatch.undo()

    # The leftover verified transfer of the old decision is never reused by a new one.
    items, last = await _read_all_uid(store, uid)
    fresh = _resolution(items, last, request_id="req-aaaa-again", decision="repair")
    await store.resolve(uid, OWNER, fresh, classify=_classify)
    transfer = await store.transfer(uid, OWNER, fresh, base_cwd=str(repo), current_ref="HEAD")
    assert transfer["request_id"] == "req-aaaa-again"


async def test_reviewed_repair_is_planned_on_its_own_seat_kind(git_sandbox_feature, noop_probe) -> None:
    """A rotation pointing at a native seat must not plan an MCP-held repair there and void the healthy handoff."""
    worktree, _fb, base_path, _ix = git_sandbox_feature
    roster = RosterConfig(
        seats=[
            RosterSeat(label="a", backend="nova", model="model-a"),
            RosterSeat(label="n", kind="native", model="haiku"),
        ]
    )
    builder = _CountingBuilder({"nova": "leave_then_fail"})
    engine = SddCoderEngine(
        roster=roster, probe=noop_probe, worktree_base_path=str(base_path), dispatcher_builder=builder
    )
    task = await _recorded_handoff(engine, worktree, "repair", "req-kind-000001")

    pool = engine._executions[EXEC_ID]  # noqa: SLF001
    for key in (ModelKey(backend="native", model="haiku"), ModelKey(backend="nova", model="model-a")):
        await pool.release(await pool.admit("rotation-test", key))
        plan = await engine.plan("demo", str(worktree), execution_id=EXEC_ID)
        planned = next(t for c in plan.chunks for t in c.tasks if t.task_id == task.task_id)
        assert (planned.seat_label, planned.native) == ("a", False), plan.routing_blocks

    builder.behaviour = {"nova": "verify_seed"}
    job = await engine.run_chunk("demo", str(worktree), [task.task_id], execution_id=EXEC_ID)
    retry = (await engine.wait(job.job_id, 10)).tasks[0]
    assert retry.outcome == "merged", retry.diagnostics
