# TASK-6982: Recognize standing paths in delivery fidelity

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6981, TASK-6965
**Assigned-to**: unassigned

## Context

§3 M11 · Protect `sdd/standing/`. A declaration cannot authorize owner-controlled notes.

TASK-6981 supplies STANDING_PREFIX in protected_paths.py. TASK-6965 supplies previous fidelity.py edit.

## Scope

**Ladder**: R7 · reuses `refuse_protected_write` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27`, `_dirty_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786`. Does NOT Exist `STANDING_PREFIX` (query: `rg STANDING_PREFIX packages/ai-parrot/src/parrot/flows/dev_loop`) · est. ~45 LOC

- Include standing data in protected SDD state.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | Include standing data in protected SDD state |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.flows.dev_loop.protected_paths import STANDING_PREFIX
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:24` · `PROTECTED_SDD_PREFIXES` · `PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:28` · `is_protected_sdd_path` · `def is_protected_sdd_path(path: str) -> bool:`

### Does NOT Exist

- The prefix tuple currently covers only task and ledger state. A trailing slash test alone misses the directory.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#PROTECTED_SDD_PREFIXES",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#is_protected_sdd_path"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Import the shared constant and extend the prefix tuple so the existing fidelity gate classifies descendants.
2. Handle the bare directory explicitly and verify a similarly prefixed sibling remains ordinary. Preserve existing ledger and task checks.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:24` · occurrences: 1 (verified with `grep -Fc` for ``PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")``).

```python
from parrot.flows.dev_loop.protected_paths import STANDING_PREFIX
PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/", STANDING_PREFIX)

def is_protected_sdd_path(path: str) -> bool:
    """Identify orchestrator state and the standing directory, including its root."""
    # FILL IN: handle the exact standing directory and prefix membership.
```

**Why** — A declaration cannot authorize owner-controlled notes.

### FILL IN checklist

- [ ] `fidelity.py` — Include standing data in protected SDD state. Follow M11 and the criteria below.

## Acceptance Criteria

Covers: AC27, AC39

- [ ] is_protected_sdd_path rejects the bare directory and descendants while preserving unrelated sibling, ledger and task behavior.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py::test_fidelity_allows_declared_sdd_docs_never_protected_state -q`

## Test Specification

Handle the bare directory explicitly and verify a similarly prefixed sibling remains ordinary. Preserve existing ledger and task checks.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6982
- Feature: memory-design-standing
- Implementation SHA: 04053164e76564e3ebd957f38b6bad466f9e514d
- Closed at (UTC): 2027-01-01T01:50:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 42s · Tokens: 79360 (subagent total) |
