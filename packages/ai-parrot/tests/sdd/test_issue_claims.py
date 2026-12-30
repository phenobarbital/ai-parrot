"""FEAT-1031 regression coverage using temporary state only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, GuardedMutationResult, IssueExpectation
from parrot.sdd.scripts import issue_claims
from parrot.sdd.scripts.close_resolved_issues import main
from parrot.sdd.scripts.issue_claims import audit_claims, bind_claim, release_claim

ISSUE = "issue:aaaaaaaaaaaa"
REVISION = "bbbbbbbbbbbb"
ACTOR = "agent:test-owner"


def _expectation() -> IssueExpectation:
    """Build one synthetic claimed lifecycle revision."""
    return IssueExpectation(status="claimed", lifecycle_event_id=REVISION, claimed_by=ACTOR)


def _binding(*, phase: str = "running", pid: int = 1234) -> ClaimBinding:
    """Build one synthetic process binding."""
    return ClaimBinding(
        issue_id=ISSUE,
        expectation=_expectation(),
        execution_key="task:TASK-6473",
        host_id="test-host",
        boot_id="boot",
        pid=pid,
        process_start="start",
        tmux_session=None,
        tmux_pane=None,
        phase=phase,
    )


class _Lock:
    """Async no-op lock used to isolate policy from filesystem locking."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Store:
    """Small store double exposing only the verified ClosureStore seams."""

    def __init__(self, binding: ClaimBinding | None = None, pending: list[str] | None = None) -> None:
        self.binding = binding
        self.pending_ids = pending or []
        self.writes: list[ClaimBinding] = []

    def _binding_lock(self, _issue_id: str, _revision: str) -> _Lock:
        return _Lock()

    def _claim_path(self, _issue_id: str, _revision: str) -> Path:
        return Path("claim.json")

    def _read_binding(self, _path: Path) -> tuple[ClaimBinding, str]:
        if self.binding is None:
            raise FileNotFoundError
        return self.binding, "hash"

    def _write_binding(self, _path: Path, data: bytes, _expected_hash: str | None) -> None:
        self.writes.append(ClaimBinding.model_validate_json(data, strict=True))

    async def pending(self) -> list[str]:
        return self.pending_ids

    async def load(self, _operation_id: str) -> tuple[Any, Any]:
        raise AssertionError("pending closure was not expected in this test")

    async def bindings(self) -> list[ClaimBinding]:
        return [self.binding] if self.binding is not None else []


class _Service:
    """Ledger service double with explicit expectation and guarded result."""

    def __init__(self, expectation: IssueExpectation) -> None:
        self.expectation_value = expectation
        self.calls: list[dict[str, Any]] = []

    async def issue_expectation(self, _issue_id: str) -> IssueExpectation:
        return self.expectation_value

    async def active_issues(self) -> list[dict[str, str]]:
        return [{"issue_id": ISSUE, "status": "claimed"}]

    async def apply_guarded_resolution(self, issue_id: str, **kwargs: Any) -> GuardedMutationResult:
        self.calls.append({"issue_id": issue_id, **kwargs})
        return GuardedMutationResult(outcome="applied", event_id=REVISION, detail="released")


@pytest.fixture
def fake_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[_Service, _Store, Path]:
    """Install isolated service/store doubles rooted in pytest's temporary directory."""
    service = _Service(_expectation())
    store = _Store()
    monkeypatch.setattr(issue_claims, "_service_and_store", lambda _root: _async_pair(service, store))
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir()
    (ledger_dir / "ledger.db").write_bytes(b"")
    (ledger_dir / "events.jsonl").write_bytes(b"")
    monkeypatch.setattr(issue_claims, "_storage", lambda _root: (tmp_path, ledger_dir, store))
    monkeypatch.setattr(issue_claims.LedgerService, "from_root", lambda _root: service)
    monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: "inactive")
    monkeypatch.setattr(issue_claims, "_probe_tmux", lambda _binding: None)
    return service, store, tmp_path


async def _async_pair(service: _Service, store: _Store) -> tuple[_Service, Path, _Store]:
    """Return a service/store pair from the async fixture hook."""
    return service, Path("ledger"), store


class TestClaimRecovery:
    """Exercise the acceptance boundaries owned by this task."""

    @pytest.mark.asyncio
    async def test_activity_identity(
        self, fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PID reuse, reboot, foreign hosts and missing bindings never imply inactivity."""
        _service, store, root = fake_runtime
        store.binding = _binding()
        monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: "unknown")
        audits = await audit_claims(repo_root=root)
        assert audits[0].state == "unknown"
        assert not audits[0].release_eligible
        store.binding = None
        audits = await audit_claims(repo_root=root)
        assert audits[0].state == "unknown"
        assert not audits[0].release_eligible

    @pytest.mark.asyncio
    async def test_voluntary_withdrawal(self, fake_runtime: tuple[_Service, _Store, Path]) -> None:
        """Only a verified running owner can withdraw before delegation."""
        service, store, root = fake_runtime
        store.binding = _binding()
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(issue_claims, "_supervisor_owns", lambda _binding: True)
        result = await release_claim(
            repo_root=root,
            issue_id=ISSUE,
            expected_revision=REVISION,
            reason="owner cancelled before delegation",
            owner_binding=store.binding,
        )
        assert result.outcome == "applied"
        assert service.calls[0]["action"] == "unclaim"

        store.binding = _binding(phase="handed_off")
        blocked = await release_claim(
            repo_root=root,
            issue_id=ISSUE,
            expected_revision=REVISION,
            reason="copied owner file",
            owner_binding=store.binding,
        )
        assert blocked.outcome == "conflict"
        assert blocked.detail == "owner_binding_not_running"
        monkeypatch.undo()

    @pytest.mark.asyncio
    async def test_handoff_and_release_race(self, fake_runtime: tuple[_Service, _Store, Path]) -> None:
        """Handoff-pending bindings cannot cross the binding-then-ledger release lock."""
        _service, store, root = fake_runtime
        store.binding = _binding(phase="launch_pending")
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: "active")
        bound = await bind_claim(repo_root=root, binding=store.binding)
        assert bound.phase == "launch_pending"
        assert store.writes
        monkeypatch.undo()
        result = await release_claim(
            repo_root=root,
            issue_id=ISSUE,
            expected_revision=REVISION,
            reason="recover abandoned claim",
        )
        assert result.outcome == "conflict"
        assert result.detail == "handoff_pending"

    @pytest.mark.asyncio
    async def test_pending_and_reviewed_override(self, fake_runtime: tuple[_Service, _Store, Path]) -> None:
        """Reviewed orphan may release an unbound claim, but active ownership still wins."""
        service, store, root = fake_runtime
        store.binding = None
        reviewed = await release_claim(
            repo_root=root,
            issue_id=ISSUE,
            expected_revision=REVISION,
            reason="operator reviewed legacy claim",
            reviewed_orphan=True,
        )
        assert reviewed.outcome == "applied"
        assert service.calls

        store.binding = _binding()
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(issue_claims, "_probe_binding", lambda _binding: "active")
        active = await release_claim(
            repo_root=root,
            issue_id=ISSUE,
            expected_revision=REVISION,
            reason="operator reviewed active claim",
            reviewed_orphan=True,
        )
        assert active.outcome == "conflict"
        assert active.detail == "active_owner"
        monkeypatch.undo()

    def test_claim_cli_dry_run_and_owner_mode_validation(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Claim actions use one JSON report and reject conflicting recovery modes before mutation."""
        binding_file = tmp_path / "binding.json"
        binding_file.write_text(json.dumps(_binding().model_dump(mode="json")), encoding="utf-8")
        root = str(tmp_path)

        assert main(["--action", "bind-claim", "--root", root, "--binding-file", str(binding_file), "--dry-run"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "would-bind"

        assert (
            main(
                [
                    "--action",
                    "release-claim",
                    "--root",
                    root,
                    "--issue",
                    ISSUE,
                    "--expected-revision",
                    REVISION,
                    "--reason",
                    "review",
                    "--reviewed-orphan",
                    "--owner-binding",
                    str(binding_file),
                ]
            )
            == 2
        )
        assert json.loads(capsys.readouterr().out)["status"] == "invalid"
