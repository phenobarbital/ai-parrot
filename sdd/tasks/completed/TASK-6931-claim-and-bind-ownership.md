# TASK-6931: Claim ownership: joint claim and bind, manual worker adoption and strict probes

**Feature**: FEAT-1101 — Ledger Claim Ownership and Closure Recovery Fixes
**Spec**: `sdd/specs/scripts-issue-claims-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6930
**Assigned-to**: unassigned
**Discovered-from**: `issue:7b559f3f3fd8`
**Discovered-from**: `issue:434362d826c3`
**Discovered-from**: `issue:f9942ec169cc`
**Discovered-from**: `issue:baaaf6eb8d59`
**Discovered-from**: `issue:ac67579bfbb8`
**Discovered-from**: `issue:9f283eb62d0a`

---

## Context

Spec §3 Module 2. A first binding is accepted from any live process, so a stranger can take over an unbound claim. A worker started by hand after a failed launch can never be recorded. Malformed tmux data reads as `inactive`.

---

## Scope

**Ladder**: R7 · reuses `_supervisor_owns` (`issue_claims.py:157`) · est. 150 LOC

- Add `claim_and_bind`: verify the supervisor first, claim, read the new revision, write the binding.
- Add `adopt_worker` for a `launch_pending` binding.
- Return `unknown` for a pane ID that is not `%<digits>` and for a listing with any unparseable line.
- Use `ClosureStore.scan()` in the audit and the release check; keep release blocked while an operation is unreadable.
- Quote the root in every printed recovery command with `shlex.quote`; replace `_canonical_json` with the store's `_json_bytes`.

**NOT in scope**: Refusing a detached first binding in `bind_claim` and all CLI changes (TASK-6933, which migrates the tests that rely on it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | MODIFY | `claim_and_bind`, `adopt_worker`, strict tmux parsing, scan-based checks, quoted commands |
| `packages/ai-parrot/tests/sdd/test_issue_claims.py` | MODIFY | Regression tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `cccadff893`. Re-check every anchor before editing: dependencies change these files.

### Verified Imports
```python
import shlex  # stdlib
from parrot.knowledge.wiki.ledger.closure_store import _MANIFEST_LIMIT, ClosureStore, _json_bytes  # verified: closure_store.py:29, :274, :59
from parrot.flows.dev_loop import feature_launcher  # verified: parrot/sdd/launch_cli.py:95; import it inside the function
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py
def _probe_tmux(binding: ClaimBinding) -> _Probe | None:  # line 114
def _supervisor_owns(binding: ClaimBinding) -> bool:  # line 157
async def _pending_closure(store: ClosureStore, issue_id: str, revision: str) -> list[str]:  # line 194
async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:  # line 207
async def audit_claims(*, repo_root: Path) -> list[ClaimAudit]:  # line 269
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
def live_worker_sessions(primary: Path) -> list[str]:  # line 828
def _session_path(name: str) -> Path | None:  # line 791
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
async def claim(self, issue_id: str, actor: str) -> bool:  # line 512
```

### Does NOT Exist
- ~~`claim_and_bind`~~, ~~`adopt_worker`~~ — this task creates them
- ~~`LedgerService.claim` returning a revision~~ — it returns `bool`; call `issue_expectation` afterwards
- No secret in a claim: `claimed_by` is printed by `audit-claims` and proves nothing

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_claims.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py#_probe_tmux",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py#_pending_closure",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py#audit_claims",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py#release_claim"
  ]
}
```

---

## Implementation Notes

- After claiming, require `expectation.claimed_by == actor` and write with an expected hash of `None` under the binding lock. If anything fails after the claim, raise an error that says the claim exists but is unbound and names its revision.
- `adopt_worker` authorizes by evidence, not by the caller's word: the session must be in `live_worker_sessions(primary)` and its start directory must be a registered worktree (`git worktree list`) named for the execution key. `FEAT-<N>` matches `feat-FEAT-<N>-*`; `BRIEF-<KEY>` matches `fix-<KEY>-*` or `hotfix-<KEY>-*`. Compare the whole key and the separator, so FEAT-10 never matches FEAT-101.
- Refuse while the launcher is positively active, unless `_supervisor_owns` says the caller is that launcher. Recheck revision, phase and binding hash under the lock.
- Never touch claims automatically: both functions run only on an explicit host action and refuse in a sandbox.

---

## Implementation Blueprint

### Steps (in order)
1. Reproduce the malformed tmux cases as failing tests — *why*: they are the smallest defect.
2. Add `claim_and_bind` with a real ledger test and a PID that is not an ancestor — *why*: nothing may be claimed for a foreign supervisor.
3. Add `adopt_worker` with session and worktree doubles for each refusal — *why*: every refusal is an acceptance criterion.
4. Switch the audit and release to `scan()` — *why*: healthy closures stay visible.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:' packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py)
# AT `async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:207)
async def claim_and_bind(
    *, repo_root: Path, issue_id: str, actor: str, execution_key: str, supervisor_pid: int
) -> ClaimBinding | None:
    """Claim an open issue for a verified ancestor process and write its first binding.

    Returns ``None`` when the issue is not open. Nothing is claimed for a process that is not an ancestor.
    """
    if in_sandbox():
        raise PermissionError("Claiming with a binding requires the host.")
    # FILL IN: build the identity, check _supervisor_owns, claim, re-read, write — bounded by AC1


async def adopt_worker(
    *, repo_root: Path, issue_id: str, expected_revision: str, tmux_session: str, reason: str
) -> ClaimBinding:
    """Record the live worker of the binding's own execution after a failed or interrupted launch."""
    if in_sandbox():
        raise PermissionError("Worker adoption requires the host.")
    reason = _validate_reason(reason)
    # FILL IN: checks under the binding lock, then phase="handed_off" with pane identity — bounded by AC5, AC6
```
**Why**: Insert above `bind_claim`, whose behaviour stays unchanged in this task. Log the adoption reason with the module logger.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'if not binding.tmux_pane.startswith("%"):' packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py)
# AT `if not binding.tmux_pane.startswith("%"):` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:120)
    if not re.fullmatch(r"%[0-9]+", binding.tmux_pane):
        return "unknown"
    # FILL IN: after the listing, any line that is not "%<n> <0|1> <session>" makes the result unknown — AC12
```
**Why**: A successful but malformed listing observes nothing.

### FILL IN checklist
- [ ] `claim_and_bind` — order and partial-failure message; bounded by AC1
- [ ] `adopt_worker` — worktree match and refusals; bounded by AC5 and AC6
- [ ] `_probe_tmux` — strict parsing; bounded by AC12

---

## Acceptance Criteria

Covers: AC1, AC5, AC6, AC12

- [ ] Claim and binding carry the same revision and the caller's process
- [ ] Only the live worker of the claim's own execution key can be adopted
- [ ] Unreadable operations keep release blocked and stay visible in the audit

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_claims.py -q`

---

## Test Specification

Add `test_claim_and_bind_records_the_caller`, `test_foreign_supervisor_claims_nothing`, `test_adopt_worker_accepts_only_its_own_live_worktree` (parametrized over the refusals) and `test_malformed_tmux_data_is_unknown`. Give the `_Store` double a `scan` method.

---

## Agent Instructions

1. Work in the FEAT-1101 worktree. Read the spec and check that every dependency is `done` in `sdd/tasks/index/scripts-issue-claims-fixes.json`.
2. Verify the Codebase Contract before writing code, then implement the blueprint and complete every `FILL IN`.
3. Reproduce each defect with a failing test before fixing it. Run the Validation Commands with every
   `packages/*/src` of the worktree on `PYTHONPATH`.
4. Commit only the listed files. Record one resolution assertion per `Discovered-from` issue only when every task
   citing it is done.

---

## Completion Note

- Task: TASK-6931
- Feature: scripts-issue-claims-fixes
- Implementation SHA: 9d1c589785e8a8964c65da306d3f9290cbfb67d7
- Closed at (UTC): 2026-12-30T23:02:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 (first: gpt-6.1-terra stopped with no change) · Duration: 548s · Tokens: n/a |
