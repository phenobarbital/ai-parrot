"""FEAT-1031 regression coverage using temporary state only."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.closure_store import ClosureScan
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
        self.unreadable: dict[str, str] = {}
        self.writes: list[ClaimBinding] = []
        self.expected_hashes: list[str | None] = []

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
        self.expected_hashes.append(_expected_hash)

    async def scan(self) -> ClosureScan:
        """Return the readable entries separately from corrupt entries."""
        return ClosureScan(
            operations={operation_id: await self.load(operation_id) for operation_id in self.pending_ids},
            unreadable=self.unreadable,
        )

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


@pytest.mark.parametrize(
    ("pane", "stdout"),
    [
        ("%bogus", "%4 0 worker\n"),
        ("%3", "not a pane\n"),
        ("%3", "%3 0 worker\n%4 2 unrelated\n"),
        ("%3", "%4 0 \n"),
    ],
)
def test_malformed_tmux_data_is_unknown(monkeypatch: pytest.MonkeyPatch, pane: str, stdout: str) -> None:
    """Malformed input invalidates the pane observation, even after a matching line."""
    binding = _binding().model_copy(update={"tmux_session": "worker", "tmux_pane": pane})
    result = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")
    monkeypatch.setattr(issue_claims.subprocess, "run", lambda *_args, **_kwargs: result)
    assert issue_claims._probe_tmux(binding) == "unknown"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "write", "read"])
async def test_claim_and_bind_records_the_caller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str | None
) -> None:
    """The real ledger and binding agree on the revision, including after a write failure."""
    monkeypatch.setattr(issue_claims, "in_sandbox", lambda: False)
    service = issue_claims.LedgerService.from_root(tmp_path)
    issue = await service.open_issue("synthetic claim", "body", discovered_from="spec:FEAT-10", actor=ACTOR)
    _, _, store = issue_claims._storage(tmp_path)
    pid = os.getpid()
    args = dict(repo_root=tmp_path, issue_id=issue, actor=ACTOR, execution_key="FEAT-10", supervisor_pid=pid)
    read_expectation = issue_claims.LedgerService.issue_expectation
    if failure == "write":

        def fail_write(*_args: object) -> None:
            raise OSError("binding write failed")

        monkeypatch.setattr(type(store), "_write_binding", fail_write)
    elif failure == "read":

        async def fail_read(*_args: object) -> IssueExpectation:
            raise OSError("ledger index read failed")

        monkeypatch.setattr(issue_claims.LedgerService, "issue_expectation", fail_read)
    if failure is not None:
        with pytest.raises(RuntimeError, match="unbound") as error:
            await issue_claims.claim_and_bind(**args)
        expectation = await read_expectation(service, issue)
        assert expectation.claimed_by == ACTOR
        assert expectation.lifecycle_event_id in str(error.value)
        assert not store._claim_path(issue, expectation.lifecycle_event_id).exists()
    else:
        binding = await issue_claims.claim_and_bind(**args)
        assert binding is not None
        assert binding.expectation == await service.issue_expectation(issue)
        assert binding.expectation.claimed_by == ACTOR
        assert binding.pid == pid
        assert binding.process_start == issue_claims._process_start(pid)
        assert binding.phase == "running"
        path = store._claim_path(issue, binding.expectation.lifecycle_event_id)
        assert store._read_binding(path)[0] == binding
        assert await issue_claims.claim_and_bind(**args) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("revision_known", [True, False], ids=["write-failure", "read-and-history-failure"])
async def test_claim_and_bind_raises_unbound_claim_error_with_revision(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, revision_known: bool
) -> None:
    """Expose the post-claim failure and the revision when it can be read."""
    monkeypatch.setattr(issue_claims, "in_sandbox", lambda: False)
    service = issue_claims.LedgerService.from_root(tmp_path)
    issue = await service.open_issue("synthetic claim", "body", discovered_from="spec:FEAT-10", actor=ACTOR)
    _, _, store = issue_claims._storage(tmp_path)

    def fail_write(*_args: object) -> None:
        """Fail after the claim expectation has been read."""
        raise OSError("binding write failed")

    async def fail_read(*_args: object) -> None:
        """Make the claim revision unavailable through either read path."""
        raise OSError("ledger read failed")

    with monkeypatch.context() as patch:
        if revision_known:
            patch.setattr(type(store), "_write_binding", fail_write)
        else:
            patch.setattr(issue_claims.LedgerService, "issue_expectation", fail_read)
            patch.setattr(issue_claims.LedgerService, "issue_history", fail_read)
        with pytest.raises(issue_claims.UnboundClaimError) as error:
            await issue_claims.claim_and_bind(
                repo_root=tmp_path, issue_id=issue, actor=ACTOR, execution_key="FEAT-10", supervisor_pid=os.getpid()
            )

    expectation = await service.issue_expectation(issue)
    revision = expectation.lifecycle_event_id if revision_known else None
    detail = "binding write failed" if revision_known else "ledger read failed"
    assert expectation.status == "claimed"
    assert expectation.claimed_by == ACTOR
    assert not store._claim_path(issue, expectation.lifecycle_event_id).exists()
    assert isinstance(error.value, RuntimeError)
    assert error.value.issue_id == issue
    assert error.value.revision == revision
    assert error.value.detail == detail
    assert str(error.value) == (
        f"claim conflict: claim {issue} exists but is unbound (revision {revision or 'unknown'}): {detail}"
    )


@pytest.mark.asyncio
async def test_foreign_supervisor_claims_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A positively live child PID does not authorize a claim by its parent."""
    monkeypatch.setattr(issue_claims, "in_sandbox", lambda: False)
    service = issue_claims.LedgerService.from_root(tmp_path)
    issue = await service.open_issue("synthetic claim", "body", discovered_from="spec:FEAT-10", actor=ACTOR)
    before = await service.issue_expectation(issue)
    with subprocess.Popen(["sleep", "30"]) as foreign:
        try:
            with pytest.raises(ValueError, match="supervisor"):
                await issue_claims.claim_and_bind(
                    repo_root=tmp_path, issue_id=issue, actor=ACTOR, execution_key="FEAT-10", supervisor_pid=foreign.pid
                )
        finally:
            foreign.terminate()
    assert await service.issue_expectation(issue) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("execution_key", "directory", "refusal"),
    [
        ("FEAT-10", "feat-FEAT-10-own", None),
        ("BRIEF-NAV-10", "fix-NAV-10-own", None),
        ("BRIEF-NAV-10", "hotfix-NAV-10-own", None),
        ("FEAT-10", "feat-FEAT-10-own", "active supervisor owns claim"),
        ("FEAT-10", "feat-FEAT-101-foreign", "execution"),
        ("BRIEF-NAV-10", "fix-NAV-101-foreign", "execution"),
        ("FEAT-10", "feat-FEAT-10-unregistered", "registered"),
        ("FEAT-10", "feat-FEAT-10-own", "live worker session"),
        ("FEAT-10", "feat-FEAT-10-own", "revision"),
        ("FEAT-10", "feat-FEAT-10-own", "phase"),
        ("FEAT-10", "feat-FEAT-10-own", "active launcher"),
        ("FEAT-10", "feat-FEAT-10-own", "live pane"),
        ("FEAT-10", "feat-FEAT-10-own", "worktree changed"),
    ],
)
async def test_adopt_worker_accepts_only_its_own_live_worktree(
    fake_runtime: tuple[_Service, _Store, Path],
    monkeypatch: pytest.MonkeyPatch,
    execution_key: str,
    directory: str,
    refusal: str | None,
) -> None:
    """Only a live pane within the named execution's registered worktree can take the handoff."""
    from parrot.flows.dev_loop import feature_launcher

    service, store, root = fake_runtime
    store.binding = _binding(phase="running" if refusal == "phase" else "launch_pending").model_copy(
        update={"execution_key": execution_key}
    )
    if refusal == "revision":
        service.expectation_value = _expectation().model_copy(update={"lifecycle_event_id": "c" * 12})
    active_owner = refusal == "active supervisor owns claim"
    launcher_probe = "active" if refusal == "active launcher" or active_owner else "inactive"
    monkeypatch.setattr(issue_claims, "_probe_process", lambda _binding: launcher_probe)
    monkeypatch.setattr(issue_claims, "_supervisor_owns", lambda _binding: active_owner)
    worker = root / directory
    worker.mkdir()
    monkeypatch.setattr(feature_launcher, "resolve_primary_checkout", lambda path: path)
    sessions = [] if refusal == "live worker session" else ["sdd-worker"]
    monkeypatch.setattr(feature_launcher, "live_worker_sessions", lambda _primary: sessions)
    monkeypatch.setattr(feature_launcher, "_session_path", lambda _session: worker)
    worktrees = [root] if refusal == "registered" else [root, worker]
    monkeypatch.setattr(feature_launcher, "_worktree_paths", lambda _primary: worktrees)
    monkeypatch.setattr(issue_claims, "_process_start", lambda _pid: "worker-start")
    monkeypatch.setattr(issue_claims, "_local_boot_id", lambda: "worker-boot")
    pane_dead = 1 if refusal == "live pane" else 0
    pane_worktree = root if refusal == "worktree changed" else worker
    result = subprocess.CompletedProcess([], 0, stdout=f"%3 {pane_dead} 4321 sdd-worker\n{pane_worktree}\n", stderr="")
    monkeypatch.setattr(issue_claims.subprocess, "run", lambda *_args, **_kwargs: result)
    args = dict(
        repo_root=root, issue_id=ISSUE, expected_revision=REVISION, tmux_session="sdd-worker", reason="reviewed"
    )
    if refusal is not None and not active_owner:
        with pytest.raises(ValueError, match=f"conflict.*{refusal}"):
            await issue_claims.adopt_worker(**args)
        assert not store.writes
    else:
        binding = await issue_claims.adopt_worker(**args)
        assert store.writes == [binding]
        assert store.expected_hashes == ["hash"]
        assert binding.expectation == _expectation()
        assert binding.execution_key == execution_key
        assert (binding.phase, binding.tmux_session, binding.tmux_pane) == ("handed_off", "sdd-worker", "%3")
        assert (binding.pid, binding.process_start, binding.boot_id) == (4321, "worker-start", "worker-boot")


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


def test_unbound_claim_cannot_be_bound(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A live process cannot take an unbound claim using the audit's public expectation."""
    monkeypatch.delenv("PARROT_SDD_SANDBOX_BACKEND", raising=False)
    service = issue_claims.LedgerService.from_root(tmp_path)
    issue = asyncio.run(service.open_issue("unbound claim", "body", discovered_from="spec:FEAT-10", actor=ACTOR))
    assert asyncio.run(service.claim(issue, ACTOR))

    def report() -> dict:
        """Decode the CLI report even when ledger initialization emitted a banner."""
        out = capsys.readouterr().out
        return json.loads(out[out.index("{") :])

    assert main(["--action", "audit-claims", "--root", str(tmp_path)]) == 4
    [audit] = report()["audits"]
    assert audit["binding"] is None
    _, _, store = issue_claims._storage(tmp_path)
    binding_file = tmp_path / "detached.json"
    payload = _binding().model_dump(mode="json")
    payload.update(
        issue_id=issue,
        expectation=audit["expectation"],
        pid=os.getpid(),
        host_id=audit["observations"]["host"],
        boot_id=issue_claims._local_boot_id(),
        process_start=issue_claims._process_start(os.getpid()),
    )
    binding_file.write_text(json.dumps(payload))
    assert main(["--action", "bind-claim", "--root", str(tmp_path), "--binding-file", str(binding_file)]) == 3
    assert "only --action claim" in report()["error"]
    assert not store._claim_path(issue, audit["expectation"]["lifecycle_event_id"]).exists()
    assert asyncio.run(service.issue_expectation(issue)).model_dump(mode="json") == audit["expectation"]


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
        await issue_claims.claim_and_bind(
            repo_root=root, issue_id=ISSUE, actor=ACTOR, execution_key="FEAT-10", supervisor_pid=os.getpid()
        )
    with pytest.raises(PermissionError):
        await bind_claim(repo_root=root, binding=store.binding)
    with pytest.raises(PermissionError):
        await issue_claims.adopt_worker(
            repo_root=root, issue_id=ISSUE, expected_revision=REVISION, tmux_session="sdd-worker", reason="reviewed"
        )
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
async def test_unreadable_operation_stays_visible_and_blocks_release(
    fake_runtime: tuple[_Service, _Store, Path],
) -> None:
    """One corrupt record cannot hide a valid closure or permit a release."""
    service, store, root = fake_runtime
    root = root / "repo's worktree"
    store.binding = _binding()
    operation_id = "a" * 64
    store.pending_ids = [operation_id]
    store.unreadable = {"operations/corrupt": "malformed manifest"}

    async def load(_operation_id: str) -> tuple[Any, Any]:
        return SimpleNamespace(expectations={ISSUE: _expectation()}), SimpleNamespace(phase="pending_merge")

    store.load = load
    [audit] = await audit_claims(repo_root=root)
    assert audit.state == "closure_pending"
    assert audit.observations["operation"] == operation_id
    assert "operations/corrupt" in audit.observations["closure_storage_error"]
    for action in ("recovery", "if_it_will_never_merge"):
        command = shlex.split(audit.observations[action])
        assert command[command.index("--root") + 1] == str(root)

    store.pending_ids = []
    with pytest.raises(ValueError, match="operations/corrupt"):
        await release_claim(repo_root=root, issue_id=ISSUE, expected_revision=REVISION, reason="reviewed")
    assert not service.calls

    store.unreadable = {}
    [audit] = await audit_claims(repo_root=root)
    command = shlex.split(audit.observations["recovery"])
    assert command[command.index("--root") + 1] == str(root)


def test_audit_reports_an_unreadable_operation_in_real_storage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The existing audit command reports pending when the real scan finds a corrupt operation."""
    monkeypatch.setattr(issue_claims, "in_sandbox", lambda: False)
    monkeypatch.setattr(issue_claims, "_probe_binding", lambda _binding: "inactive")
    service = issue_claims.LedgerService.from_root(tmp_path)
    issue = asyncio.run(service.open_issue("synthetic claim", "body", discovered_from="spec:FEAT-10", actor=ACTOR))
    asyncio.run(
        issue_claims.claim_and_bind(
            repo_root=tmp_path, issue_id=issue, actor=ACTOR, execution_key="FEAT-10", supervisor_pid=os.getpid()
        )
    )
    _, directory, _ = issue_claims._storage(tmp_path)
    (directory / "closure" / "operations" / "corrupt").mkdir(parents=True)
    assert main(["--action", "audit-claims", "--root", str(tmp_path)]) == 4
    [audit] = json.loads(capsys.readouterr().out)["audits"]
    assert not audit["release_eligible"]
    assert "operations/corrupt" in audit["observations"]["closure_storage_error"]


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
