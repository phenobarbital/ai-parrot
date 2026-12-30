# TASK-6469: Durable closure intents, receipts and Git evidence pins

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6467
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M2. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses Outbox atomic writer at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py:163`; evidence store at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:173`; no intention journal (Does NOT Exist N2, query: `rg -g '*.py' -e ClosureIntent -e ClosureStore packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G3, AC5–AC7 · est. 190 LOC for M2 (shared across its subtasks).

- Implement ClosureStore using the existing evidence store and atomic byte writer; keep closure intentions separate from event outbox batches.
- Enforce 2 MiB manifests, 8 MiB artifacts and 64 MiB total evidence; validate paths, schemas, identities and hashes before acknowledgment.
- Use nonblocking process locks, durable publication, immutable operation IDs and retained base/head refs so worktree removal and Git GC are survivable.
- Keep all read paths side-effect free; offload blocking filesystem/Git operations with bounded subprocess timeouts.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | CREATE | Declared implementation/test starting point |
| `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` | CREATE | Declared implementation/test starting point |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from pathlib import Path
import pytest
from parrot.knowledge.wiki.ledger.outbox import _atomic_write_bytes
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore
# Dependency TASK-6467 provides:
from parrot.knowledge.wiki.ledger.resolution_models import ClosureIntent, ClosureReceipt, ClaimBinding
# Additional blueprint/test imports (new modules come from this task or its named dependencies):
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py:163
def _atomic_write_bytes(dest: Path, data: bytes) -> None:

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:173
class ExecutionEvidenceStore:

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:189
    async def put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef:
```

### Does NOT Exist

- N2: ClosureStore and a prepared-closure journal do not exist; event outbox pending batches already contain completed events.
- No automatic retention or pin deletion API is declared; retain refs in v1.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py#_atomic_write_bytes",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py#ExecutionEvidenceStore",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py#ExecutionEvidenceStore.put_artifact"
  ]
}
```

## Implementation Notes

**Owner decision (2026-12-30, spec 0.4 §2): repository identity** is the symlink-resolved
`git rev-parse --path-format=absolute --git-common-dir`. `prepare` requires `intent.repository` to equal it for
`repo_root`. `load` verifies the stored identity is covered by the operation ID; the coordinator compares it with
the repository it runs in.
**Evidence store limits.** `ClosureStore` enforces the manifest and artifact size caps before calling
`put_artifact`, and takes its own nonblocking `flock` for receipts and bindings. Without `fcntl` it fails closed
before writing. The blocking lock inside `put_artifact` is acceptable off the event loop; do not modify
`evidence.py`.

Snapshot inline assertions, issue provenance and the verified final commit identities in the immutable
intent before acknowledging preparation. A retry must survive removal of both the temporary inline index
and the worktree. A different signed HEAD creates a distinct operation with separate pins. Never replace
an existing operation or mutate its original evidence. Check both cases in `test_closure_store.py`.

Consumes ClosureIntent/ClosureReceipt/ClaimBinding from TASK-6467 (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py); independent of planner and live ledger changes.



Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Resolve one explicit store directory and implement validation — no worktree-local fallback ledger is allowed.
2. Publish content-addressed evidence and pins before acknowledgment — cleanup must not destroy the only proof.
3. Implement locked receipt/binding CAS — retries and handoffs must not overwrite progress.
4. Inject crashes and real local process races — happy-path persistence alone does not establish durability.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` (CREATE)

```python
"""Durable, bounded local closure operations and claim bindings."""
from pathlib import Path
from parrot.knowledge.wiki.ledger.resolution_models import ClosureIntent, ClosureReceipt, ClaimBinding
from parrot.knowledge.wiki.ledger.outbox import _atomic_write_bytes
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore

class ClosureStore:
    """Persist immutable evidence and mutable CAS receipts outside feature worktrees."""
    def __init__(self, ledger_dir: Path) -> None:
        """Bind one resolved local directory without creating it."""
        # FILL IN: retain paths/logger only; no create-on-read; AC6.
        raise NotImplementedError
    async def prepare(self, intent: ClosureIntent, *, repo_root: Path) -> ClosureIntent:
        """Publish bounded evidence and pins durably; identical input is idempotent."""
        # FILL IN: canonical identity, UUID5 evidence key, create-or-identical Git pins; AC5–AC7.
        raise NotImplementedError
    async def load(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:
        """Validate schemas, bounds, hashes and repository identity."""
        # FILL IN: reject corruption/path escapes; recover only provable interrupted preparation; AC6–AC7.
        raise NotImplementedError
    async def pending(self) -> list[str]:
        """Read a bounded stable snapshot without creating storage."""
        # FILL IN: sorted nonterminal IDs and visible malformed-state errors; AC6–AC7.
        raise NotImplementedError
    async def save_receipt(self, receipt: ClosureReceipt, *, expected_hash: str | None) -> None:
        """CAS a receipt under a nonblocking file lock and fsync."""
        # FILL IN: exact prior hash, pending on lock contention, never unlocked fallback; AC6–AC7.
        raise NotImplementedError
    async def bind_claim(self, binding: ClaimBinding, *, expected_binding_hash: str | None) -> None:
        """Publish a revision-bound claim record only against the expected binding hash."""
        # FILL IN: binding lock/CAS; caller verifies lifecycle under binding-then-ledger lock order; AC18–AC20.
        raise NotImplementedError
    async def bindings(self) -> list[ClaimBinding]:
        """Read validated bindings without inventing legacy owners."""
        # FILL IN: bounded, read-only enumeration and explicit corruption; AC18–AC19.
        raise NotImplementedError
```

**Why**: Reuse durable primitives while giving unexecuted closures their own discoverable lifecycle.

### `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` (CREATE)

```python
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore

class TestClosureStore:
    """Exercise the acceptance boundaries owned by this task."""
    @pytest.mark.asyncio
    async def test_durability_and_gc(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """acknowledged preparation survives worktree deletion and Git GC with identical replay"""
        # FILL IN: construct controlled inputs and assert acknowledged preparation survives worktree deletion and Git GC with identical replay
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_concurrent_publication(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """two processes prepare or CAS without overwriting evidence or receipts"""
        # FILL IN: construct controlled inputs and assert two processes prepare or CAS without overwriting evidence or receipts
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_crash_bounds_and_readonly(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """every publication boundary is recoverable and symlinks, oversized input and unavailable locks fail visibly"""
        # FILL IN: construct controlled inputs and assert every publication boundary is recoverable and symlinks, oversized input and unavailable locks fail visibly
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC5, AC6, AC7

- [ ] AC5–AC7: preparation is idempotent, crash-resumable and retains valid evidence/pins through cleanup and GC.
- [ ] Unsupported locks, symlink escapes, malformed schemas/hashes and every stated size limit fail closed.
- [ ] Read-only enumeration creates no directory or ref; receipt conflicts never overwrite state.
- [ ] Binding storage supports the shared binding-then-ledger lock order without introducing a public API beyond ClosureStore.
- [ ] A signed rewrite gets independent pins. Retry survives deletion of the inline header.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py -q`

## Test Specification

Use the test scaffolds in the per-file blueprint. Complete the assertions and fixtures; test rejection and crash/race cases alongside success. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

- Task: TASK-6469
- Feature: ledger-issue-closure-reliability
- Implementation SHA: b010ba99b40fe766c42c347c1572154a553057d6
- Closed at (UTC): 2026-12-30T01:11:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 814s · Tokens: n/a |
