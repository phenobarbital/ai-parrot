# TASK-6471: Integration proof and crash-resumable closure coordination

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6468, TASK-6469, TASK-6470
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M4. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses Existing CLI at `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349`; Git/gh pattern at `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:438`; no closure merge-proof/retry coordinator (Does NOT Exist N4, query: `rg -g '*.py' -e confirm_closure -e retry_closures packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G2–G3, G6, AC12–AC17 · est. 260 LOC for M4 (shared across its subtasks).

- Implement the three declared coordinator functions with host-only mutation and one shared-root store.
- Freeze base/head/evidence/expectations at prepare; pin and persist before reporting prepared.
- Confirm intended remote integration through ancestry or bounded merged-PR identity plus exact blob/mode checks.
- Keep excluded candidates visible without scheduling them; distinguish local closure, receipt, outbox delivery and advisory Jira outcomes.
- Retry once over a bounded stable snapshot without changing expectations, reopening issues or requiring the original worktree.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | CREATE | Declared implementation/test starting point |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | CREATE | Declared implementation/test starting point |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from pathlib import Path
from parrot.knowledge.wiki.ledger.resolution_models import ClosureValidation, ClosureReceipt
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.outbox import LedgerOutbox
from parrot.knowledge.wiki.ledger.integration import LedgerIntegrator
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config
import pytest
from parrot.sdd.scripts.close_resolved_issues import collect_resolution_plan, validate_closure_evidence, _reconcile_jira

# Additional blueprint/test imports (new modules come from this task or its named dependencies):
from parrot.sdd.scripts.issue_closure import prepare_closure, confirm_closure, retry_closures
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:213
    def from_root(cls, root: Path | None = None) -> "LedgerService":

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py:210
class LedgerOutbox:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py:282
    async def prepare(
        self, *, repo_root: Path, source_ref: str, source_head: str, known_ids: set[str] | None = None
    ) -> LedgerBatch | None:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:316
class LedgerIntegrator:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:335
    async def remote_event_ids(self) -> set[str]:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:366
    async def integrate(self, batch: LedgerBatch, *, max_attempts: int = 3) -> LedgerDeliveryReport:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/project.py:1602
def find_shared_root(start: Path | None = None) -> Path | None:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/project.py:1294
def load_effective_config(root: Path, env: str | None = None) -> WikiEffectiveConfig:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:185
def _reconcile_jira(worktree: Path, closed: list[str], actor: str, ledger: LedgerRunner) -> tuple[dict | None, str]:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:438
def _gh(wt: Path, endpoint: str, *, patch: bool = False) -> str:
```

### Does NOT Exist

- N4: no confirm_closure/retry_closures coordinator exists; HookContext.merge_sha is not a post-merge dispatcher.
- No generic GitHub client or new scheduler is declared. Use bounded argument-array Git/gh commands.
- LedgerService.from_root creates storage; do not use it to implement read-only planning/status.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.from_root",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py#LedgerOutbox",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py#LedgerOutbox.prepare",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator.remote_event_ids",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator.integrate",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#find_shared_root",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#load_effective_config",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_reconcile_jira",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py#_gh"
  ]
}
```

## Implementation Notes

**Produced by TASK-6469.** To check a claim under the binding lock, then the ledger transaction, use
`ClosureStore._binding_lock(issue_id, revision)`; `bind_claim` takes the same lock and fails if called inside it.

**Owner decision (2026-12-30, spec 0.4 §2).** Record repository identity as the symlink-resolved
`git rev-parse --path-format=absolute --git-common-dir` and reject a stored operation whose identity differs from
the current repository. Snapshot the verdict artifact (`application/vnd.parrot.closure-verdict+json`) with the
other evidence at prepare, so confirm and retry never read the worktree.

**Final history (FEAT-1059).** Signing is the host workflow's job. Never disable protection here.
At prepare, read the effective Git marker `parrot-sdd.signingDeferred` (absent is normal) and resolve
HEAD. Block on a true marker, unreadable state or a change during preparation. Check every implementing
SHA and the validated lineage against that final history. Reject an old unsigned history even if all blobs
match. After a rewrite require renewed assertions and validation. Compare the prepared and published
HEADs exactly and never update an old operation to point to a rewritten PR.

For the inline index defined in §2, verify each issue's current expectation, running binding, actor and
`inline:<run_id>` execution key from TASK-6469/6470 before scheduling. Hold the binding lock before
the ledger transaction for each check. Missing or changed ownership cannot become an eligible closure.
Snapshot all evidence before returning. Confirm and retry from the stored operation alone.
Use the store and ledger dependencies directly here, without importing the later claim CLI task.

**Delivery also dispatches Jira (FEAT-1081).** After a successful publication `LedgerIntegrator.integrate` calls `_dispatch_published`, which may send pending Jira creation intents when the remote is `origin`; its failure is only logged. That is separate from the close-only sync of `_reconcile_jira`: record only the latter as the receipt's Jira outcome. Tests with a bare remote named `origin` must stub the dispatch so no network request is possible.

Consumes collect_resolution_plan/validate_closure_evidence from TASK-6468 (packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py), ClosureStore from TASK-6469 (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py), and guarded LedgerService methods from TASK-6470 (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py).

Use lazy CLI imports in the later dispatcher task: the coordinator may import M1 planning from close_resolved_issues, but that module must not eagerly import the coordinator. Keep merge-proof helpers private. Existing LedgerIntegrator may retry delivery internally; retry_closures itself is one bounded pass.

Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Prepare from immutable inputs and reviewed evidence — a later moving-base diff loses already-merged changes.
2. Implement private proof helpers using pinned objects and fresh intended base — squash/rebase require exact PR and file proof.
3. Apply guarded transitions and persist separate delivery results — crash recovery must recognize a durable close before its receipt.
4. Reuse existing event publication and close-only Jira sync — advisory Jira failure must not undo a valid closure.
5. Test bare local remotes and fake bounded gh replies — no production mutation or live network is allowed in the suite.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` (CREATE)

```python
"""Host coordination for prepared ledger closures and bounded retries."""
from pathlib import Path
from parrot.knowledge.wiki.ledger.resolution_models import ClosureValidation, ClosureReceipt
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.outbox import LedgerOutbox
from parrot.knowledge.wiki.ledger.integration import LedgerIntegrator
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config

async def prepare_closure(*, worktree: Path, index_path: Path, base: str, validation: ClosureValidation) -> ClosureReceipt:
    """Freeze checked inputs and ownership; acknowledge only durable evidence and Git pins."""
    # FILL IN: reject deferred signing, stale lineage, HEAD drift and mismatched inline bindings.
    # FILL IN: call M1 planner/validation, capture exact expectations, persist before returning; AC5–AC7, AC12.
    raise NotImplementedError

async def confirm_closure(*, repo_root: Path, operation_id: str, pr_number: int | None = None) -> ClosureReceipt:
    """Prove intended integration before guarded writes; retain independent downstream outcomes."""
    # FILL IN: ancestry OR exact merged PR identity/blob proof, never patch-id alone; AC12–AC16.
    # FILL IN: one guarded transition, durable receipt, existing outbox delivery, advisory Jira; AC16, AC23.
    raise NotImplementedError

async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:
    """Run one bounded pass over stable pending IDs using their original evidence and expectations."""
    # FILL IN: resume after crash/delivery failure; never retarget an expectation; AC15–AC16.
    raise NotImplementedError
```

**Why**: Preparation and confirmation must be distinct; completed tasks or an open PR do not prove integration.

### `packages/ai-parrot/tests/sdd/test_issue_closure.py` (CREATE)

```python
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.sdd.scripts.issue_closure import prepare_closure, confirm_closure, retry_closures

class TestClosureCoordinator:
    """Exercise the acceptance boundaries owned by this task."""
    @pytest.mark.asyncio
    async def test_integration_proofs(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """ancestry and merge/squash/rebase require exact repository, base, head, blobs and modes"""
        # FILL IN: construct controlled inputs and assert ancestry and merge/squash/rebase require exact repository, base, head, blobs and modes
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_ambiguous_or_unavailable_proof(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """changed head, merge edits, missing objects and network failures never close an issue"""
        # FILL IN: construct controlled inputs and assert changed head, merge edits, missing objects and network failures never close an issue
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_deleted_worktree_and_crashes(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """prepared closure survives worktree cleanup and resumes receipt or delivery failures without duplicate close"""
        # FILL IN: construct controlled inputs and assert prepared closure survives worktree cleanup and resumes receipt or delivery failures without duplicate close
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_issue_closure.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC3, AC4, AC5, AC12, AC13, AC14, AC15, AC16, AC23

- [ ] AC12–AC15: preparation never closes; only proven intended integration can call the guarded mutation API.
- [ ] Exact prepared head and changed source/test blobs/modes are checked for squash/rebase; ambiguity blocks.
- [ ] AC16: crashes after local close or receipt/publication failure recover without duplicate events or rewritten expectations.
- [ ] AC23: Jira remains advisory; event delivery remains required and observable; excluded rows cannot become false completion.
- [ ] Pending scans are bounded and stable; cleanup/GC do not require reconstructing a diff from a deleted worktree.
- [ ] AC3–AC5, AC13–AC14: signed-history and inline ownership checks fail closed. No stale evidence is repinned.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`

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

- Task: TASK-6471
- Feature: ledger-issue-closure-reliability
- Implementation SHA: fcb117bfd4e4a13ed63321b15e9c0decddee25ea
- Closed at (UTC): 2026-12-30T01:27:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 831s · Tokens: n/a |
