"""Conservative host activity audit and explicit guarded claim recovery."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shlex
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from parrot.knowledge.wiki.ledger.closure_store import _MANIFEST_LIMIT, ClosureStore, _json_bytes
from parrot.knowledge.wiki.ledger.resolution_models import ClaimAudit, ClaimBinding, GuardedMutationResult
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.sdd.scripts.worktree_sync import in_sandbox

logger = logging.getLogger(__name__)

_Probe = Literal["active", "inactive", "unknown"]
_MAX_ANCESTORS = 32
_TMUX_TIMEOUT = 5
_CLAIM_REASON_LIMIT = 4096
#: Inode of the kernel's initial PID namespace (PROC_PID_INIT_INO).
_INITIAL_PID_NAMESPACE = 0xEFFFFFFC


def _storage(repo_root: Path) -> tuple[Path, Path, ClosureStore]:
    """Resolve the shared ledger storage without creating any records."""
    from parrot.sdd.scripts.issue_closure import _storage as resolve_storage

    return resolve_storage(repo_root)


def _binding_bytes(binding: ClaimBinding) -> bytes:
    """Return canonical bytes for a validated binding."""
    return _json_bytes(binding.model_dump(mode="json"))


def _local_boot_id() -> str | None:
    """Read the Linux boot identity, returning unknown on unsupported hosts."""
    try:
        value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return value or None


def _process_start(pid: int) -> str | None:
    """Read the kernel process start token without exposing command lines."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    except FileNotFoundError:
        return "__absent__"
    except (OSError, UnicodeError):
        return None
    closing = raw.rfind(")")
    if closing < 0:
        return None
    fields = raw[closing + 2 :].split()
    if len(fields) <= 19:
        return None
    return fields[19]


def _process_parent(pid: int) -> int | None:
    """Read one process parent ID from the bounded stat record."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return None
    closing = raw.rfind(")")
    if closing < 0:
        return None
    fields = raw[closing + 2 :].split()
    if not fields:
        return None
    try:
        return int(fields[1])
    except (TypeError, ValueError):
        return None


def _probe_process(binding: ClaimBinding) -> _Probe:
    """Compare host, boot, PID and start token with a process identity."""
    if binding.host_id != socket.gethostname():
        return "unknown"
    if binding.pid is None or binding.process_start is None or binding.boot_id is None:
        return "unknown"
    boot_id = _local_boot_id()
    if boot_id is None or boot_id != binding.boot_id:
        return "unknown"
    start = _process_start(binding.pid)
    if start == "__absent__":
        return "inactive"
    if start is None:
        return "unknown"
    return "active" if start == binding.process_start else "unknown"


def _in_initial_pid_namespace() -> bool:
    """Tell whether an unseen PID really means a dead process on this host."""
    try:
        return os.stat("/proc/self/ns/pid").st_ino == _INITIAL_PID_NAMESPACE
    except OSError:
        return False


def _tmux_output(*args: str) -> str | None:
    """Return the output of a bounded tmux observation, or None on failure."""
    try:
        result = subprocess.run(
            ["tmux", *args],
            capture_output=True,
            check=False,
            text=True,
            timeout=_TMUX_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    # A failed listing (denied socket, other TMUX_TMPDIR, no server) observes nothing.
    return result.stdout if result.returncode == 0 else None


def _probe_tmux(binding: ClaimBinding) -> _Probe | None:
    """Probe an explicitly bound tmux pane with a bounded argument-array call."""
    if binding.tmux_session is None and binding.tmux_pane is None:
        return None
    if binding.tmux_session is None or binding.tmux_pane is None:
        return "unknown"
    if not re.fullmatch(r"%[0-9]+", binding.tmux_pane):
        return "unknown"
    listing = _tmux_output("list-panes", "-a", "-F", "#{pane_id} #{pane_dead} #{session_name}")
    if listing is None:
        return "unknown"
    state: _Probe = "inactive"
    for line in listing.splitlines():
        pane = re.fullmatch(r"(%[0-9]+) ([01]) (.+)", line)
        if pane is None or not pane[3].strip():
            return "unknown"
        if (pane[1], pane[3]) == (binding.tmux_pane, binding.tmux_session) and pane[2] == "0":
            state = "active"
    return state


def _probe_binding(binding: ClaimBinding) -> _Probe:
    """Combine process and pane observations conservatively."""
    # A sandbox has its own PID namespace, so a live host owner looks absent from inside it.
    if in_sandbox():
        return "unknown"
    process = _probe_process(binding)
    pane = _probe_tmux(binding)
    if process == "active" or pane == "active":
        return "active"
    if process == "unknown" or pane == "unknown":
        return "unknown"
    # Any sandbox or container with its own PID namespace cannot prove a host owner is gone.
    return "inactive" if _in_initial_pid_namespace() else "unknown"


def _supervisor_owns(binding: ClaimBinding) -> bool:
    """Verify the invoking process is the bound supervisor or one of its ancestors."""
    if _probe_process(binding) != "active" or binding.pid is None:
        return False
    current = os.getpid()
    for _ in range(_MAX_ANCESTORS):
        if current == binding.pid:
            return True
        parent = _process_parent(current)
        if parent is None or parent == current or parent <= 1:
            return False
        current = parent
    return False


def _validate_reason(reason: str) -> str:
    """Validate the bounded operator reason used in a guarded event."""
    if not isinstance(reason, str) or not reason.strip() or reason != reason.strip():
        raise ValueError("release reason must be nonempty and trimmed")
    if len(reason) > _CLAIM_REASON_LIMIT:
        raise ValueError("release reason exceeds size limit")
    return reason


def _operation_id(issue_id: str, revision: str, reason: str, mode: str) -> str:
    """Derive a stable guarded operation identity for idempotent retries."""
    value = f"claim-release\0{mode}\0{issue_id}\0{revision}\0{reason}".encode("utf-8")
    return hashlib.sha256(value).hexdigest()


async def _service_and_store(repo_root: Path) -> tuple[LedgerService, Path, ClosureStore]:
    """Open the shared service and its already-resolved claim store."""
    shared, directory, store = await asyncio.to_thread(_storage, repo_root)
    service = await asyncio.to_thread(LedgerService.from_root, shared)
    return service, directory, store


async def _pending_closure(store: ClosureStore, issue_id: str, revision: str) -> list[str]:
    """Return pending closure operations that can still apply to this exact claim revision."""
    scan = await store.scan()
    closure_error = _unreadable_operations(scan.unreadable)
    if closure_error is not None:
        raise ValueError(f"pending closure storage is unreadable: {closure_error}")
    result: list[str] = []
    for operation_id, (intent, receipt) in scan.operations.items():
        if receipt.phase in {"complete", "blocked", "superseded"}:
            continue
        expected = intent.expectations.get(issue_id)
        if expected is not None and expected.lifecycle_event_id == revision:
            result.append(operation_id)
    return result


def _unreadable_operations(unreadable: dict[str, str]) -> str | None:
    """Describe unreadable operations, any of which may hold any claim."""
    operations = {path: error for path, error in unreadable.items() if path.startswith("operations/")}
    return _json_bytes(operations).decode("utf-8") if operations else None


class UnboundClaimError(RuntimeError):
    """Raised when ``claim_and_bind`` claimed an issue but failed to persist its first binding."""

    def __init__(self, *, issue_id: str, revision: str | None, detail: str) -> None:
        """Store the issue ID, claim revision when known, and failure detail."""
        self.issue_id = issue_id
        self.revision = revision
        self.detail = detail
        super().__init__(
            f"claim conflict: claim {issue_id} exists but is unbound "
            f"(revision {revision or 'unknown'}): {detail}"
        )


async def claim_and_bind(
    *, repo_root: Path, issue_id: str, actor: str, execution_key: str, supervisor_pid: int
) -> ClaimBinding | None:
    """Claim an open issue for a verified ancestor process and write its first binding.

    Returns ``None`` when the issue is not open. Nothing is claimed for a process that is not an ancestor.

    Raises:
        UnboundClaimError: The ledger claim succeeded but its first binding failed.
    """
    if in_sandbox():
        raise PermissionError("Claiming with a binding requires the host.")
    # Validate all caller input before the ledger write. Only a real claim revision is ever persisted.
    binding = ClaimBinding.model_validate(
        {
            "issue_id": issue_id,
            "expectation": {"status": "claimed", "lifecycle_event_id": "0" * 12, "claimed_by": actor},
            "execution_key": execution_key,
            "host_id": socket.gethostname(),
            "boot_id": await asyncio.to_thread(_local_boot_id),
            "pid": supervisor_pid,
            "process_start": await asyncio.to_thread(_process_start, supervisor_pid),
            "tmux_session": None,
            "tmux_pane": None,
            "phase": "running",
        },
        strict=True,
    )
    if not await asyncio.to_thread(_supervisor_owns, binding):
        raise ValueError("claim binding conflict: supervisor is not the caller or a live ancestor")
    service, _, store = await _service_and_store(repo_root)
    if not await service.claim(issue_id, actor):
        return None

    revision = None
    try:
        expectation = await service.issue_expectation(issue_id)
        if expectation.status != "claimed" or expectation.claimed_by != actor:
            raise ValueError("claim binding conflict: claimant changed")
        revision = expectation.lifecycle_event_id
        binding = binding.model_copy(update={"expectation": expectation})
        data = _binding_bytes(binding)
        if len(data) > _MANIFEST_LIMIT:
            raise ValueError("claim binding exceeds size limit")
        async with store._binding_lock(issue_id, revision):
            if await service.issue_expectation(issue_id) != expectation:
                raise ValueError("claim binding conflict: claim revision changed")
            path = store._claim_path(issue_id, revision)
            await asyncio.to_thread(store._write_binding, path, data, None)
    except Exception as exc:
        if revision is None:
            # The durable log can identify this run's claim even when the index cannot be read.
            try:
                history = await service.issue_history(issue_id)
                revision = next(
                    (
                        event["event_id"]
                        for event in reversed(history)
                        if event["kind"] == "issue.claimed" and event["actor"] == actor
                    ),
                    None,
                )
            except Exception:
                logger.warning("Could not look up the unbound claim revision for %s", issue_id, exc_info=True)
        raise UnboundClaimError(issue_id=issue_id, revision=revision, detail=str(exc)) from exc
    return binding


def _worker_binding(repo_root: Path, binding: ClaimBinding, session: str) -> ClaimBinding:
    """Verify a local worker's registered worktree and read its exact process and pane identity."""
    from parrot.flows.dev_loop import feature_launcher

    primary = feature_launcher.resolve_primary_checkout(repo_root)
    if session not in feature_launcher.live_worker_sessions(primary):
        raise ValueError("worker adoption conflict: not a live worker session of this repository")
    start_dir = feature_launcher._session_path(session)
    worktree = start_dir.resolve() if start_dir is not None else None
    if worktree is None or not any(worktree == path.resolve() for path in feature_launcher._worktree_paths(primary)):
        raise ValueError("worker adoption conflict: session did not start in a registered worktree")
    key = binding.execution_key
    brief_key = key.removeprefix("BRIEF-")
    prefixes: tuple[str, ...] = ()
    if re.fullmatch(r"FEAT-[0-9]+", key):
        prefixes = (f"feat-{key}-",)
    elif brief_key and brief_key != key:
        prefixes = (f"fix-{brief_key}-", f"hotfix-{brief_key}-")
    if not worktree.name.startswith(prefixes):
        raise ValueError("worker adoption conflict: worktree belongs to another execution")

    output = _tmux_output(
        "display-message",
        "-p",
        "-t",
        f"={session}:",
        "#{pane_id} #{pane_dead} #{pane_pid} #{session_name}\n#{session_path}",
    )
    pane = re.fullmatch(r"(%[0-9]+) 0 ([1-9][0-9]*) (.+)\n(.+)\n?", output or "")
    if pane is None or pane[3] != session:
        raise ValueError("worker adoption conflict: session has no positively live pane")
    if Path(pane[4]).resolve() != worktree:
        raise ValueError("worker adoption conflict: session worktree changed during verification")
    pid = int(pane[2])
    start = _process_start(pid)
    boot = _local_boot_id()
    if start in (None, "__absent__") or boot is None:
        raise ValueError("worker adoption conflict: live pane process identity is unknown")
    return binding.model_copy(
        update={
            "host_id": socket.gethostname(),
            "boot_id": boot,
            "pid": pid,
            "process_start": start,
            "tmux_session": session,
            "tmux_pane": pane[1],
            "phase": "handed_off",
        }
    )


async def adopt_worker(
    *, repo_root: Path, issue_id: str, expected_revision: str, tmux_session: str, reason: str
) -> ClaimBinding:
    """Record the live worker of the binding's own execution after a failed or interrupted launch."""
    if in_sandbox():
        raise PermissionError("Worker adoption requires the host.")
    reason = _validate_reason(reason)
    service, _, store = await _service_and_store(repo_root)
    async with store._binding_lock(issue_id, expected_revision):
        expectation = await service.issue_expectation(issue_id)
        if expectation.status != "claimed" or expectation.lifecycle_event_id != expected_revision:
            raise ValueError("worker adoption conflict: claim revision or status changed")
        path = store._claim_path(issue_id, expected_revision)
        try:
            previous, previous_hash = await asyncio.to_thread(store._read_binding, path)
        except FileNotFoundError as exc:
            raise ValueError("worker adoption conflict: claim binding is missing") from exc
        if previous.expectation != expectation or previous.phase != "launch_pending":
            raise ValueError("worker adoption conflict: binding revision or phase changed")
        if await asyncio.to_thread(_probe_binding, previous) == "active" and not await asyncio.to_thread(
            _supervisor_owns, previous
        ):
            raise ValueError("worker adoption conflict: active launcher still owns the claim")
        binding = await asyncio.to_thread(_worker_binding, repo_root, previous, tmux_session)
        data = _binding_bytes(binding)
        if len(data) > _MANIFEST_LIMIT:
            raise ValueError("claim binding exceeds size limit")
        if await service.issue_expectation(issue_id) != expectation:
            raise ValueError("worker adoption conflict: claim revision changed")
        await asyncio.to_thread(store._write_binding, path, data, previous_hash)
    logger.info("Adopted worker session %r for %s at %s: %r", tmux_session, issue_id, expected_revision, reason)
    return binding


async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:
    """Verify ownership and execution identity before updating an existing binding."""
    if in_sandbox():
        raise PermissionError("Claim binding requires the host.")
    binding = ClaimBinding.model_validate(binding.model_dump(), strict=True)
    if binding.phase not in {"launch_pending", "running", "handed_off", "finished"}:
        raise ValueError("unsupported claim binding phase")
    if await asyncio.to_thread(_probe_process, binding) != "active":
        raise ValueError("claim binding process identity is not positively active")
    _, _, store = await _service_and_store(repo_root)
    revision = binding.expectation.lifecycle_event_id
    async with store._binding_lock(binding.issue_id, revision):
        service = await asyncio.to_thread(LedgerService.from_root, repo_root)
        current = await service.issue_expectation(binding.issue_id)
        if current != binding.expectation:
            raise ValueError("claim binding expectation is stale")
        if current.status != "claimed":
            raise ValueError("claim binding requires a claimed issue")
        path = store._claim_path(binding.issue_id, revision)
        try:
            previous, previous_hash = await asyncio.to_thread(store._read_binding, path)
        except FileNotFoundError:
            raise ValueError(
                "claim binding conflict: this claim has no binding; only --action claim writes the first one"
            ) from None
        if previous.issue_id != binding.issue_id or previous.expectation != binding.expectation:
            raise ValueError("claim binding was reassigned")
        allowed = {
            "launch_pending": {"launch_pending", "handed_off"},
            "running": {"running", "launch_pending", "handed_off", "finished"},
            "handed_off": {"handed_off", "finished"},
            "finished": {"finished"},
        }
        if binding.phase not in allowed[previous.phase]:
            raise ValueError("claim binding lifecycle transition is invalid")
        # The supervisor of a running claim may name the execution that will close it (a FEAT id).
        rekeyed = (
            binding.phase == "running"
            and binding.model_copy(update={"execution_key": previous.execution_key}) == previous
            and await asyncio.to_thread(_supervisor_owns, previous)
        )
        if (
            binding.phase == previous.phase
            and binding.phase != "launch_pending"
            and binding != previous
            and not rekeyed
        ):
            raise ValueError("claim binding cannot replace another owner in the same phase")
        if binding != previous and not await asyncio.to_thread(_supervisor_owns, previous):
            # A dead launcher may still have a live child, so launch_pending only yields to its owner.
            if (
                previous.phase == "launch_pending"
                or await asyncio.to_thread(_probe_binding, previous) != "inactive"
            ):
                raise ValueError("claim binding cannot replace another owner that may be live")
        data = _binding_bytes(binding)
        if len(data) > _MANIFEST_LIMIT:
            raise ValueError("claim binding exceeds size limit")
        await asyncio.to_thread(store._write_binding, path, data, previous_hash)
    return binding


async def audit_claims(*, repo_root: Path) -> list[ClaimAudit]:
    """Read bounded process/tmux observations; unknown never means inactive."""
    shared, directory, store = await asyncio.to_thread(_storage, repo_root)
    if not (directory / "ledger.db").is_file() or not (directory / "events.jsonl").is_file():
        return []
    service = await asyncio.to_thread(LedgerService.from_root, shared)
    rows = await service.active_issues()
    claims = [row for row in rows if row.get("status") == "claimed"]
    pending: dict[tuple[str, str], str] = {}
    retirable: set[str] = set()
    closure_error: str | None = None
    try:
        scan = await store.scan()
        closure_error = _unreadable_operations(scan.unreadable)
        for operation_id, (intent, receipt) in scan.operations.items():
            if receipt.phase in {"prepared", "pending_merge"}:
                retirable.add(operation_id)
            if receipt.phase not in {"complete", "blocked", "superseded"}:
                for owned, expected in intent.expectations.items():
                    pending[(owned, expected.lifecycle_event_id)] = operation_id
    except (OSError, ValueError) as exc:
        # Unreadable operations may own any claim: keep listing them, but offer no release.
        closure_error = str(exc)
    observed_at = datetime.now(timezone.utc)
    recovery_root = shlex.quote(str(repo_root))
    audits: list[ClaimAudit] = []
    for row in claims:
        issue_id = row["issue_id"]
        observations = {"host": socket.gethostname()}
        if closure_error is not None:
            observations["closure_storage_error"] = closure_error
        try:
            expectation = await service.issue_expectation(issue_id)
        except ValueError as exc:
            # One unverifiable claim must not hide, or block binding, every other claim.
            audits.append(
                ClaimAudit(
                    issue_id=issue_id,
                    expectation=None,
                    binding=None,
                    state="unknown",
                    observed_at=observed_at,
                    observations={**observations, "error": str(exc)},
                    release_eligible=False,
                )
            )
            continue
        try:
            path = store._claim_path(issue_id, expectation.lifecycle_event_id)
            binding, _ = await asyncio.to_thread(store._read_binding, path)
        except FileNotFoundError:
            binding = None
        except (OSError, ValueError) as exc:
            # A closure holds the revision independently of the current binding file.
            binding = None
            observations["error"] = str(exc)
        operation_id = pending.get((issue_id, expectation.lifecycle_event_id))
        if operation_id is not None:
            audits.append(
                ClaimAudit(
                    issue_id=issue_id,
                    expectation=expectation,
                    binding=binding,
                    state="closure_pending",
                    observed_at=observed_at,
                    observations={
                        **observations,
                        "closure": "pending",
                        "operation": operation_id,
                        "recovery": (
                            f"parrot sdd closeout resolve-issues --action retry --root {recovery_root} "
                            f"--operation {operation_id}"
                        ),
                        **(
                            {
                                "if_it_will_never_merge": (
                                    "parrot sdd closeout resolve-issues --action supersede "
                                    f"--root {recovery_root} --operation {operation_id} --reason '<reason>'"
                                )
                            }
                            if operation_id in retirable
                            else {}
                        ),
                    },
                    release_eligible=False,
                )
            )
            continue
        recovery = (
            "parrot sdd closeout resolve-issues --action release-claim "
            f"--root {recovery_root} --issue {issue_id} --expected-revision {expectation.lifecycle_event_id} "
            "--reason '<reason>'"
        )
        if closure_error is None and "error" not in observations:
            observations["recovery"] = recovery
        if binding is None or binding.expectation != expectation:
            observations["binding"] = "unreadable" if "error" in observations else "missing_or_stale"
            audits.append(
                ClaimAudit(
                    issue_id=issue_id,
                    expectation=expectation,
                    binding=binding,
                    state="unknown",
                    observed_at=observed_at,
                    observations=observations,
                    release_eligible=False,
                )
            )
            continue
        if binding.phase == "launch_pending":
            state: Literal["active", "inactive", "unknown", "handoff_pending", "closure_pending"] = "handoff_pending"
            release_eligible = False
            observations["binding"] = binding.phase
            if closure_error is None:
                observations["if_the_launch_failed"] = f"{recovery} --reviewed-orphan"
            observations["before_releasing"] = (
                "Check `tmux ls` on the launch host. A manual worker can outlive the launcher. "
                "Keep the claim if the worker is running or its status is uncertain."
            )
        else:
            probe = await asyncio.to_thread(_probe_binding, binding)
            state = probe
            release_eligible = closure_error is None and probe == "inactive"
            observations["identity"] = probe
        audits.append(
            ClaimAudit(
                issue_id=issue_id,
                expectation=expectation,
                binding=binding,
                state=state,
                observed_at=observed_at,
                observations=observations,
                release_eligible=release_eligible,
            )
        )
    return audits


async def release_claim(
    *,
    repo_root: Path,
    issue_id: str,
    expected_revision: str,
    reason: str,
    reviewed_orphan: bool = False,
    owner_binding: ClaimBinding | None = None,
) -> GuardedMutationResult:
    """Re-probe under the binding lock, prefer closure recovery and release only the exact eligible claim."""
    if in_sandbox():
        raise PermissionError("Claim release requires the host.")
    reason = _validate_reason(reason)
    if reviewed_orphan and owner_binding is not None:
        raise ValueError("--reviewed-orphan and --owner-binding are mutually exclusive")
    service, _, store = await _service_and_store(repo_root)
    async with store._binding_lock(issue_id, expected_revision):
        expected = await service.issue_expectation(issue_id)
        if expected.lifecycle_event_id != expected_revision or expected.status != "claimed":
            return GuardedMutationResult(outcome="conflict", event_id=None, detail="claim revision or status changed")
        pending = await _pending_closure(store, issue_id, expected_revision)
        if pending:
            from parrot.sdd.scripts.issue_closure import retry_closures

            try:
                await retry_closures(repo_root=repo_root, operation_id=pending[0])
            except (OSError, RuntimeError, ValueError):
                pass
            return GuardedMutationResult(outcome="conflict", event_id=None, detail="closure_pending")
        path = store._claim_path(issue_id, expected_revision)
        try:
            stored, stored_hash = await asyncio.to_thread(store._read_binding, path)
        except FileNotFoundError:
            stored = None
            stored_hash = None
        if owner_binding is not None:
            owner_binding = ClaimBinding.model_validate(owner_binding.model_dump(), strict=True)
            if stored is None or stored_hash is None or stored != owner_binding:
                return GuardedMutationResult(outcome="conflict", event_id=None, detail="owner_binding_mismatch")
            if stored.expectation != expected or stored.phase != "running":
                return GuardedMutationResult(outcome="conflict", event_id=None, detail="owner_binding_not_running")
            if not await asyncio.to_thread(_supervisor_owns, stored):
                return GuardedMutationResult(outcome="unknown_revision", event_id=None, detail="owner_identity_unknown")
            actor = expected.claimed_by
            mode = "voluntary"
        else:
            if stored is not None and stored.expectation != expected:
                return GuardedMutationResult(outcome="conflict", event_id=None, detail="binding_reassigned")
            if stored is not None and stored.phase == "launch_pending" and not reviewed_orphan:
                return GuardedMutationResult(outcome="conflict", event_id=None, detail="handoff_pending")
            probe = await asyncio.to_thread(_probe_binding, stored) if stored is not None else "unknown"
            if probe == "active":
                return GuardedMutationResult(outcome="conflict", event_id=None, detail="active_owner")
            if probe != "inactive" and not reviewed_orphan:
                return GuardedMutationResult(outcome="unknown_revision", event_id=None, detail="owner_identity_unknown")
            actor = "agent:sdd-claim-recovery"
            mode = "reviewed-orphan" if reviewed_orphan else "inactive"
        operation_id = _operation_id(issue_id, expected_revision, reason, mode)
        return await service.apply_guarded_resolution(
            issue_id,
            expected=expected,
            operation_id=operation_id,
            action="unclaim",
            actor=actor,
            reason=reason,
        )
