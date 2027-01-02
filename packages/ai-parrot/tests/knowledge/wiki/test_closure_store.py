"""FEAT-1031 regression coverage using temporary repositories and ledgers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import multiprocessing
import re
import subprocess
from multiprocessing.synchronize import Barrier
from pathlib import Path

import pytest

from parrot.knowledge.wiki.ledger import closure_store as storage
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClosureIntent, ClosureReceipt

_ISSUE = "issue:0123456789ab"
_REVISION = "abcdef012345"
_INLINE = "inline:01234567-89ab-cdef-0123-456789abcdef"


def _git(root: Path, *args: str) -> str:
    """Run Git against an isolated test repository."""
    return subprocess.check_output(["git", "-C", str(root), *args], text=True, timeout=30).strip()


def _repo(tmp_path: Path) -> tuple[Path, Path, str]:
    """Create a primary checkout and a linked worktree with one new commit."""
    repo = tmp_path / "main"
    repo.mkdir()
    _git(repo, "init", "-b", "dev")
    _git(repo, "config", "user.email", "closure@example.invalid")
    _git(repo, "config", "user.name", "Closure test")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "commit", "--allow-empty", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    worktree = tmp_path / "worktree"
    _git(repo, "worktree", "add", "-b", "feature", str(worktree))
    (worktree / "fix.md").write_text("fix\n", encoding="utf-8")
    _git(worktree, "add", "fix.md")
    _git(worktree, "commit", "-m", "implement fix")
    return repo, worktree, base


def _intent(repo: Path, worktree: Path, base: str) -> ClosureIntent:
    """Make an inline intent and its review artifact at the current HEAD."""
    head = _git(worktree, "rev-parse", "HEAD")
    blob = _git(worktree, "rev-parse", "HEAD:fix.md")
    review_path = "review.json"
    review = json.dumps({"head_sha": head, "summary": "Reviewed ✔"}).encode("utf-8")
    (worktree / review_path).write_bytes(review)
    review_hash = hashlib.sha256(review).hexdigest()
    repository = str(Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve())
    assertion = {
        "issue_id": _ISSUE,
        "outcome": "resolved",
        "reason": "The adjustment fixes the reported behavior.",
        "task_ids": [],
        "commit_shas": [head],
        "resolution_files": ["fix.md"],
    }
    intent = ClosureIntent.model_validate(
        {
            "schema_version": 1,
            "operation_id": "0" * 64,
            "repository": repository,
            "feature_key": _INLINE,
            "base_branch": "dev",
            "base_sha": base,
            "head_sha": head,
            "resolutions": [assertion],
            "expectations": {_ISSUE: {"status": "claimed", "lifecycle_event_id": _REVISION, "claimed_by": "owner"}},
            "validation": {
                "head_sha": head,
                "checked_files": {"fix.md": blob},
                "verdict": None,
                "documentation_only": True,
                "artifacts": [],
                "review": {
                    "artifact_id": review_hash,
                    "sha256": review_hash,
                    "relative_path": review_path,
                    "size_bytes": len(review),
                    "media_type": "application/json",
                },
            },
            "file_manifest": {"fix.md": ("100644", blob)},
            "plan": {
                "repository": repository,
                "feature_key": _INLINE,
                "base_sha": base,
                "head_sha": head,
                "valid": True,
                "candidates": [
                    {
                        "issue_id": _ISSUE,
                        "sources": ["index:ledger_issues"],
                        "task_ids": [],
                        "eligible": True,
                        "reason_codes": [],
                        "resolution": assertion,
                    }
                ],
            },
        }
    )
    return intent.model_copy(update={"operation_id": ClosureStore._operation_id(intent)})


def _binding(intent: ClosureIntent) -> ClaimBinding:
    """Create the initial binding for the intent's exact claim revision."""
    return ClaimBinding(
        issue_id=_ISSUE,
        expectation=intent.expectations[_ISSUE],
        execution_key=_INLINE,
        host_id="fixture-host",
        boot_id="fixture-boot",
        pid=123,
        process_start="fixture-start",
        tmux_session=None,
        tmux_pane=None,
        phase="running",
    )


def _race_receipt(ledger: Path, ready: Barrier, receipt_json: str, expected_hash: str) -> None:
    """Race a receipt CAS in an independent process."""
    receipt = ClosureReceipt.model_validate_json(receipt_json)
    ready.wait(timeout=15)
    try:
        asyncio.run(ClosureStore(ledger).save_receipt(receipt, expected_hash=expected_hash))
    except (ValueError, BlockingIOError) as exc:
        if isinstance(exc, ValueError) and "CAS conflict" not in str(exc):
            raise
        raise SystemExit(3) from exc


@pytest.mark.asyncio
async def test_scan_reports_corrupt_entries_and_keeps_healthy_ones(tmp_path: Path) -> None:
    repo, worktree, base = _repo(tmp_path)
    store = ClosureStore(tmp_path / "ledger")
    intent = _intent(repo, worktree, base)
    await store.prepare(intent, repo_root=worktree)
    await store.bind_claim(_binding(intent), expected_binding_hash=None)
    root = tmp_path / "ledger" / "closure"
    damaged = intent.model_copy(update={"base_branch": "another", "operation_id": "0" * 64})
    damaged = damaged.model_copy(update={"operation_id": ClosureStore._operation_id(damaged)})
    await store.prepare(damaged, repo_root=worktree)
    (root / "operations" / ("a" * 64)).mkdir()
    (root / "operations" / ("a" * 64) / "manifest.json").write_bytes(b"bad manifest")
    (root / "operations" / damaged.operation_id / "receipt.json").write_bytes(b"bad receipt")
    (root / "operations" / "stray").write_bytes(b"stray")
    binding = root / "claims" / "0123456789ab" / "000000000000.json"
    binding.write_bytes(b"bad binding")
    scan = await store.scan()
    assert intent.operation_id in scan.operations
    assert set(scan.unreadable) == {
        f"operations/{'a' * 64}",
        f"operations/{damaged.operation_id}",
        "operations/stray",
        "claims/0123456789ab/000000000000.json",
    }


@pytest.mark.asyncio
async def test_quarantine_moves_only_unreadable_entries(tmp_path: Path) -> None:
    store = ClosureStore(tmp_path / "ledger")
    root = tmp_path / "ledger" / "closure"
    bad = root / "operations" / "stray"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"original\x00bytes")
    for entry in ("operations/missing", "../stray"):
        with pytest.raises(ValueError):
            await store.quarantine(entry, reason="repair")
    destination = await store.quarantine("operations/stray", reason="repair")
    assert any(path.is_file() and path.read_bytes() == b"original\x00bytes" for path in destination.rglob("*"))
    assert not bad.exists()


@pytest.mark.asyncio
async def test_scan_skips_incomplete_stage_and_refuses_readable_quarantine(tmp_path: Path) -> None:
    repo, worktree, base = _repo(tmp_path)
    store = ClosureStore(tmp_path / "ledger")
    empty = await store.scan()
    assert not empty.operations and not empty.unreadable
    assert not (tmp_path / "ledger").exists()
    intent = _intent(repo, worktree, base)
    await store.prepare(intent, repo_root=worktree)
    operations = tmp_path / "ledger" / "closure" / "operations"
    (operations / f".{'c' * 64}.staging").mkdir()
    scan = await store.scan()
    assert set(scan.operations) == {intent.operation_id}
    assert not scan.unreadable
    with pytest.raises(ValueError):
        await store.quarantine(f"operations/{intent.operation_id}", reason="readable")


def test_shared_git_helpers(tmp_path: Path) -> None:
    repo, worktree, _ = _repo(tmp_path)
    head = _git(worktree, "rev-parse", "HEAD")
    assert storage.repository_id(repo) == storage.repository_id(worktree)
    assert storage.commit_id(worktree, "HEAD") == head
    assert storage.tree_entry(worktree, head, "fix.md") == ("100644", _git(worktree, "rev-parse", "HEAD:fix.md"))
    assert storage.tree_entry(worktree, head, "missing") is None


def test_receipt_requires_phase_evidence() -> None:
    receipt = storage._initial_receipt("a" * 64).model_dump()
    for phase in ("confirmed", "applied", "pending_delivery", "complete"):
        with pytest.raises(ValueError):
            ClosureReceipt.model_validate({**receipt, "phase": phase})
    proof = {"integration_sha": "a" * 40, "observed_base_sha": "b" * 40}
    ClosureReceipt.model_validate({**receipt, **proof, "phase": "applied"})
    for phase in ("pending_delivery", "complete"):
        with pytest.raises(ValueError):
            ClosureReceipt.model_validate({**receipt, **proof, "phase": phase})


class TestClosureStore:
    """Exercise publication, recovery and fail-closed storage boundaries."""

    @pytest.mark.asyncio
    async def test_durability_and_gc(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Retain the two distinct HEADs, original review and inline provenance through Git GC."""
        repo, worktree, base = _repo(tmp_path)
        store = ClosureStore(tmp_path / "ledger")
        inline_header = worktree / "sdd/state/.brief/01234567-89ab-cdef-0123-456789abcdef/closure.index.json"
        inline_header.parent.mkdir(parents=True)
        inline_header.write_text('{"type":"inline"}', encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        original = _intent(repo, worktree, base)
        assert await store.prepare(original, repo_root=worktree) == original

        # A signing rewrite changes the commit identity even when the tree stays the same.
        key = tmp_path / "test-signing-key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, timeout=15)
        _git(worktree, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "commit", "--amend", "--no-edit", "-S")
        assert "gpgsig -----BEGIN SSH SIGNATURE-----" in _git(worktree, "cat-file", "-p", "HEAD")
        rewritten = _intent(repo, worktree, base)
        assert rewritten.head_sha != original.head_sha
        assert rewritten.file_manifest == original.file_manifest
        assert await store.prepare(rewritten, repo_root=worktree) == rewritten

        inline_header.unlink()
        (worktree / "review.json").unlink()
        _git(repo, "worktree", "remove", str(worktree))
        _git(repo, "branch", "-D", "feature")
        _git(repo, "reflog", "expire", "--expire=now", "--all")
        _git(repo, "gc", "--prune=now")
        assert await store.pending() == sorted([original.operation_id, rewritten.operation_id])
        for intent in (original, rewritten):
            prefix = f"refs/parrot/ledger-closure/{intent.operation_id}"
            assert _git(repo, "rev-parse", f"{prefix}/base", f"{prefix}/head").splitlines() == [base, intent.head_sha]
            assert _git(repo, "cat-file", "-t", intent.head_sha) == "commit"
            loaded, receipt = await store.load(intent.operation_id)
            assert loaded == intent
            assert loaded.plan.candidates[0].sources == ["index:ledger_issues"]
            assert loaded.resolutions[0].commit_shas == [intent.head_sha]
            assert receipt.phase == "prepared" and receipt.error_code is None
            assert await store.prepare(loaded, repo_root=repo) == intent

    @pytest.mark.asyncio
    async def test_concurrent_publication(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A process race permits only one receipt write and a held binding lock excludes handoff."""
        repo, worktree, base = _repo(tmp_path)
        ledger = tmp_path / "ledger"
        store = ClosureStore(ledger)
        intent = _intent(repo, worktree, base)
        await store.prepare(intent, repo_root=worktree)
        operation = ledger / "closure" / "operations" / intent.operation_id
        receipt_path = operation / "receipt.json"
        expected = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
        _, receipt = await store.load(intent.operation_id)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        context = multiprocessing.get_context("fork")
        barrier = context.Barrier(2)
        processes = [
            context.Process(
                target=_race_receipt,
                args=(ledger, barrier, receipt.model_copy(update={"detail": detail}).model_dump_json(), expected),
            )
            for detail in ("first", "second")
        ]
        for process in processes:
            process.start()
        try:
            for process in processes:
                await asyncio.to_thread(process.join, 30)
            assert all(process.exitcode is not None for process in processes)
            assert sorted(process.exitcode for process in processes) == [0, 3]
        finally:
            for process in processes:
                if process.is_alive():
                    process.terminate()
                    await asyncio.to_thread(process.join, 5)
        loaded, winner = await store.load(intent.operation_id)
        assert loaded == intent and winner.detail in {"first", "second"}
        await store.prepare(intent, repo_root=worktree)
        assert (await store.load(intent.operation_id))[1] == winner

        binding = _binding(intent)
        await store.bind_claim(binding, expected_binding_hash=None)
        ref = ledger / "closure" / "claims" / _ISSUE[6:] / f"{_REVISION}.json"
        binding_hash = hashlib.sha256(ref.read_bytes()).hexdigest()
        handoff = binding.model_copy(update={"phase": "launch_pending"})
        async with store._binding_lock(_ISSUE, _REVISION):
            with pytest.raises(BlockingIOError):
                await ClosureStore(ledger).bind_claim(handoff, expected_binding_hash=binding_hash)
        await store.bind_claim(handoff, expected_binding_hash=binding_hash)
        with pytest.raises(ValueError, match="CAS conflict"):
            await store.bind_claim(binding, expected_binding_hash=binding_hash)
        assert await store.bindings() == [handoff]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("boundary", ["artifact", "manifest.json", "stage", "pins", "receipt.json"])
    async def test_crash_bounds_and_readonly(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, boundary: str
    ) -> None:
        """Recover across publication boundaries and reject corrupt, escaped or oversized state."""
        repo, worktree, base = _repo(tmp_path)
        ledger = tmp_path / "ledger"
        store = ClosureStore(ledger)
        intent = _intent(repo, worktree, base)
        prefix = f"refs/parrot/ledger-closure/{intent.operation_id}"
        assert await store.pending() == []
        assert await store.bindings() == []
        assert not ledger.exists()
        assert not _git(repo, "for-each-ref", prefix)

        with monkeypatch.context() as unavailable:
            unavailable.setattr(storage, "fcntl", None)
            with pytest.raises(ValueError, match="requires POSIX"):
                await store.prepare(intent, repo_root=worktree)
        assert not ledger.exists()

        with monkeypatch.context() as limits:
            for constant, limit, error in (
                ("_MANIFEST_LIMIT", 4, "manifest exceeds"),
                ("_ARTIFACT_LIMIT", 4, "artifact exceeds"),
                ("_EVIDENCE_LIMIT", 4, "evidence exceeds"),
            ):
                with limits.context() as override:
                    override.setattr(storage, constant, limit)
                    with pytest.raises(ValueError, match=error):
                        await store.prepare(intent, repo_root=worktree)
        assert not ledger.exists()
        ledger.symlink_to(worktree, target_is_directory=True)
        with pytest.raises(ValueError, match="symlink"):
            await store.pending()
        with pytest.raises(ValueError, match="symlink"):
            await store.prepare(intent, repo_root=worktree)
        ledger.unlink()

        def interrupt_write(path: Path, payload: bytes) -> None:
            """Interpose an interruption before a file write or after staging the manifest."""
            if path.name == boundary and b'"error_code":"preparation_incomplete"' not in payload:
                raise OSError("interrupted publication")
            atomic_write(path, payload)
            if boundary == "stage" and path.name == "manifest.json":
                raise OSError("interrupted publication")

        async def interrupt_artifact(
            self: storage.ExecutionEvidenceStore, key: str, payload: storage._Snapshot
        ) -> None:
            """Interrupt after durable artifact bytes but before the recovery manifest."""
            await put_artifact(self, key, payload)
            raise OSError("interrupted publication")

        def interrupt_pins(repository: Path, candidate: ClosureIntent) -> None:
            """Leave one valid Git pin, as if preparation stopped partway through."""
            _git(repository, "update-ref", f"{prefix}/base", candidate.base_sha)
            raise OSError("interrupted publication")

        atomic_write = storage._atomic_write_bytes
        put_artifact = storage.ExecutionEvidenceStore.put_artifact
        with monkeypatch.context() as crash:
            if boundary == "artifact":
                crash.setattr(storage.ExecutionEvidenceStore, "put_artifact", interrupt_artifact)
            elif boundary == "pins":
                crash.setattr(storage, "_pins", interrupt_pins)
            else:
                crash.setattr(storage, "_atomic_write_bytes", interrupt_write)
            with pytest.raises(OSError, match="interrupted publication"):
                await store.prepare(intent, repo_root=worktree)

        pending = await store.pending()
        operation = ledger / "closure" / "operations" / intent.operation_id
        if boundary in {"stage", "pins", "receipt.json"}:
            assert pending == [intent.operation_id]
            _, marker = await store.load(intent.operation_id)
            assert marker.error_code == "preparation_incomplete"
            if boundary == "stage":
                assert not operation.exists()
                assert not _git(repo, "for-each-ref", prefix)
            else:
                receipt_path = operation / "receipt.json"
                marker_bytes = receipt_path.read_bytes()
                with pytest.raises(ValueError, match="resume"):
                    await store.save_receipt(
                        marker.model_copy(update={"error_code": None}),
                        expected_hash=hashlib.sha256(marker_bytes).hexdigest(),
                    )
                assert receipt_path.read_bytes() == marker_bytes
            (worktree / "review.json").unlink()
        else:
            assert pending == []
            assert not _git(repo, "for-each-ref", prefix)
        assert await store.prepare(intent, repo_root=worktree) == intent
        assert (await store.load(intent.operation_id))[1].error_code is None

        artifact = next(operation.glob("executions/*/artifacts/*.json"))
        raw = artifact.read_bytes()
        artifact.unlink()
        artifact.symlink_to(operation / "manifest.json")
        with pytest.raises(ValueError, match="symlink"):
            await store.load(intent.operation_id)
        artifact.unlink()
        artifact.write_bytes(raw + b"\n")
        with pytest.raises(ValueError, match="hash mismatch"):
            await store.pending()
        artifact.write_bytes(raw)
        _git(repo, "update-ref", f"{prefix}/head", base)
        with pytest.raises(ValueError, match="conflicting closure Git pin"):
            await store.prepare(intent, repo_root=worktree)
        assert _git(repo, "rev-parse", f"{prefix}/head") == base
        manifest_path = operation / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["intent"]["schema_version"] = 2
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="schema_version"):
            await store.load(intent.operation_id)


@pytest.mark.asyncio
async def test_scan_limit_is_reported_under_a_key_quarantine_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """issue:db7511edc024: a spent entry budget never marks a healthy claim directory unreadable."""
    repo, worktree, base = _repo(tmp_path)
    store = ClosureStore(tmp_path / "ledger")
    first = _binding(_intent(repo, worktree, base))
    second = first.model_copy(update={"issue_id": "issue:ba9876543210"})
    for binding in (first, second):
        await store.bind_claim(binding, expected_binding_hash=None)
    paths = [store._claim_path(binding.issue_id, _REVISION) for binding in (first, second)]
    assert not (await store.scan()).unreadable
    monkeypatch.setattr(storage, "_ENUMERATION_LIMIT", 1)
    scan = await store.scan()
    assert set(scan.unreadable) == {storage.CLAIMS_LIMIT_ENTRY}
    for entry in (storage.CLAIMS_LIMIT_ENTRY, "claims/ba9876543210", "claims/0123456789ab"):
        with pytest.raises(ValueError):
            await store.quarantine(entry, reason="repair")
    assert all(path.is_file() for path in paths)
    assert not (tmp_path / "ledger" / "closure" / "quarantine").exists()


def test_git_helper_decodes_utf8_and_prepare_uses_repository_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git output is decoded as UTF-8 whatever the locale, and one helper names the repository."""
    repo, worktree, base = _repo(tmp_path)
    seen: list[dict[str, object]] = []
    run = subprocess.run

    def record(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        """Record the subprocess options while still running Git."""
        seen.append(kwargs)
        return run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", record)
    storage._git(worktree, "rev-parse", "HEAD")
    assert seen[-1]["encoding"] == "utf-8" and seen[-1]["errors"] == "surrogateescape"
    monkeypatch.setattr(subprocess, "run", run)
    calls: list[Path] = []
    original = storage.repository_id

    def counted(root: Path) -> Path:
        """Record repository lookups while resolving the real Git directory."""
        calls.append(root)
        return original(root)

    monkeypatch.setattr(storage, "repository_id", counted)
    asyncio.run(ClosureStore(tmp_path / "ledger").prepare(_intent(repo, worktree, base), repo_root=worktree))
    assert calls == [worktree.resolve()]


@pytest.mark.asyncio
async def test_pending_raises_what_scan_reports(tmp_path: Path) -> None:
    """pending() and scan() read operations through one enumerator."""
    repo, worktree, base = _repo(tmp_path)
    store = ClosureStore(tmp_path / "ledger")
    intent = _intent(repo, worktree, base)
    await store.prepare(intent, repo_root=worktree)
    assert await store.pending() == [intent.operation_id]
    (tmp_path / "ledger" / "closure" / "operations" / "stray").write_bytes(b"stray")
    scan = await store.scan()
    assert set(scan.operations) == {intent.operation_id}
    with pytest.raises(ValueError, match=re.escape(scan.unreadable["operations/stray"])):
        await store.pending()
