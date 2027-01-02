"""Host coordination for prepared ledger closures and bounded retries."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import subprocess
from contextlib import AsyncExitStack
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from parrot.knowledge.wiki.ledger.closure_store import (
    _ARTIFACT_LIMIT,
    _EVIDENCE_LIMIT,
    ClosureStore,
    _check_path,
    commit_id,
    _digest,
    _git,
    _json_bytes,
    repository_id,
    tree_entry,
)
from parrot.knowledge.wiki.ledger.integration import IntegrationError, LedgerIntegrator
from parrot.knowledge.wiki.ledger.outbox import LedgerOutbox, OutboxLockedError
from parrot.knowledge.wiki.ledger.resolution_models import (
    ClosureIntent,
    ClosureReceipt,
    ClosureValidation,
    IssueExpectation,
)
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config
from parrot.knowledge.wiki.store import WikiStoreBusy
from parrot.sdd.config import ledger_destination, load_sdd_config
from parrot.sdd.scripts.close_resolved_issues import (
    _check_validation,
    _index_file,
    _read_closure_index,
    _reconcile_jira,
    _unique_keys,
    collect_resolution_plan,
    validate_closure_evidence,
)
from parrot.sdd.scripts.worktree_signing import SIGNING_DEFERRED_KEY
from parrot.sdd.scripts.worktree_sync import in_sandbox

_ACTOR = "agent:sdd-done"
_SHA = re.compile(r"[a-f0-9]{40}")
_TERMINAL = {"complete", "blocked", "superseded"}
_PREPARATION_VERIFIED = "Final Git history and evidence verified."
_FETCH_TIMEOUT = 300
#: ``error_code`` of a retry row whose record the store scan could not read.
UNREADABLE_RECORD = "unreadable_record"
_LOGGER = logging.getLogger(__name__)


class _ProofBlocked(ValueError):
    """The available evidence cannot establish the intended integration."""


class _ProofPending(RuntimeError):
    """An integration proof may become available on a later pass."""


class _NotIntegrated(_ProofPending):
    """The fetched base does not contain the prepared head."""

    def __init__(self, message: str, *, content_present: bool) -> None:
        super().__init__(message)
        self.content_present = content_present


def _host_only() -> None:
    """Reject coordinator mutations in worker sandboxes."""
    if in_sandbox():
        raise PermissionError("Ledger closure coordination requires the host.")


def _storage(root: Path) -> tuple[Path, Path, ClosureStore]:
    """Select the same ledger as the service and reject symlinked storage before writes."""
    shared = find_shared_root(root) or root
    directory = load_effective_config(shared).config.ledger_path(shared)
    _check_path(directory)
    return shared, directory, ClosureStore(directory)


def _final_head(root: Path) -> tuple[str | None, str]:
    """Read the effective signing marker and current commit, failing closed."""
    try:
        marker = _git(root, "config", "--type=bool", "--get", SIGNING_DEFERRED_KEY).strip()
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 1 or exc.stderr:
            raise ValueError("Cannot read the deferred signing marker.") from exc
        marker = None
    if marker not in {None, "false"}:
        raise ValueError("Resolve deferred signing and refresh assertions and validation before preparation.")
    return marker, commit_id(root, "HEAD")


def _tree_entry(root: Path, commit: str, path: str) -> tuple[str, str] | None:
    """Read one literal file's Git mode and object, including deletion."""
    try:
        return tree_entry(root, commit, path)
    except ValueError as exc:
        raise _ProofBlocked(str(exc)) from exc


def _prepare_inputs(
    root: Path, index_path: Path, base: str, validation: ClosureValidation
) -> tuple[ClosureIntent, dict, Callable[[], None]]:
    """Resolve and validate the immutable input before opening the ledger."""
    before = _final_head(root)
    validation = ClosureValidation.model_validate(validation.model_dump())
    sizes = [validation.review.size_bytes, *(ref.size_bytes for ref in validation.artifacts)]
    if max(sizes) > _ARTIFACT_LIMIT or sum(sizes) > _EVIDENCE_LIMIT:
        raise ValueError("Closure evidence exceeds the storage size limits.")
    path = _index_file(root, index_path)
    content = path.read_bytes()
    index = _read_closure_index(root, path, content=content)
    branch = index["base_branch"] if "base_branch" in index else load_sdd_config(root).base_branch
    if not isinstance(branch, str) or not branch:
        raise ValueError("A base branch is required for closure preparation.")
    _git(root, "check-ref-format", f"refs/heads/{branch}")
    tracking = f"refs/remotes/origin/{branch}"
    local = f"refs/heads/{branch}"
    if base not in {branch, local, tracking, f"origin/{branch}"} and not _SHA.fullmatch(base):
        raise ValueError("The base ref must name the index's intended base branch or its exact commit.")
    if base == branch:
        try:
            base_sha = commit_id(root, tracking)
        except subprocess.CalledProcessError:
            base_sha = commit_id(root, local)
    else:
        base_sha = commit_id(root, tracking if base == f"origin/{branch}" else base)
    if _SHA.fullmatch(base):
        try:
            intended = commit_id(root, tracking)
        except subprocess.CalledProcessError:
            intended = commit_id(root, local)
        if not _is_ancestor(root, base_sha, intended):
            raise ValueError("The exact base is outside the intended base branch history.")
    plan = collect_resolution_plan(root, index, base_sha=base_sha, head_sha=before[1])
    checked = validate_closure_evidence(root, plan, validation)
    if not checked.valid:
        reasons = sorted({reason for row in checked.candidates for reason in row.reason_codes})
        raise ValueError(f"Invalid or stale closure evidence ({', '.join(reasons)}).")
    if not any(row.eligible for row in checked.candidates):
        _check_validation(root, checked, validation)
    if any("commit_outside_range" in row.reason_codes for row in checked.candidates):
        raise ValueError("Refresh implementing SHAs against the final commit history.")
    manifest = {name: _tree_entry(root, before[1], name) for name in sorted(validation.checked_files)}

    def recheck() -> None:
        """Refuse a moving index, HEAD or effective signing marker."""
        if _final_head(root) != before or _index_file(root, index_path).read_bytes() != content:
            raise ValueError("Closure inputs changed during preparation. Refresh the evidence and retry.")

    intent = ClosureIntent(
        schema_version=1,
        operation_id="0" * 64,
        repository=checked.repository,
        feature_key=checked.feature_key,
        base_branch=branch,
        base_sha=base_sha,
        head_sha=before[1],
        resolutions=[row.resolution for row in checked.candidates if row.resolution is not None],
        expectations={},
        validation=validation,
        file_manifest=manifest,
        plan=checked,
    )
    return intent, index, recheck


#: Exclusions that leave an issue claimed by nobody who can close it here.
OWNERSHIP_REASONS = frozenset(
    {
        "claim_actor_mismatch",
        "claim_owner_unverified",
        "claim_bound_elsewhere",
        "missing_inline_binding",
        "inline_claim_actor_mismatch",
        "inline_binding_mismatch",
        "claim_changed",
        "claim_unverifiable",
    }
)


async def _require_claim_owner(
    store: ClosureStore, intent: ClosureIntent, expected: IssueExpectation, issue_id: str, actor: str | None
) -> None:
    """Accept a claimed issue only when this execution can show that the claim is its own."""
    if actor and actor != expected.claimed_by:
        raise ValueError("claim_actor_mismatch")
    revision = expected.lifecycle_event_id
    try:
        binding, _ = await asyncio.to_thread(store._read_binding, store._claim_path(issue_id, revision))
    except FileNotFoundError:
        raise ValueError("claim_owner_unverified") from None
    # A matching actor name is not proof on its own: only the binding names the execution that claimed.
    if binding.expectation != expected or binding.execution_key != intent.feature_key:
        raise ValueError("claim_bound_elsewhere")


async def _expectation(
    service: LedgerService, store: ClosureStore, intent: ClosureIntent, index: dict, issue_id: str
) -> IssueExpectation:
    """Read ownership and verify the exact running inline binding under its caller's lock."""
    expected = await service.issue_expectation(issue_id)
    actor = index.get("claim_actor")
    if index.get("type") != "inline":
        if expected.status == "claimed":
            await _require_claim_owner(store, intent, expected, issue_id, actor)
        return expected
    if expected.status != "claimed" or expected.claimed_by != actor:
        raise ValueError("inline_claim_actor_mismatch")
    revision = expected.lifecycle_event_id
    binding, _ = await asyncio.to_thread(store._read_binding, store._claim_path(issue_id, revision))
    if binding.expectation != expected or binding.execution_key != intent.feature_key or binding.phase != "running":
        raise ValueError("inline_binding_mismatch")
    return expected


def _excluded(intent: ClosureIntent) -> dict[str, str]:
    """Expose excluded candidates and their reasons in the receipt."""
    return {row.issue_id: ", ".join(row.reason_codes) for row in intent.plan.candidates if not row.eligible}


async def _save(store: ClosureStore, before: ClosureReceipt, **changes: object) -> ClosureReceipt:
    """Persist a receipt transition against the exact canonical version read."""
    after = ClosureReceipt.model_validate({**before.model_dump(), **changes})
    if after != before:
        await store.save_receipt(after, expected_hash=_digest(_json_bytes(before.model_dump(mode="json"))))
    return after


async def prepare_closure(
    *, worktree: Path, index_path: Path, base: str, validation: ClosureValidation
) -> ClosureReceipt:
    """Freeze checked inputs and ownership; acknowledge only durable evidence and Git pins."""
    _host_only()
    root = await asyncio.to_thread(worktree.resolve, strict=True)
    intent, index, recheck = await asyncio.to_thread(_prepare_inputs, root, index_path, base, validation)
    shared, _, store = await asyncio.to_thread(_storage, root)
    if await asyncio.to_thread(repository_id, shared) != Path(intent.repository):
        raise ValueError("The shared ledger root belongs to a different repository.")
    eligible = [row for row in intent.plan.candidates if row.eligible]
    async with AsyncExitStack() as claims:
        if eligible:
            service = await asyncio.to_thread(LedgerService.from_root, shared)
            for row in sorted(eligible, key=lambda item: item.issue_id):
                try:
                    observed = await service.issue_expectation(row.issue_id)
                    if observed.status == "claimed":
                        await claims.enter_async_context(store._binding_lock(row.issue_id, observed.lifecycle_event_id))
                        if await service.issue_expectation(row.issue_id) != observed:
                            row.eligible = False
                            row.reason_codes = ["claim_changed"]
                            continue
                    current = await _expectation(service, store, intent, index, row.issue_id)
                    if current != observed:
                        row.eligible = False
                        row.reason_codes = ["claim_changed"]
                        continue
                    intent.expectations[row.issue_id] = current
                except FileNotFoundError:
                    row.eligible = False
                    row.reason_codes = ["missing_inline_binding"]
                except BlockingIOError:
                    # Another process holds the binding lock: ownership is not decided yet, so prepare nothing.
                    raise
                except (OSError, ValueError) as exc:
                    reason = str(exc)
                    # A closed or unknown issue holds no claim; anything else unexplained may still hold one.
                    if isinstance(exc, OSError) or (
                        reason not in OWNERSHIP_REASONS and not reason.endswith("is not an open or claimed issue")
                    ):
                        _LOGGER.warning("Claim of %s cannot be verified: %s", row.issue_id, reason)
                        reason = "claim_unverifiable"
                    row.eligible = False
                    row.reason_codes = [reason]
        intent.operation_id = store._operation_id(intent)
        await asyncio.to_thread(recheck)
        await store.prepare(intent, repo_root=root)
        _, receipt = await store.load(intent.operation_id)
        try:
            await asyncio.to_thread(recheck)
        except (OSError, ValueError, subprocess.SubprocessError):
            if receipt.phase == "prepared" and receipt.detail != _PREPARATION_VERIFIED:
                await _save(
                    store, receipt, phase="blocked", error_code="preparation_changed", issue_results=_excluded(intent)
                )
            raise
        detail = _PREPARATION_VERIFIED if receipt.phase == "prepared" else receipt.detail
        return await _save(store, receipt, issue_results={**_excluded(intent), **receipt.issue_results}, detail=detail)


def _is_ancestor(root: Path, before: str, after: str) -> bool:
    """Distinguish a negative ancestry result from invalid Git objects."""
    try:
        _git(root, "merge-base", "--is-ancestor", before, after)
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 1:
            return False
        raise
    return True


def _pull_request(root: Path, origin: str, number: int) -> tuple[str, dict]:
    """Read one PR from the GitHub host and repository configured as origin."""
    if origin.startswith("git@"):
        origin = "ssh://" + origin.replace(":", "/", 1)
    url = urlsplit(origin)
    slug = url.path.removeprefix("/").removesuffix(".git")
    if not url.hostname or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug):
        raise _ProofBlocked("The configured origin cannot identify the pull request repository.")
    try:
        result = subprocess.run(
            ["gh", "api", "--hostname", url.hostname, f"repos/{slug}/pulls/{number}"],
            cwd=root,
            capture_output=True,
            check=True,
            timeout=30,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise _ProofPending("Pull request metadata is unavailable.") from exc
    try:
        data = json.loads(result.stdout, object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise _ProofBlocked("Invalid pull request metadata.") from exc
    if not isinstance(data, dict):
        raise _ProofBlocked("Invalid pull request metadata.")
    return slug, data


def _prove(root: Path, intent: ClosureIntent, number: int | None) -> tuple[str, str]:
    """Fetch one intended base and prove reachability and exact file identity."""
    branch = f"refs/heads/{intent.base_branch}"
    _git(root, "check-ref-format", branch)
    observed = f"refs/parrot/ledger-closure/{intent.operation_id}/observed-{uuid4().hex}"
    try:
        try:
            origin = _git(root, "remote", "get-url", "origin").strip()
            _git(
                root,
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "--no-write-fetch-head",
                "--refmap=",
                "origin",
                f"{branch}:{observed}",
                timeout=_FETCH_TIMEOUT,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise _ProofPending("The intended remote base could not be fetched.") from exc
        tip = commit_id(root, observed)
        integration = _verify_integration(root, intent, origin, number, tip)
        if _git(root, "remote", "get-url", "origin").strip() != origin:
            raise _ProofPending("The configured origin changed during proof collection.")
        return integration, tip
    finally:
        try:
            _git(root, "update-ref", "-d", observed)
        except (OSError, subprocess.SubprocessError):
            _LOGGER.warning("Could not remove temporary closure proof ref %s", observed)


def _integrating_commit(root: Path, head: str, tip: str) -> str:
    """Find the commit that brought head onto the base line, ignoring later base changes."""
    path = _git(root, "rev-list", "--reverse", "--first-parent", "--ancestry-path", f"{head}..{tip}").split()
    if not path or commit_id(root, f"{path[0]}^1") == head:
        return head
    return path[0]


def _verify_integration(root: Path, intent: ClosureIntent, origin: str, number: int | None, tip: str) -> str:
    """Check either ancestry or the exact identity of one merged pull request."""
    integration = tip
    if number is None:
        if not _is_ancestor(root, intent.head_sha, tip):
            present = bool(intent.file_manifest) and all(
                _tree_entry(root, tip, path) == expected for path, expected in intent.file_manifest.items()
            )
            raise _NotIntegrated(
                "The prepared head is absent from the intended base. Supply a merged PR number if needed.",
                content_present=present,
            )
        integration = _integrating_commit(root, intent.head_sha, tip)
    else:
        slug, pr = _pull_request(root, origin, number)
        try:
            same_base = (
                pr["base"]["ref"] == intent.base_branch
                and pr["base"]["repo"]["full_name"].casefold() == slug.casefold()
            )
            same_head = pr["head"]["sha"] == intent.head_sha
        except (KeyError, TypeError, AttributeError) as exc:
            raise _ProofBlocked("Pull request identity is incomplete.") from exc
        if not same_base or not same_head or pr.get("number") != number:
            raise _ProofBlocked("Pull request repository, base, or head differs from the prepared operation.")
        if pr.get("state") == "open" and pr.get("merged") is False:
            raise _ProofPending("The pull request is open.")
        integration = pr.get("merge_commit_sha")
        if (
            pr.get("state") != "closed"
            or pr.get("merged") is not True
            or not isinstance(integration, str)
            or not _SHA.fullmatch(integration)
        ):
            raise _ProofBlocked("The pull request has no unambiguous merge commit.")
        if not _is_ancestor(root, integration, tip):
            raise _ProofBlocked("The merge commit is absent from the intended base.")
    for path, expected in intent.file_manifest.items():
        if _tree_entry(root, integration, path) != expected:
            raise _ProofBlocked(f"Integrated Git blob or mode differs for {path!r}.")
    return integration


def _jira(root: Path, issue_ids: list[str]) -> dict:
    """Run the configured close-only sync from the shared checkout."""

    def run(args: list[str]) -> subprocess.CompletedProcess[str]:
        """Constrain the existing Jira command to this repository."""
        return subprocess.run(["wikitoolkit", "ledger", *args], cwd=root, capture_output=True, text=True, timeout=60)

    report, error = _reconcile_jira(root, issue_ids, _ACTOR, run)
    return {"report": report, "error": error or None}


async def _delivery(root: Path, directory: Path, intent: ClosureIntent, required: set[str]) -> dict:
    """Publish the required events through their existing outbox batches."""
    branch = await asyncio.to_thread(lambda: ledger_destination(load_sdd_config(root)))
    outbox = LedgerOutbox(directory, branch=branch)
    integrator = LedgerIntegrator(root, outbox)
    known = await integrator.remote_event_ids()
    if required <= known:
        return {"status": "already_delivered"}
    await outbox.prepare(repo_root=root, source_ref=intent.base_branch, source_head=intent.head_sha, known_ids=known)
    batches = await outbox.pending()
    last_required = max((i for i, batch in enumerate(batches) if required.intersection(batch.event_ids)), default=-1)
    for batch in batches[: last_required + 1]:
        report = await integrator.integrate(batch)
        if report.status not in {"delivered", "already_delivered"} or required & set(report.skipped):
            return report.model_dump(mode="json")
    known = await integrator.remote_event_ids()
    return {"status": "delivered"} if required <= known else {"status": "pending", "error_code": "events_missing"}


async def confirm_closure(*, repo_root: Path, operation_id: str, pr_number: int | None = None) -> ClosureReceipt:
    """Prove intended integration before guarded writes; retain independent downstream outcomes."""
    _host_only()
    if pr_number is not None and (type(pr_number) is not int or pr_number <= 0):
        raise ValueError("A pull request number must be a positive integer.")
    root = await asyncio.to_thread(repo_root.resolve, strict=True)
    shared, directory, store = await asyncio.to_thread(_storage, root)
    intent, receipt = await store.load(operation_id)
    repository = Path(intent.repository)
    if repository != await asyncio.to_thread(repository_id, root) or repository != await asyncio.to_thread(
        repository_id, shared
    ):
        raise ValueError("Closure repository identity mismatch.")
    if pr_number is not None and receipt.pr_number != pr_number and (receipt.pr_number or receipt.integration_sha):
        raise ValueError("This closure operation already records another pull request.")
    if receipt.phase in _TERMINAL:
        return receipt
    try:
        return await _confirm(shared, directory, store, intent, receipt, pr_number or receipt.pr_number)
    except (BlockingIOError, WikiStoreBusy):
        _, latest = await store.load(operation_id)
        return latest if latest.phase in _TERMINAL else latest.model_copy(update={"error_code": "closure_busy"})
    except OSError:
        _, latest = await store.load(operation_id)
        return latest if latest.phase in _TERMINAL else latest.model_copy(update={"error_code": "closure_io_pending"})
    except ValueError as exc:
        if str(exc) != "closure receipt CAS conflict":
            raise
        _, latest = await store.load(operation_id)
        return latest


async def _confirm(
    root: Path, directory: Path, store: ClosureStore, intent: ClosureIntent, receipt: ClosureReceipt, number: int | None
) -> ClosureReceipt:
    """Advance durable proof, local mutations and delivery in that order."""
    results = {**_excluded(intent), **receipt.issue_results}
    if receipt.phase == "prepared" and receipt.detail != _PREPARATION_VERIFIED:
        # The store can expose a staged or pinned operation before preparation has rechecked HEAD.
        return receipt.model_copy(
            update={
                "phase": "pending_merge",
                "error_code": "preparation_incomplete",
                "issue_results": results,
                "detail": "Resume preparation in the original worktree to verify its final Git history.",
            }
        )
    if not intent.expectations:
        return await _save(store, receipt, phase="blocked", error_code="no_eligible_issues", issue_results=results)
    if receipt.integration_sha is None:
        try:
            await store.prepare(intent, repo_root=root)
            _, latest = await store.load(intent.operation_id)
            if latest != receipt:
                return latest
            integration, tip = await asyncio.to_thread(_prove, root, intent, number)
        except (_ProofPending, subprocess.TimeoutExpired) as exc:
            detail = str(exc) if isinstance(exc, _ProofPending) else "A Git proof command timed out."
            return await _save(
                store,
                receipt,
                phase="pending_merge",
                pr_number=number,
                issue_results=results,
                error_code="integration_pending",
                detail=detail,
            )
        except (_ProofBlocked, subprocess.CalledProcessError) as exc:
            detail = str(exc) if isinstance(exc, _ProofBlocked) else "A required Git object is unavailable."
            return await _save(
                store,
                receipt,
                phase="blocked",
                pr_number=number,
                issue_results=results,
                error_code="integration_unproven",
                detail=detail,
            )
        receipt = await _save(
            store,
            receipt,
            phase="confirmed",
            integration_sha=integration,
            observed_base_sha=tip,
            pr_number=number,
            issue_results=results,
            error_code=None,
            detail="",
        )
    if receipt.phase == "confirmed":
        service = await asyncio.to_thread(LedgerService.from_root, root)
        events = {}
        for resolution in intent.resolutions:
            expected = intent.expectations.get(resolution.issue_id)
            if expected is None:
                continue
            applied = await service.apply_guarded_resolution(
                resolution.issue_id,
                expected=expected,
                operation_id=intent.operation_id,
                action="close",
                actor=_ACTOR,
                reason=resolution.reason,
                resolved_by=receipt.integration_sha,
            )
            results[resolution.issue_id] = applied.outcome
            if applied.outcome in {"applied", "already_applied"} and applied.event_id is not None:
                events[resolution.issue_id] = applied.event_id
        if "unknown_revision" in results.values():
            return await _save(
                store,
                receipt,
                phase="confirmed",
                issue_results=results,
                error_code="revision_unavailable",
                detail="Lifecycle history is unavailable; retry this operation.",
            )
        receipt = await _save(
            store, receipt, phase="applied", issue_results=results, event_ids=events, error_code=None, detail=""
        )
    if not receipt.event_ids:
        return await _save(store, receipt, phase="blocked", error_code="closure_conflict")
    outcomes = json.loads(receipt.detail) if receipt.detail else {}
    if "jira" not in outcomes:
        outcomes["jira"] = await asyncio.to_thread(_jira, root, sorted(receipt.event_ids))
        receipt = await _save(store, receipt, detail=json.dumps(outcomes, sort_keys=True))
    try:
        delivery = await _delivery(root, directory, intent, set(receipt.event_ids.values()))
    except (OSError, ValueError, IntegrationError, OutboxLockedError):
        _LOGGER.warning("Ledger closure delivery remains pending for %s", intent.operation_id, exc_info=True)
        delivery = {"status": "pending", "error_code": "delivery_failed"}
    outcomes["outbox"] = delivery
    delivered = delivery["status"] in {"delivered", "already_delivered"}
    conflict = receipt.event_ids.keys() != intent.expectations.keys()
    if not delivered:
        phase, error = "pending_delivery", delivery.get("error_code") or "delivery_pending"
    elif conflict:
        phase, error = "blocked", "closure_conflict"
    else:
        phase, error = "complete", None
    return await _save(store, receipt, phase=phase, error_code=error, detail=json.dumps(outcomes, sort_keys=True))


def _refuse_integrated(root: Path, intent: ClosureIntent, number: int | None) -> None:
    """Raise unless a freshly fetched base shows that the prepared work was not integrated."""
    try:
        _prove(root, intent, number)
    except _NotIntegrated as exc:
        if exc.content_present:
            raise ValueError(
                "supersede conflict: the base already has these files; confirm with the merged PR number instead"
            ) from exc
        return
    except (_ProofBlocked, subprocess.CalledProcessError):
        return
    except (_ProofPending, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"supersede pending: integration cannot be ruled out ({exc})") from exc
    raise ValueError("supersede conflict: the work is already integrated; run confirm instead")


async def supersede_closure(
    *, repo_root: Path, operation_id: str, reason: str, pr_number: int | None = None
) -> ClosureReceipt:
    """Retire an operation that will never merge, so that it stops holding its claims."""
    from parrot.sdd.scripts.issue_claims import _validate_reason

    _host_only()
    reason = _validate_reason(reason)
    root = await asyncio.to_thread(repo_root.resolve, strict=True)
    shared, _, store = await asyncio.to_thread(_storage, root)
    intent, receipt = await store.load(operation_id)
    repository = Path(intent.repository)
    if repository != await asyncio.to_thread(repository_id, root) or repository != await asyncio.to_thread(
        repository_id, shared
    ):
        raise ValueError("Closure repository identity mismatch.")
    if receipt.phase in {"prepared", "pending_merge"}:
        await asyncio.to_thread(_refuse_integrated, shared, intent, pr_number or receipt.pr_number)
    return await store.supersede(operation_id, reason=reason)


class _UnreadableRecord(ValueError):
    """A closure record that the store scan could not read."""


def _unreadable_operation_id(entry: str) -> str | None:
    """Extract an operation ID from one unreadable closure-store entry."""
    match = re.fullmatch(r"operations/(?:([a-f0-9]{64})|\.([a-f0-9]{64})\.staging)", entry)
    return match.group(1) or match.group(2) if match else None


async def _retry_pass(
    *, repo_root: Path, operation_id: str | None = None
) -> tuple[list[ClosureReceipt], list[tuple[str, Exception]]]:
    """Retry readable operations and retain every failure for the caller's reporting contract."""
    _host_only()
    root = await asyncio.to_thread(repo_root.resolve, strict=True)
    _, _, store = await asyncio.to_thread(_storage, root)
    snapshot = await store.scan()
    # An entry whose name holds no operation ID keeps its store path as the key.
    unreadable = {
        _unreadable_operation_id(entry) or entry: reason
        for entry, reason in snapshot.unreadable.items()
        if entry.startswith("operations/")
    }
    if operation_id is not None:
        pending = [operation_id]
    else:
        pending = sorted(
            operation_id for operation_id, (_, receipt) in snapshot.operations.items() if receipt.phase not in _TERMINAL
        )
        pending.extend(sorted(set(unreadable) - set(pending)))
    receipts: list[ClosureReceipt] = []
    failures: list[tuple[str, Exception]] = []
    for pending_id in pending:
        if pending_id in unreadable:
            failures.append((pending_id, _UnreadableRecord(unreadable[pending_id])))
            continue
        if pending_id not in snapshot.operations:
            failures.append((pending_id, ValueError(f"closure operation {pending_id} is unreadable or missing")))
            continue
        try:
            receipts.append(await confirm_closure(repo_root=root, operation_id=pending_id))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
            _LOGGER.warning("Closure retry failed for %s", pending_id, exc_info=True)
            failures.append((pending_id, exc))
    return receipts, failures


async def retry_report(*, repo_root: Path, operation_id: str | None = None) -> list[dict[str, object]]:
    """Retry each pending operation once and return one row for every one of them.

    A row holds the receipt fields, or ``operation_id``, ``phase`` ``"error"`` and ``error`` for a failure.
    The row of a record the store could not read also has ``error_code`` ``"unreadable_record"``; when its
    name holds no operation ID, ``operation_id`` is its path inside the closure store.
    """
    receipts, failures = await _retry_pass(repo_root=repo_root, operation_id=operation_id)
    rows = [receipt.model_dump(mode="json") for receipt in receipts]
    for failed_id, error in failures:
        row: dict[str, object] = {"operation_id": failed_id, "phase": "error", "error": str(error)}
        if isinstance(error, _UnreadableRecord):
            row["error_code"] = UNREADABLE_RECORD
        rows.append(row)
    return sorted(rows, key=lambda row: str(row["operation_id"]))


async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:
    """Run one bounded pass over stable pending IDs using their original evidence and expectations."""
    receipts, failures = await _retry_pass(repo_root=repo_root, operation_id=operation_id)
    if failures:
        raise failures[0][1]
    return receipts
