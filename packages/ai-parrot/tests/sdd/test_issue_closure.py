"""FEAT-1031 regression coverage using temporary state only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from parrot.knowledge.wiki.ledger import closure_store
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
from parrot.knowledge.wiki.ledger.integration import IntegrationError, LedgerIntegrator
from parrot.knowledge.wiki.ledger.outbox import LedgerOutbox
from parrot.knowledge.wiki.ledger.resolution_models import (
    ClaimBinding,
    ClosureIntent,
    ClosureReceipt,
    ClosureValidation,
    GuardedMutationResult,
)
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.store import WikiStoreBusy
from parrot.sdd.scripts import close_resolved_issues, issue_claims, issue_closure
from parrot.sdd.scripts.issue_claims import audit_claims, release_claim
from parrot.sdd.scripts.issue_closure import (
    _prove,
    confirm_closure,
    prepare_closure,
    retry_closures,
    retry_report,
    supersede_closure,
)

_ACTOR = "agent:temporary-test"
_INLINE = "inline:79a31435-ff81-4129-8501-f11dee04f203"


def _git(root: Path, *args: str) -> str:
    """Run Git against a temporary repository."""
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True, timeout=30
    ).stdout.strip()


def _write(root: Path, name: str, content: str) -> Path:
    """Write a fixture file and return its path."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _artifact(root: Path, name: str, content: dict, media_type: str = "application/json") -> dict:
    """Create one content-addressed host evidence artifact."""
    data = _write(root, name, json.dumps(content)).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    return {
        "artifact_id": digest,
        "relative_path": name,
        "sha256": digest,
        "size_bytes": len(data),
        "media_type": media_type,
    }


def _validation(worktree: Path, head: str) -> ClosureValidation:
    """Create passing, executed selector evidence for the implementation and test files."""
    verdict = {
        "schema": 1,
        "status": "passed",
        "tier": "merge",
        "failures": [],
        "cached": [],
        "notes": [],
        "evidence": [],
        "runners": [
            {
                "runner": "pytest",
                "suite": "demo",
                "tests": 1,
                "passed": 1,
                "failed": 0,
                "errors": 0,
                "skipped": 0,
                "cached": 0,
                "duration_s": 0.1,
                "exit_code": 0,
                "status": "ok",
            }
        ],
    }
    return ClosureValidation.model_validate(
        {
            "head_sha": head,
            "checked_files": {
                "fix.py": _git(worktree, "rev-parse", f"{head}:fix.py"),
                "test_fix.py": _git(worktree, "rev-parse", f"{head}:test_fix.py"),
                "deleted.py": None,
            },
            "verdict": verdict,
            "documentation_only": False,
            "review": _artifact(worktree, "review.json", {"head_sha": head, "summary": "Reviewed the synthetic fix."}),
            "artifacts": [
                _artifact(
                    worktree,
                    "verdict.json",
                    {"schema_version": 1, "head_sha": head, "verdict": verdict},
                    "application/vnd.parrot.closure-verdict+json",
                )
            ],
        }
    )


@dataclass
class _Case:
    """Synthetic feature worktree, ledger, source and remote revisions."""

    repo: Path
    worktree: Path
    remote: Path
    service: LedgerService
    issue: str
    excluded: str
    base: str
    head: str
    index_path: Path
    validation: ClosureValidation

    @property
    def store(self) -> ClosureStore:
        """Open the closure store shared with the temporary ledger."""
        return ClosureStore(Path(self.service.log.path).parent)

    async def prepare(self) -> ClosureReceipt:
        """Prepare through the public host coordinator."""
        return await prepare_closure(
            worktree=self.worktree, index_path=self.index_path, base="origin/dev", validation=self.validation
        )

    def merge(self, kind: str) -> str:
        """Integrate the worktree using distinct ancestry or equivalent-tree history."""
        if kind == "ancestry":
            _git(self.repo, "merge", "--ff-only", "feature")
        else:
            _git(self.repo, "commit", "--allow-empty", "-m", "advance dev")
            if kind == "merge":
                _git(self.repo, "merge", "--no-ff", "-m", "merge feature", "feature")
            elif kind == "squash":
                _git(self.repo, "merge", "--squash", "feature")
                _git(self.repo, "commit", "-m", "squash feature")
            else:
                _git(self.repo, "cherry-pick", self.head)
        return _git(self.repo, "rev-parse", "HEAD")

    def publish(self) -> None:
        """Publish the current base to the temporary local remote."""
        _git(self.repo, "push", "origin", "dev")

    def close_events(self) -> list[str]:
        """List durable close event IDs for exactly the fixture issue."""
        return [
            event.event_id
            for event, _ in self.service.log.iter_events()
            if event.kind == "issue.closed" and event.subject == self.issue
        ]


async def _case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    inline: bool = False,
    bound_to: str | None = "FEAT-900",
    claimed: bool = True,
) -> _Case:
    """Create an isolated host, a bare remote and an explicit resolution candidate."""
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")

    async def no_dispatch(self: LedgerIntegrator) -> None:
        """Prevent publication from dispatching Jira creation intents."""

    monkeypatch.setattr(LedgerIntegrator, "_dispatch_published", no_dispatch)
    repo, remote, worktree = (tmp_path / name for name in ("repo", "remote", "worktree"))
    repo.mkdir()
    remote.mkdir()
    _git(remote, "init", "--bare", "-b", "dev")
    _git(repo, "init", "-b", "dev")
    _git(repo, "config", "user.name", "SDD Closure Test")
    _git(repo, "config", "user.email", "sdd@example.test")
    _git(repo, "remote", "add", "origin", str(remote))
    _write(repo, "deleted.py", "pass\n")
    _git(repo, "add", "deleted.py")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "push", "-u", "origin", "dev")
    _git(repo, "worktree", "add", "-b", "feature", str(worktree))
    _write(worktree, "fix.py", "VALUE = 1\n")
    _write(worktree, "test_fix.py", "assert True\n")
    _git(worktree, "rm", "deleted.py")
    _git(worktree, "add", "fix.py", "test_fix.py")
    _git(worktree, "commit", "-m", "implement and test fix")
    head = _git(worktree, "rev-parse", "HEAD")
    service = LedgerService.from_root(repo)
    issue = await service.open_issue("synthetic fix", "body", discovered_from="spec:FEAT-0", actor=_ACTOR)
    excluded = await service.open_issue("synthetic excluded", "body", discovered_from="spec:FEAT-0", actor=_ACTOR)
    if claimed:
        assert await service.claim(issue, _ACTOR)
    index = {
        "feature_id": _INLINE if inline else "FEAT-900",
        "base_branch": "dev",
        "claim_actor": _ACTOR,
        "ledger_issues": [issue, excluded],
        "tasks": (
            []
            if inline
            else [{"id": "TASK-10", "status": "done", "verification": "verified", "discovered_from": issue}]
        ),
        "issue_resolutions": {
            issue: {
                "outcome": "resolved",
                "reason": "Fix the cause at its source",
                "task_ids": [] if inline else ["TASK-10"],
                "commit_shas": [head],
                "resolution_files": ["fix.py"],
            }
        },
    }
    if inline:
        index["type"] = "inline"
    name = f"sdd/state/.brief/{_INLINE[7:]}/closure.index.json" if inline else "sdd/tasks/index/test.json"
    index_path = _write(worktree, name, json.dumps(index))
    case = _Case(repo, worktree, remote, service, issue, excluded, base, head, index_path, _validation(worktree, head))
    if bound_to and not inline and claimed:
        await _bind(case, await service.issue_expectation(issue), bound_to)
    return case


def _fake_pr(monkeypatch: pytest.MonkeyPatch, head: str, integration: str, problem: str = "") -> None:
    """Supply one fake API response and record the bounded argument-array contract."""
    base = {"ref": "dev", "repo": {"full_name": "team/project"}}
    reply = {
        "number": 19,
        "state": "closed",
        "merged": True,
        "base": base,
        "head": {"sha": head},
        "merge_commit_sha": integration,
    }
    if problem == "repo":
        base["repo"]["full_name"] = "another/project"
    elif problem == "base":
        base["ref"] = "main"
    elif problem == "head":
        reply["head"]["sha"] = "a" * 40
    elif problem == "open":
        reply.update(state="open", merged=False, merge_commit_sha=None)
    elif problem == "unmerged":
        reply.update(merged=False, merge_commit_sha=None)
    elif problem == "missing":
        reply["merge_commit_sha"] = "f" * 40
    actual_run = subprocess.run

    def run(args: list[str], *positional: object, **kwargs: object) -> subprocess.CompletedProcess:
        """Intercept remote identity and the sole fake network request."""
        if args[:1] == ["gh"]:
            assert args == ["gh", "api", "--hostname", "github.com", "repos/team/project/pulls/19"]
            if problem == "timeout":
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            assert 0 < kwargs["timeout"] <= 30
            return subprocess.CompletedProcess(args, 0, json.dumps(reply).encode(), b"")
        result = actual_run(args, *positional, **kwargs)
        if args[-3:] == ["remote", "get-url", "origin"]:
            result.stdout = "https://github.com/team/project.git\n"
        return result

    monkeypatch.setattr(subprocess, "run", run)


class TestClosureCoordinator:
    """Exercise the acceptance boundaries owned by this task."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("kind", ["ancestry", "merge", "squash", "rebase"])
    async def test_integration_proofs(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
        """Ancestry and PR routes require exact repository, base, head, blobs and modes."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        assert prepared.phase == "prepared"
        assert await case.prepare() == prepared
        assert "missing_resolution" in prepared.issue_results[case.excluded]
        waiting = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id)
        assert waiting.phase == "pending_merge"
        assert case.close_events() == []
        integration = case.merge(kind)
        case.publish()
        number = None if kind == "ancestry" else 19
        if number:
            _fake_pr(monkeypatch, case.head, integration)
        result = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id, pr_number=number)
        assert result.phase == "complete", result
        assert result.integration_sha == integration
        assert result.event_ids[case.issue] in case.close_events()
        assert (await case.service.issue_expectation(case.excluded)).status == "open"
        assert result.issue_results[case.excluded] == prepared.issue_results[case.excluded]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("order", ["prepare_first", "release_first"])
    async def test_release_cannot_run_between_ownership_and_publication(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: str
    ) -> None:
        """Preparation and release exclude each other at the ownership-to-publication boundary."""
        case = await _case(tmp_path, monkeypatch)
        expected = await case.service.issue_expectation(case.issue)
        monkeypatch.setattr(issue_claims, "_probe_binding", lambda _binding: "inactive")
        original_prepare = ClosureStore.prepare

        async def release_during_prepare(
            store: ClosureStore, intent: ClosureIntent, *, repo_root: Path
        ) -> ClosureIntent:
            """Attempt the release exactly before the operation publication."""
            with pytest.raises(BlockingIOError):
                await release_claim(
                    repo_root=case.repo,
                    issue_id=case.issue,
                    expected_revision=expected.lifecycle_event_id,
                    reason="interleaving test",
                )
            return await original_prepare(store, intent, repo_root=repo_root)

        if order == "prepare_first":
            monkeypatch.setattr(ClosureStore, "prepare", release_during_prepare)
            prepared = await case.prepare()
            assert prepared.phase == "prepared"
            assert case.close_events() == []
            assert (await case.service.issue_expectation(case.issue)).status == "claimed"
        else:
            async with case.store._binding_lock(case.issue, expected.lifecycle_event_id):
                with pytest.raises(BlockingIOError):
                    await case.prepare()
            assert await case.store.pending() == []
            assert case.close_events() == []

    @pytest.mark.asyncio
    async def test_unknown_revision_stays_retryable(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A transient history miss remains confirmed and completes on the next retry."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        integration = case.merge("ancestry")
        case.publish()
        original_apply = LedgerService.apply_guarded_resolution
        calls = 0

        async def unavailable_once(self: LedgerService, issue_id: str, **kwargs: object) -> GuardedMutationResult:
            """Return one transient history miss before using the real guarded mutation."""
            nonlocal calls
            calls += 1
            if calls == 1:
                return GuardedMutationResult(outcome="unknown_revision", event_id=None, detail="history unavailable")
            return await original_apply(self, issue_id, **kwargs)

        monkeypatch.setattr(LedgerService, "apply_guarded_resolution", unavailable_once)
        first = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id)
        assert first.phase == "confirmed"
        assert first.error_code == "revision_unavailable"
        assert first.detail == "Lifecycle history is unavailable; retry this operation."
        assert case.close_events() == []

        second = await retry_closures(repo_root=case.repo, operation_id=prepared.operation_id)
        assert second[0].phase == "complete"
        assert second[0].integration_sha == integration
        assert case.close_events()

    @pytest.mark.asyncio
    async def test_retry_report_has_one_row_per_operation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failed operation, a healthy operation and a corrupt entry each get their own row."""
        case = await _case(tmp_path, monkeypatch)
        first = await case.prepare()
        index = json.loads(case.index_path.read_text(encoding="utf-8"))
        index["issue_resolutions"][case.issue]["reason"] = "A distinct retry operation"
        case.index_path.write_text(json.dumps(index), encoding="utf-8")
        second = await case.prepare()
        corrupt_id = "a" * 64
        operations = Path(case.service.log.path).parent / "closure" / "operations"
        (operations / corrupt_id).write_bytes(b"not a closure operation")
        original_confirm = issue_closure.confirm_closure

        async def fail_one(*, operation_id: str, **kwargs: object) -> ClosureReceipt:
            """Fail only the first operation so the second remains visible."""
            if operation_id == first.operation_id:
                raise ValueError("first operation failed")
            return await original_confirm(operation_id=operation_id, **kwargs)

        monkeypatch.setattr(issue_closure, "confirm_closure", fail_one)
        rows = await retry_report(repo_root=case.repo)
        assert {row["operation_id"] for row in rows} == {first.operation_id, second.operation_id, corrupt_id}
        by_id = {row["operation_id"]: row for row in rows}
        assert by_id[first.operation_id]["phase"] == "error"
        assert by_id[second.operation_id]["phase"] == "pending_merge"
        assert by_id[corrupt_id]["phase"] == "error"
        assert by_id[corrupt_id]["error_code"] == issue_closure.UNREADABLE_RECORD
        assert "error_code" not in by_id[first.operation_id]

    @pytest.mark.asyncio
    async def test_proof_fetch_uses_its_own_timeout(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The proof fetch is extended without widening other local Git command bounds."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        intent, _ = await case.store.load(prepared.operation_id)
        calls: list[tuple[str, float]] = []

        def fake_git(_root: Path, *args: str, timeout: float = 15, **_kwargs: object) -> str:
            """Record each proof command while returning the minimum viable output."""
            calls.append((args[0], timeout))
            return "https://github.com/team/project.git\n" if args[:2] == ("remote", "get-url") else ""

        monkeypatch.setattr(issue_closure, "_git", fake_git)
        monkeypatch.setattr(issue_closure, "commit_id", lambda _root, _ref: "a" * 40)
        monkeypatch.setattr(issue_closure, "_verify_integration", lambda *_args: "a" * 40)
        issue_closure._prove(case.repo, intent, None)
        fetch = [timeout for command, timeout in calls if command == "fetch"]
        assert fetch == [300]
        assert all(timeout == 15 for command, timeout in calls if command != "fetch")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("kind", ["ancestry", "merge"])
    async def test_later_base_changes_do_not_invalidate_ancestry(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
    ) -> None:
        """The manifest is compared where the head was integrated, not at a moving tip."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        integration = case.merge(kind)
        _write(case.repo, "fix.py", "VALUE = 2\n")
        _git(case.repo, "commit", "-am", "later change")
        case.publish()
        result = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id)
        assert result.phase == "complete", result
        assert result.integration_sha == integration

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "problem",
        ["repo", "base", "head", "mode", "blob", "deleted", "missing", "timeout", "fetch", "open", "unmerged"],
    )
    async def test_ambiguous_or_unavailable_proof(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
    ) -> None:
        """Changed heads, merge edits, missing objects and network failures preserve claims."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        integration = case.merge("squash")
        if problem in {"mode", "blob", "deleted"}:
            if problem == "mode":
                _git(case.repo, "update-index", "--chmod=+x", "test_fix.py")
            else:
                changed = "test_fix.py" if problem == "blob" else "deleted.py"
                _write(case.repo, changed, "pass\n")
                _git(case.repo, "add", changed)
            _git(case.repo, "commit", "--amend", "--no-edit")
            integration = _git(case.repo, "rev-parse", "HEAD")
        case.publish()
        if problem == "fetch":
            case.remote.rename(tmp_path / "unavailable")
        _fake_pr(monkeypatch, case.head, integration, problem)
        result = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id, pr_number=19)
        assert result.phase == ("pending_merge" if problem in {"timeout", "fetch", "open"} else "blocked")
        assert case.close_events() == []
        assert (await case.service.issue_expectation(case.issue)).claimed_by == _ACTOR

    @pytest.mark.asyncio
    async def test_deleted_worktree_and_crashes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Recover pins, a durable local event, and delivery after cleanup without duplicate events."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        operation = prepared.operation_id
        intent, _ = await case.store.load(operation)
        assert intent.validation.artifacts[0].relative_path == "verdict.json"
        integration = case.merge("squash")
        case.publish()
        _git(case.repo, "worktree", "remove", "--force", str(case.worktree))
        _git(case.repo, "branch", "-D", "feature")
        _git(case.repo, "gc", "--prune=now")
        _git(case.repo, "update-ref", "-d", f"refs/parrot/ledger-closure/{operation}/head")
        _fake_pr(monkeypatch, case.head, integration)
        save_receipt = ClosureStore.save_receipt

        def advisory_jira(root: Path, closed: list[str]) -> dict:
            """Return an advisory failure and verify the shared checkout is used."""
            assert root == case.repo and closed == [case.issue]
            return {"report": None, "error": "Jira unavailable"}

        monkeypatch.setattr(issue_closure, "_jira", advisory_jira)

        async def crashed_save(self: ClosureStore, receipt: ClosureReceipt, *, expected_hash: str | None) -> None:
            """Simulate a crash after a durable event and before its closure receipt."""
            if receipt.phase == "applied":
                raise RuntimeError("crash before applied receipt")
            await save_receipt(self, receipt, expected_hash=expected_hash)

        async def unavailable(self: LedgerIntegrator) -> set[str]:
            """Fail the publication fetch without affecting integration proof."""
            raise IntegrationError("delivery unavailable")

        with monkeypatch.context() as crashes:
            crashes.setattr(ClosureStore, "save_receipt", crashed_save)
            with pytest.raises(RuntimeError, match="crash before applied receipt"):
                await confirm_closure(repo_root=case.repo, operation_id=operation, pr_number=19)
        [event_id] = case.close_events()
        with monkeypatch.context() as failed_delivery:
            failed_delivery.setattr(LedgerIntegrator, "remote_event_ids", unavailable)
            [pending] = await retry_closures(repo_root=case.repo)
        assert pending.phase == "pending_delivery"
        assert pending.issue_results[case.issue] == "already_applied"
        assert pending.event_ids == {case.issue: event_id}
        assert json.loads(pending.detail)["jira"]["error"] == "Jira unavailable"
        [done] = await retry_closures(repo_root=case.repo, operation_id=operation)
        assert done.phase == "complete", done
        outbox = LedgerOutbox(Path(case.service.log.path).parent)
        assert event_id in await LedgerIntegrator(case.repo, outbox).remote_event_ids()
        assert case.close_events() == [event_id]
        assert await retry_closures(repo_root=case.repo) == []

    @pytest.mark.asyncio
    async def test_final_history_and_inline_ownership(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Eligibility requires a current inline binding and evidence from final Git history."""
        case = await _case(tmp_path, monkeypatch, inline=True)
        missing = await case.prepare()
        assert missing.issue_results[case.issue] == "missing_inline_binding"
        expected = await case.service.issue_expectation(case.issue)
        binding = ClaimBinding(
            issue_id=case.issue,
            expectation=expected,
            execution_key=_INLINE,
            host_id="test",
            boot_id="boot",
            pid=1,
            process_start="start",
            tmux_session=None,
            tmux_pane=None,
            phase="running",
        )
        await case.store.bind_claim(binding, expected_binding_hash=None)
        _git(case.worktree, "config", "parrot-sdd.signingDeferred", "true")
        with pytest.raises(ValueError, match="deferred signing"):
            await case.prepare()
        _git(case.worktree, "config", "--unset", "parrot-sdd.signingDeferred")
        prepared = await case.prepare()
        assert (await case.store.load(prepared.operation_id))[0].expectations == {case.issue: expected}
        _git(case.worktree, "commit", "--amend", "-m", "signing rewrite with identical trees")
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            await case.prepare()
        assert await case.service.unclaim(case.issue, "withdraw", _ACTOR)
        assert await case.service.claim(case.issue, _ACTOR)
        _git(case.repo, "merge", "--ff-only", case.head)
        case.publish()
        blocked = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id)
        assert blocked.phase == "blocked"
        assert blocked.issue_results[case.issue] == "conflict"
        assert case.close_events() == []

    @pytest.mark.asyncio
    async def test_preparation_drift_blocks_publication(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """An input change before durable preparation returns cannot schedule a close."""
        case = await _case(tmp_path, monkeypatch)
        prepare = ClosureStore.prepare
        operations: list[str] = []

        async def change_head(self: ClosureStore, intent: ClosureIntent, *, repo_root: Path) -> ClosureIntent:
            """Advance the worktree HEAD while the operation is being durably prepared."""
            operations.append(intent.operation_id)
            stored = await prepare(self, intent, repo_root=repo_root)
            _git(case.repo, "merge", "--ff-only", case.head)
            case.publish()
            _git(case.worktree, "commit", "--allow-empty", "-m", "change HEAD during prepare")
            pending = await confirm_closure(repo_root=case.repo, operation_id=intent.operation_id)
            assert pending.phase == "pending_merge"
            assert pending.error_code == "preparation_incomplete"
            return stored

        with monkeypatch.context() as drift:
            drift.setattr(ClosureStore, "prepare", change_head)
            with pytest.raises(ValueError, match="changed during preparation"):
                await case.prepare()
        [operation_id] = operations
        blocked = await confirm_closure(repo_root=case.repo, operation_id=operation_id)
        assert blocked.phase == "blocked"
        assert blocked.error_code == "preparation_changed"
        assert case.close_events() == []

    @pytest.mark.asyncio
    async def test_wrong_local_repository(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Reject an operation opened through an unrelated clone even with the same commit objects."""
        case = await _case(tmp_path, monkeypatch)
        prepared = await case.prepare()
        clone = tmp_path / "other-clone"
        _git(tmp_path, "clone", str(case.remote), str(clone))
        directory = Path(case.service.log.path).parent
        monkeypatch.setattr(issue_closure, "_storage", lambda root: (root, directory, case.store))
        with pytest.raises(ValueError, match="repository identity mismatch"):
            await confirm_closure(repo_root=clone, operation_id=prepared.operation_id)
        assert case.close_events() == []


def _set_claim_actor(case: _Case, actor: str | None) -> None:
    """Rewrite the committed index's claim_actor and refresh evidence for the new HEAD."""
    index = json.loads(case.index_path.read_text(encoding="utf-8"))
    index.pop("claim_actor")
    if actor:
        index["claim_actor"] = actor
    case.index_path.write_text(json.dumps(index), encoding="utf-8")


async def _bind(case: _Case, expected, execution_key: str) -> None:
    """Persist one claim binding for the current claim revision."""
    binding = ClaimBinding(
        issue_id=case.issue,
        expectation=expected,
        execution_key=execution_key,
        host_id="test-host",
        boot_id=None,
        pid=None,
        process_start=None,
        tmux_session=None,
        tmux_pane=None,
        phase="running",
    )
    await case.store.bind_claim(binding, expected_binding_hash=None)


@pytest.mark.parametrize(
    ("claim_actor", "bound_to", "reason"),
    [
        (None, None, "claim_owner_unverified"),
        (_ACTOR, None, "claim_owner_unverified"),
        (None, "FEAT-900", None),
        (None, "FEAT-901", "claim_bound_elsewhere"),
        (_ACTOR, "FEAT-901", "claim_bound_elsewhere"),
        ("agent:other-session", "FEAT-900", "claim_actor_mismatch"),
    ],
)
def test_closeout_takes_only_its_own_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, claim_actor: str | None, bound_to: str | None, reason: str | None
) -> None:
    """issue:d992b81fbdd3: a claimed issue needs a binding for this feature and no conflicting actor."""
    case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=bound_to))
    _set_claim_actor(case, claim_actor)
    receipt = asyncio.run(case.prepare())
    intent, _ = asyncio.run(case.store.load(receipt.operation_id))
    if reason is None:
        assert case.issue in intent.expectations
    else:
        assert case.issue not in intent.expectations
        assert receipt.issue_results[case.issue] == reason


@pytest.mark.asyncio
async def test_superseded_operation_stops_owning_its_claim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:916fadcfe056: an operation that will never merge can be retired, and stays retired."""
    case = await _case(tmp_path, monkeypatch)
    prepared = await case.prepare()
    retired = await supersede_closure(
        repo_root=case.repo, operation_id=prepared.operation_id, reason="branch was rewritten"
    )
    assert retired.phase == "superseded"
    assert retired.detail == "branch was rewritten"
    assert await case.store.pending() == []
    assert await retry_closures(repo_root=case.repo) == []
    again = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id)
    assert again == retired
    assert (await case.prepare()).phase == "superseded"
    assert case.close_events() == []


@pytest.mark.asyncio
async def test_integrated_operation_cannot_be_superseded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Proven integration must finish through retry, never be discarded."""
    case = await _case(tmp_path, monkeypatch)
    prepared = await case.prepare()
    case.merge("ancestry")
    case.publish()
    done = await confirm_closure(repo_root=case.repo, operation_id=prepared.operation_id)
    with pytest.raises(ValueError, match="conflict"):
        await supersede_closure(repo_root=case.repo, operation_id=done.operation_id, reason="too late")
    assert (await case.store.load(done.operation_id))[1] == done


@pytest.mark.asyncio
async def test_interrupted_preparation_can_be_superseded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A staging-only operation left by a crash is retired too."""
    case = await _case(tmp_path, monkeypatch)
    prepared = await case.prepare()
    operations = Path(case.service.log.path).parent / "closure" / "operations"
    (operations / prepared.operation_id).rename(operations / f".{prepared.operation_id}.staging")
    assert await case.store.pending() == [prepared.operation_id]
    retired = await supersede_closure(repo_root=case.repo, operation_id=prepared.operation_id, reason="crashed")
    assert retired.phase == "superseded"
    assert await case.store.pending() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["ancestry", "merge", "squash", "rebase"])
async def test_merged_but_unconfirmed_work_cannot_be_superseded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Retiring a merged operation would strand its closure, so the fetched base is checked first."""
    case = await _case(tmp_path, monkeypatch)
    prepared = await case.prepare()
    case.merge(kind)
    case.publish()
    with pytest.raises(ValueError, match="supersede conflict"):
        await supersede_closure(repo_root=case.repo, operation_id=prepared.operation_id, reason="stale")
    assert await case.store.pending() == [prepared.operation_id]


@pytest.mark.asyncio
async def test_unreadable_remote_blocks_supersede(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the base, integration cannot be ruled out."""
    case = await _case(tmp_path, monkeypatch)
    prepared = await case.prepare()
    case.remote.rename(tmp_path / "unavailable")
    with pytest.raises(ValueError, match="supersede pending"):
        await supersede_closure(repo_root=case.repo, operation_id=prepared.operation_id, reason="stale")
    assert await case.store.pending() == [prepared.operation_id]


def test_cli_reports_a_git_timeout_as_pending(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    """A bounded Git call that times out yields the JSON report, never a traceback."""

    def stuck(*_args: object, **_kwargs: object) -> None:
        raise subprocess.TimeoutExpired(["git"], 15)

    monkeypatch.setattr(close_resolved_issues, "_dispatch_action", stuck)
    assert close_resolved_issues.main(["--action", "retry", "--root", "."]) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "pending"


def test_planner_git_ignores_inherited_repository_selectors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GIT_DIR from a caller cannot redirect planning to another repository."""
    for name in ("wanted", "other"):
        (tmp_path / name).mkdir()
        _git(tmp_path / name, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "other" / ".git"))
    top = close_resolved_issues._git(tmp_path / "wanted", "rev-parse", "--show-toplevel").strip()
    assert Path(top) == (tmp_path / "wanted").resolve()


@pytest.mark.asyncio
async def test_audit_survives_one_unverifiable_claim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One claim without readable history is listed as unknown beside the others."""
    case = await _case(tmp_path, monkeypatch)
    assert await case.service.claim(case.excluded, _ACTOR)
    original = LedgerService.issue_expectation

    async def unreadable(self: LedgerService, issue_id: str):
        if issue_id == case.excluded:
            raise ValueError("lifecycle history is unavailable")
        return await original(self, issue_id)

    monkeypatch.setattr(LedgerService, "issue_expectation", unreadable)
    audits = {row.issue_id: row for row in await audit_claims(repo_root=case.repo)}
    assert audits[case.excluded].state == "unknown" and not audits[case.excluded].release_eligible
    assert audits[case.issue].expectation is not None


def test_prepare_with_an_unowned_claim_is_not_a_success() -> None:
    """issue:6e61209ffe6d: a claim left out for ownership makes prepare exit 3; a partial outcome does not."""
    for reason, code in (("claim_bound_elsewhere", 3), ("claim_changed", 3), ("partial", 0)):
        data = {"phase": "prepared", "error_code": None, "issue_results": {"issue:aaaaaaaaaaaa": reason}}
        receipt = type("Receipt", (), {"model_dump": lambda self, mode, data=data: dict(data)})()
        assert close_resolved_issues._receipt_report("prepare", receipt)[1] == code


async def _resolve_excluded_too(case: _Case) -> None:
    """Claim the second fixture issue, without a binding, and give it its own resolution."""
    assert await case.service.claim(case.excluded, _ACTOR)
    index = json.loads(case.index_path.read_text(encoding="utf-8"))
    index["tasks"].append(
        {"id": "TASK-11", "status": "done", "verification": "verified", "discovered_from": case.excluded}
    )
    index["issue_resolutions"][case.excluded] = {
        **index["issue_resolutions"][case.issue],
        "task_ids": ["TASK-11"],
        "resolution_files": ["test_fix.py"],
    }
    case.index_path.write_text(json.dumps(index), encoding="utf-8")


def _claim_file(case: _Case, issue_id: str) -> Path:
    """Locate the binding file of the issue's current claim revision."""
    expected = asyncio.run(case.service.issue_expectation(issue_id))
    return case.store._claim_path(issue_id, expected.lifecycle_event_id)


@pytest.mark.parametrize(
    ("failure", "reason"),
    [("missing", "claim_owner_unverified"), ("corrupt", "claim_unverifiable"), ("denied", "claim_unverifiable")],
)
def test_cli_prepare_keeps_owned_work_and_reports_the_unowned_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], failure: str, reason: str
) -> None:
    """Exit 3 still leaves a durable operation for the owned issue, and names the claim left out."""
    case = asyncio.run(_case(tmp_path, monkeypatch))
    asyncio.run(_resolve_excluded_too(case))
    path = _claim_file(case, case.excluded)
    if failure == "corrupt":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    elif failure == "denied":
        read_binding = ClosureStore._read_binding

        def deny_one(store: ClosureStore, candidate: Path) -> tuple[ClaimBinding, str]:
            """Simulate a permission failure even when pytest runs as root."""
            if candidate == path:
                raise PermissionError("binding access denied")
            return read_binding(store, candidate)

        monkeypatch.setattr(ClosureStore, "_read_binding", deny_one)
    validation = _write(tmp_path, "validation.json", case.validation.model_dump_json())
    capsys.readouterr()
    code = close_resolved_issues.main(
        ["--action", "prepare", "--worktree", str(case.worktree), "--index", str(case.index_path)]
        + ["--base", "origin/dev", "--validation-file", str(validation)]
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 3 and report["phase"] == "prepared" and not report.get("error_code")
    assert report["unowned_claims"] == {case.excluded: reason}
    intent, _ = asyncio.run(case.store.load(report["operation_id"]))
    assert list(intent.expectations) == [case.issue]


def test_audit_prefers_a_pending_closure_despite_a_corrupt_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the binding error visible alongside the operation that holds this exact claim."""
    case = asyncio.run(_case(tmp_path, monkeypatch))
    prepared = asyncio.run(case.prepare())
    _claim_file(case, case.issue).write_text("{}", encoding="utf-8")
    [audit] = asyncio.run(audit_claims(repo_root=case.repo))
    assert audit.state == "closure_pending" and not audit.release_eligible
    assert audit.binding is None and audit.observations["error"]
    assert audit.observations["operation"] == prepared.operation_id
    assert "--action retry" in audit.observations["recovery"]
    assert f"--operation {prepared.operation_id}" in audit.observations["recovery"]
    assert prepared.operation_id in audit.observations["if_it_will_never_merge"]


def test_audit_and_binding_survive_a_corrupt_binding_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One unreadable binding is reported for its own claim; other claims stay auditable and bindable."""
    case = asyncio.run(_case(tmp_path, monkeypatch))
    assert asyncio.run(case.service.claim(case.excluded, _ACTOR))
    path = _claim_file(case, case.excluded)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    audits = {row.issue_id: row for row in asyncio.run(audit_claims(repo_root=case.repo))}
    assert audits[case.excluded].state == "unknown" and not audits[case.excluded].release_eligible
    assert "error" in audits[case.excluded].observations
    assert "recovery" not in audits[case.excluded].observations
    binding = audits[case.issue].binding
    assert binding is not None
    monkeypatch.setattr(issue_claims, "_probe_process", lambda candidate: "active")
    assert asyncio.run(issue_claims.bind_claim(repo_root=case.repo, binding=binding)) == binding


def test_audit_offers_no_release_when_an_operation_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A corrupt closure operation may own any claim, so claims are listed but none is releasable."""
    case = asyncio.run(_case(tmp_path, monkeypatch))
    monkeypatch.setattr(issue_claims, "_probe_binding", lambda binding: "inactive")
    [before] = asyncio.run(audit_claims(repo_root=case.repo))
    assert before.release_eligible

    async def broken(self: ClosureStore) -> closure_store.ClosureScan:
        raise ValueError("malformed closure operation")

    monkeypatch.setattr(ClosureStore, "scan", broken)
    audits = asyncio.run(audit_claims(repo_root=case.repo))
    assert [row.issue_id for row in audits] == [case.issue]
    assert not audits[0].release_eligible
    assert "recovery" not in audits[0].observations
    assert audits[0].observations["closure_storage_error"] == "malformed closure operation"


@pytest.mark.parametrize("failure", ["binding_lock", "database"])
def test_cli_prepare_waits_for_a_busy_resource(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], failure: str
) -> None:
    """A held lock is pending work: exit 4 with a report, and no operation that has lost its claim."""
    case = asyncio.run(_case(tmp_path, monkeypatch, inline=True))
    expected = asyncio.run(case.service.issue_expectation(case.issue))
    asyncio.run(_bind(case, expected, _INLINE))
    validation = _write(tmp_path, "validation.json", case.validation.model_dump_json())
    argv = ["--action", "prepare", "--worktree", str(case.worktree), "--index", str(case.index_path)]
    argv += ["--base", "origin/dev", "--validation-file", str(validation)]

    async def busy(self: LedgerService, issue_id: str) -> None:
        raise WikiStoreBusy(case.repo / "stale" / "ledger.db", "expectation", 1.0)

    capsys.readouterr()
    with monkeypatch.context() as held:
        if failure == "database":
            held.setattr(LedgerService, "issue_expectation", busy)
            code = close_resolved_issues.main(argv)
        else:
            with closure_store._locked(case.store._binding_lock_path(_claim_file(case, case.issue))):
                code = close_resolved_issues.main(argv)
    out = capsys.readouterr().out
    assert code == 4 and json.loads(out[out.index("{") :])["status"] == "pending"
    assert asyncio.run(case.store.pending()) == []
    prepared = asyncio.run(case.prepare())
    assert list(asyncio.run(case.store.load(prepared.operation_id))[0].expectations) == [case.issue]


def test_cli_audit_is_not_complete_when_an_operation_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A dead owner alone is a finished audit; with a corrupt operation beside it, the audit exits 4."""
    case = asyncio.run(_case(tmp_path, monkeypatch))
    monkeypatch.setattr(issue_claims, "_probe_binding", lambda binding: "inactive")
    argv = ["--action", "audit-claims", "--root", str(case.repo)]
    assert close_resolved_issues.main(argv) == 0

    async def broken(self: ClosureStore) -> closure_store.ClosureScan:
        raise ValueError("malformed closure operation")

    monkeypatch.setattr(ClosureStore, "scan", broken)
    capsys.readouterr()
    assert close_resolved_issues.main(argv) == 4
    out = capsys.readouterr().out
    report = json.loads(out[out.index("{") :])
    assert report["status"] == "pending" and report["audits"][0]["state"] == "inactive"


@pytest.mark.parametrize("problem", ["open", "oversized"])
def test_binding_that_could_not_be_read_back_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    """Never store a binding that the store itself rejects on the next read."""
    case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=None))
    issue = case.excluded if problem == "open" else case.issue
    expected = asyncio.run(case.service.issue_expectation(issue))
    monkeypatch.setattr(issue_claims, "_probe_process", lambda binding: "active")
    if problem == "oversized":
        asyncio.run(_bind(case, expected, "FEAT-900"))
        monkeypatch.setattr(issue_claims, "_supervisor_owns", lambda binding: True)
        monkeypatch.setattr(issue_claims, "_MANIFEST_LIMIT", 4)
    path = case.store._claim_path(issue, expected.lifecycle_event_id)
    original = path.read_bytes() if path.exists() else None
    binding = ClaimBinding(
        issue_id=issue,
        expectation=expected,
        execution_key="FEAT-900",
        host_id="h",
        boot_id=None,
        pid=1,
        process_start=None,
        tmux_session=None,
        tmux_pane=None,
        phase="launch_pending",
    )
    with pytest.raises(ValueError, match="claimed issue" if problem == "open" else "size limit"):
        asyncio.run(issue_claims.bind_claim(repo_root=case.repo, binding=binding))
    assert (path.read_bytes() if path.exists() else None) == original


@pytest.mark.asyncio
async def test_retry_pass_survives_a_sqlite_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:f7691ad40028: a database error on one operation leaves the other rows in the report."""
    case = await _case(tmp_path, monkeypatch)
    first = await case.prepare()
    index = json.loads(case.index_path.read_text(encoding="utf-8"))
    index["issue_resolutions"][case.issue]["reason"] = "A distinct retry operation"
    case.index_path.write_text(json.dumps(index), encoding="utf-8")
    second = await case.prepare()
    original_confirm = issue_closure.confirm_closure

    async def fail_one(*, operation_id: str, **kwargs: object) -> ClosureReceipt:
        """Raise a database error for the first operation only."""
        if operation_id == first.operation_id:
            raise sqlite3.OperationalError("disk I/O error")
        return await original_confirm(operation_id=operation_id, **kwargs)

    monkeypatch.setattr(issue_closure, "confirm_closure", fail_one)
    rows = {row["operation_id"]: row for row in await retry_report(repo_root=case.repo)}
    assert rows[first.operation_id] == {"operation_id": first.operation_id, "phase": "error", "error": "disk I/O error"}
    assert rows[second.operation_id]["phase"] == "pending_merge"
    with pytest.raises(sqlite3.OperationalError):
        await retry_closures(repo_root=case.repo)


@pytest.mark.parametrize(
    ("bound_to", "reason"), [(None, "claim_owner_unverified"), ("FEAT-901", "claim_bound_elsewhere")]
)
def test_claim_of_another_execution_is_never_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bound_to: str | None,
    reason: str,
) -> None:
    """issue:d992b81fbdd3, issue:6e61209ffe6d: no claim_actor, no own binding: exit 3 and nothing closes after merge."""
    case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=bound_to))
    _set_claim_actor(case, None)
    validation = _write(tmp_path, "validation.json", case.validation.model_dump_json())
    capsys.readouterr()
    code = close_resolved_issues.main(
        ["--action", "prepare", "--worktree", str(case.worktree), "--index", str(case.index_path)]
        + ["--base", "origin/dev", "--validation-file", str(validation)]
    )
    prepared = json.loads(capsys.readouterr().out)
    assert code == 3 and prepared["phase"] == "prepared" and not prepared.get("error_code")
    assert prepared["unowned_claims"] == {case.issue: reason}
    case.merge("ancestry")
    case.publish()
    for action in ("confirm", "retry"):
        code = close_resolved_issues.main(
            ["--action", action, "--root", str(case.repo), "--operation", prepared["operation_id"]]
        )
        report = json.loads(capsys.readouterr().out)
        assert code == 3
        row = report if action == "confirm" else report["receipts"][0]
        assert row["phase"] == "blocked" and row["error_code"] == "no_eligible_issues"
    assert case.close_events() == []
    assert asyncio.run(case.service.issue_expectation(case.issue)).status == "claimed"
