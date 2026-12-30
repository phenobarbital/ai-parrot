"""FEAT-1031 regression coverage using temporary state only."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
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
    monkeypatch.setattr(issue_claims, "in_sandbox", lambda: False)
    monkeypatch.setattr(issue_claims, "_service_and_store", lambda _root: _async_pair(service, store))
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir()
    (ledger_dir / "ledger.db").write_bytes(b"")
    (ledger_dir / "events.jsonl").write_bytes(b"")
    monkeypatch.setattr(issue_claims, "_storage", lambda _root: (tmp_path, ledger_dir, store))
    monkeypatch.setattr(issue_claims.LedgerService, "from_root", lambda _root: service)
    monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: "inactive")
    monkeypatch.setattr(issue_claims, "_probe_tmux", lambda _binding: None)
    monkeypatch.setattr(issue_claims, "_in_initial_pid_namespace", lambda: True)
    return service, store, tmp_path


async def _async_pair(service: _Service, store: _Store) -> tuple[_Service, Path, _Store]:
    """Return a service/store pair from the async fixture hook."""
    return service, Path("ledger"), store


@pytest.mark.parametrize(
    ("returncode", "stdout", "expected"),
    [
        (1, "", "unknown"),
        (0, "%3 0 worker\n", "active"),
        (0, "%3 1 worker\n", "inactive"),
        (0, "%4 0 worker\n", "inactive"),
    ],
)
def test_tmux_probe_treats_an_unreachable_server_as_unknown(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str, expected: str
) -> None:
    """Only a successful pane listing can report a pane as gone."""
    binding = _binding().model_copy(update={"tmux_session": "worker", "tmux_pane": "%3"})
    done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")
    monkeypatch.setattr(issue_claims.subprocess, "run", lambda *_args, **_kwargs: done)
    assert issue_claims._probe_tmux(binding) == expected


@pytest.mark.asyncio
async def test_live_owner_binding_is_not_replaced(
    fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process cannot take over a running binding of the same revision."""
    _service, store, root = fake_runtime
    store.binding = _binding()
    monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: "active")
    with pytest.raises(ValueError, match="replace another owner"):
        await bind_claim(repo_root=root, binding=_binding(pid=4321))
    assert not store.writes


@pytest.mark.asyncio
async def test_dead_delegated_claim_can_be_released(fake_runtime: tuple[_Service, _Store, Path]) -> None:
    """A handed-off binding with no live process is positively inactive."""
    service, store, root = fake_runtime
    store.binding = _binding(phase="handed_off")
    result = await release_claim(repo_root=root, issue_id=ISSUE, expected_revision=REVISION, reason="worker is gone")
    assert result.outcome == "applied"
    assert service.calls[0]["action"] == "unclaim"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phase", "owner"), [("running", "active"), ("launch_pending", "active"), ("launch_pending", "inactive")]
)
async def test_possibly_live_owner_is_not_taken_over_by_a_phase_change(
    fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch, phase: str, owner: str
) -> None:
    """Even a dead launcher may have a live worker that a stranger cannot take over."""
    _service, store, root = fake_runtime
    store.binding = _binding(phase=phase)
    monkeypatch.setattr(issue_claims, "_probe_process", lambda binding: owner if binding == store.binding else "active")
    monkeypatch.setattr(issue_claims, "_supervisor_owns", lambda _binding: False)
    with pytest.raises(ValueError, match="may be live"):
        await bind_claim(repo_root=root, binding=_binding(phase="handed_off", pid=4321))
    assert not store.writes


@pytest.mark.asyncio
async def test_sandbox_cannot_bind_or_release(
    fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A private PID namespace must not be read as an inactive owner."""
    service, store, root = fake_runtime
    store.binding = _binding()
    monkeypatch.setattr(issue_claims, "in_sandbox", lambda: True)
    assert issue_claims._probe_binding(store.binding) == "unknown"
    with pytest.raises(PermissionError):
        await bind_claim(repo_root=root, binding=store.binding)
    with pytest.raises(PermissionError):
        await release_claim(repo_root=root, issue_id=ISSUE, expected_revision=REVISION, reason="x")
    assert not service.calls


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


@pytest.mark.parametrize(("revision", "blocks"), [(REVISION, True), ("f" * len(REVISION), False)])
def test_only_an_operation_for_this_claim_revision_blocks(
    fake_runtime: tuple[_Service, _Store, Path], revision: str, blocks: bool
) -> None:
    """issue:916fadcfe056: an operation prepared for an earlier claim does not hold the current one."""
    _, store, root = fake_runtime
    store.binding = _binding()
    store.pending_ids = ["a" * 64]
    old = IssueExpectation(status="claimed", lifecycle_event_id=revision, claimed_by=ACTOR)

    async def load(_operation_id: str) -> tuple[Any, Any]:
        return SimpleNamespace(expectations={ISSUE: old}), SimpleNamespace(phase="pending_merge")

    store.load = load
    [audit] = asyncio.run(issue_claims.audit_claims(repo_root=root))
    assert (audit.state == "closure_pending") is blocks
    assert asyncio.run(issue_claims._pending_closure(store, ISSUE, REVISION)) == (["a" * 64] if blocks else [])


@pytest.mark.asyncio
async def test_private_pid_namespace_never_proves_inactivity(
    fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """issue:a46484fc3106: an owner invisible from a private PID namespace is unknown, not gone."""
    _service, store, root = fake_runtime
    store.binding = _binding(phase="handed_off")
    monkeypatch.setattr(issue_claims, "_in_initial_pid_namespace", lambda: False)
    result = await release_claim(repo_root=root, issue_id=ISSUE, expected_revision=REVISION, reason="looks dead")
    assert result.detail == "owner_identity_unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize(("probe", "outcome"), [("inactive", "applied"), ("active", "conflict")])
async def test_failed_launch_needs_a_reviewed_release(
    fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch, probe: str, outcome: str
) -> None:
    """issue:47088ac7f341: launch_pending yields only to a reviewed release of a supervisor not seen alive."""
    _service, store, root = fake_runtime
    store.binding = _binding(phase="launch_pending")
    monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: probe)
    [audit] = await audit_claims(repo_root=root)
    assert audit.state == "handoff_pending" and not audit.release_eligible
    assert "tmux ls" in audit.observations["before_releasing"]
    assert "--reviewed-orphan" in audit.observations["if_the_launch_failed"]
    arguments = {"repo_root": root, "issue_id": ISSUE, "expected_revision": REVISION, "reason": "launch failed"}
    assert (await release_claim(**arguments)).detail == "handoff_pending"
    assert (await release_claim(**arguments, reviewed_orphan=True)).outcome == outcome


@pytest.mark.asyncio
@pytest.mark.parametrize("owns", [True, False])
async def test_only_the_supervisor_renames_the_execution_of_a_running_claim(
    fake_runtime: tuple[_Service, _Store, Path], monkeypatch: pytest.MonkeyPatch, owns: bool
) -> None:
    """issue:5b8adf51723e: an SDD-lane claim is bound at once and later moved to its FEAT id."""
    _service, store, root = fake_runtime
    store.binding = _binding()
    renamed = store.binding.model_copy(update={"execution_key": "FEAT-900"})
    monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: "active")
    monkeypatch.setattr(issue_claims, "_supervisor_owns", lambda _binding: owns)
    # Isolate the same-phase guard from the later check for a possibly live owner.
    monkeypatch.setattr(issue_claims, "_probe_binding", lambda _binding: "inactive")
    if owns:
        assert (await bind_claim(repo_root=root, binding=renamed)).execution_key == "FEAT-900"
        assert store.writes == [renamed]
        with pytest.raises(ValueError, match="same phase"):
            await bind_claim(repo_root=root, binding=renamed.model_copy(update={"pid": 4321}))
    else:
        with pytest.raises(ValueError, match="same phase"):
            await bind_claim(repo_root=root, binding=renamed)
        assert not store.writes
