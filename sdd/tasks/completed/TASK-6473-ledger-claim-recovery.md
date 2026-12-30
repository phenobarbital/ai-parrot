# TASK-6473: Revision-bound claim ownership and conservative recovery

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6472
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M5. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses Session naming at `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:765`; no tri-state ownership audit (Does NOT Exist N5, query: `rg -g '*.py' -e ClaimBinding -e audit_claims -e release_claim packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G4–G5, AC18–AC21 · est. 160 LOC for M5 (shared across its subtasks).

- Implement bind_claim, audit_claims and release_claim with the exact spec signatures; add their three CLI actions.
- Use host/boot/PID/start token and optional tmux session/pane identity; treat inaccessible/foreign/legacy ownership as unknown.
- Persist launch_pending before delegation and change binding only after successful handoff for the same lifecycle revision.
- Re-probe and recheck binding under binding-lock then ledger-transaction ordering; prefer pending closure over releasing duplicate work.
- Require per-issue reason/revision; reviewed-orphan is explicit and can never override a matching active observation.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | CREATE | Declared implementation/test starting point |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/tests/sdd/test_issue_claims.py` | CREATE | Declared implementation/test starting point |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from pathlib import Path
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClaimAudit, GuardedMutationResult
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
from parrot.knowledge.wiki.ledger.service import LedgerService
import pytest
# Additional blueprint/test imports (new modules come from this task or its named dependencies):
from parrot.sdd.scripts.issue_claims import bind_claim, audit_claims, release_claim
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:765
def tmux_session_name(feature_id: str, slug: str) -> str:

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:828
def live_worker_sessions(primary: Path) -> list[str]:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:195
class LedgerService:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349
def main(argv: list[str] | None = None) -> int:
```

### Does NOT Exist

- N5: no revision-bound ClaimBinding/audit_claims/release_claim implementation exists at base.
- live_worker_sessions returning [] does not prove inactivity; never call it as release authority.
- No TTL, heartbeat service, bulk force release or process killing is in scope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_claims.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#tmux_session_name",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#main"
  ]
}
```

## Implementation Notes

**Produced by TASK-6469.** Release and handoff hold `ClosureStore._binding_lock(issue_id, revision)` before the
ledger transaction. Inside it write with `ClosureStore._write_binding` (run off the event loop); `bind_claim` takes
the same lock and fails there.

**Voluntary withdrawal (§2).** Add `--owner-binding FILE` to release-claim only. Reject combination
with `--reviewed-orphan`. Parse the supplied file as a bounded, strict `ClaimBinding`. Require the
original running binding under lock and the exact actor, execution key, issue and revision. Verify
host, boot, PID and start token independently against the caller or a bounded walk of its ancestors.
Refuse on unknown identity, another active owner, replaced binding, pending launch, handoff or pending
closure. Disallow rebinding a running owner to obtain release authority. Never derive voluntary mode from
a positive probe, audit, timeout or actor name. Record the withdrawal reason with the guarded unclaim.
An invocation from another session holding a copy of the same file must fail. Default and reviewed-orphan
recovery keep their existing activity checks. On dry-run perform no binding or ledger mutation.

Consumes completed closure dispatch from TASK-6472 (packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py) and serializes that writer; transitively consumes ClosureStore, guarded LedgerService and pending-closure classification.



Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Implement bounded direct process/pane probes — permission failure must remain distinguishable from absence.
2. Persist launch and handoff binding transitions — a dead parent must not permit release while a child starts.
3. Recheck under the shared lock ordering and route pending closure first — avoid releasing completed work for duplication.
4. Add the three action handlers and exercise their dry-runs — no implicit reviewed-orphan escalation is allowed.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` (CREATE)

```python
"""Conservative host activity audit and explicit guarded claim recovery."""
from pathlib import Path
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClaimAudit, GuardedMutationResult
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore
from parrot.knowledge.wiki.ledger.service import LedgerService

async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:
    """Verify ownership and execution identity before persisting a binding or handoff."""
    # FILL IN: exact lifecycle, launch_pending before child starts, handoff after success; AC18.
    raise NotImplementedError

async def audit_claims(*, repo_root: Path) -> list[ClaimAudit]:
    """Read bounded process/tmux observations; unknown never means inactive."""
    # FILL IN: host/boot/PID/starttime/pane identity; positive active wins; AC19.
    raise NotImplementedError

async def release_claim(
    *, repo_root: Path, issue_id: str, expected_revision: str, reason: str, reviewed_orphan: bool = False,
    owner_binding: ClaimBinding | None = None,
) -> GuardedMutationResult:
    """Re-probe under the binding lock, prefer closure recovery and release only the exact eligible claim."""
    # FILL IN: distinguish verified voluntary withdrawal from both recovery modes.
    # FILL IN: binding-then-ledger lock order, hash recheck, explicit reviewed override; AC20–AC21.
    raise NotImplementedError
```

**Why**: The launcher intentionally collapses probe errors to an empty list; recovery needs its own conservative tri-state observation.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:` (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131)
# Within main, extend only the existing action parser/dispatch.
# FILL IN: bind-claim --root --binding-file, audit-claims --root, release-claim --root
#          --issue --expected-revision --reason [--reviewed-orphan | --owner-binding FILE].
# Lazy import bind_claim/audit_claims/release_claim; preserve action report and exit rules; AC17–AC21.
# Dry-run never writes a binding, releases a claim or retries a closure.
```

**Why**: Serialize this edit after closure dispatch so claim recovery shares the same validated CLI behavior.

### `packages/ai-parrot/tests/sdd/test_issue_claims.py` (CREATE)

```python
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.sdd.scripts.issue_claims import bind_claim, audit_claims, release_claim

class TestClaimRecovery:
    """Exercise the acceptance boundaries owned by this task."""
    @pytest.mark.asyncio
    async def test_activity_identity(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """PID reuse, reboot, foreign hosts, missing binding and denied tmux never produce false inactive ownership"""
        # FILL IN: construct controlled inputs and assert PID reuse, reboot, foreign hosts, missing binding and denied tmux never produce false inactive ownership
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_voluntary_withdrawal(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Only a verified running owner can withdraw before delegation."""
        # FILL IN: same supervisor, copied file, unknown PID, changed revision, pending closure and dry-run.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_handoff_and_release_race(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """binding handoff and release cannot cross under the binding-then-ledger lock order"""
        # FILL IN: construct controlled inputs and assert binding handoff and release cannot cross under the binding-then-ledger lock order
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_pending_and_reviewed_override(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """pending closure is recovered first and explicit reviewed-orphan cannot override a positive active observation"""
        # FILL IN: construct controlled inputs and assert pending closure is recovered first and explicit reviewed-orphan cannot override a positive active observation
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_issue_claims.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC17, AC18, AC19, AC20, AC21

- [ ] AC18–AC19: claim bindings match effective revisions; unknown and handoff-pending remain visible and unreleased.
- [ ] AC20: default release requires positively inactive identity plus exact revision; reviewed-orphan requires an explicit reason and no active observation.
- [ ] AC21: pending closure takes precedence; recovery never rewrites ownership expectations or kills a process.
- [ ] All process/tmux probes are bounded (tmux five seconds); read-only audit creates no files and exposes no full command lines.
- [ ] Claim action JSON, validation and dry-run obey AC17 alongside existing closure actions.
- [ ] Only the original, verified running supervisor may withdraw voluntarily. Forged, stale, unknown and conflicting requests append nothing.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_issue_claims.py -q`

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

- Task: TASK-6473
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 7a9bf1fe40c828767cc926cd4b2db31428bbfea8
- Closed at (UTC): 2026-12-30T02:00:49+00:00
- Fix commits: 7bb35db39cbac1fb747cb3a2d7d53e1c16b84640

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 825s · Tokens: n/a |
