# TASK-6907: Verify scratch isolation and workflow coverage

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6906, TASK-6897, TASK-6891, TASK-6890
**Assigned-to**: unassigned

## Context

The workflow and Python contracts must agree in a fresh clone, a linked checkout and the packaged kit.

## Scope

**Ladder**: R6 · reuses `contribution_dir` — verified: `packages/ai-parrot/src/parrot/experts/contributions.py:37`, `tempfile.mkdtemp` · est. ~40 LOC
**Ladder**: R6 · reuses existing command text and the primary-checkout idiom · est. ~0 LOC
**Ladder**: R6 · reuses existing `--cases` option and inline evidence · est. ~5 LOC

- Test both storage lifetimes and scan tracked instructions.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_state_tracking.py` | MODIFY | Test both storage lifetimes and scan tracked instructions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Existing subprocess, pathlib.Path and pytest. Use `from parrot.sdd.installer import GITIGNORE_BLOCK` and `from parrot.sdd.scripts.worktree_environment import research_root, research_dirs` from prerequisites.

### Existing Signatures to Use

- `packages/ai-parrot/tests/sdd/test_state_tracking.py:23` — `def test_research_state_is_ignored(rel: str) -> None`
- `packages/ai-parrot/tests/sdd/test_state_tracking.py:32` — `def test_contracts_are_tracked(rel: str) -> None`
- `packages/ai-parrot/tests/sdd/test_state_tracking.py:15` — `def _ignored(rel: str) -> bool`
- `packages/ai-parrot/tests/sdd/test_state_tracking.py:12` — `ROOT`
- `packages/ai-parrot/src/parrot/sdd/installer.py:51` — `GITIGNORE_BLOCK`

### Does NOT Exist

- No broader primary artifacts grant or scratch cleanup service exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_state_tracking.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#test_research_state_is_ignored",
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#test_contracts_are_tracked",
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#_ignored",
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#ROOT",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#GITIGNORE_BLOCK"
  ]
}
```

## Implementation Notes

TASK-6906 adds the wiki regression to the same test_state_tracking.py file. TASK-6897 regenerates the packaged flow documents inspected here. TASK-6891 defines repository and installer ignore rules. TASK-6890 provides the sandbox grants asserted by the scratch test.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Reuse the existing state tracking suite for cross-checks to keep one source of truth for ignored paths.
2. Exercise scratch and resumption with synthetic repositories so no local inputs are needed.
3. Scan only declared command, skill and template sources and twins. Distinguish run output and Jira intents from research and confirm active tasks still pass.

### `packages/ai-parrot/tests/sdd/test_state_tracking.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_state_tracking.py:23 · occurrences: 1 (grep -Fc)
# Anchor: def test_research_state_is_ignored(rel: str) -> None:
# Retain the old ignored-state tests. Add protected research, terms and scratch paths.
def test_scratch_is_local_and_ignored(tmp_path: Path) -> None:
    """Private scratch is disposable while the shared checkpoint survives."""
    # FILL IN: AC18 create temporary primary and linked checkouts. Test repository
    # and installer rules separately via git check-ignore. Verify the shared state
    # remains usable with no scratch. Ensure no new primary artifacts grant exists.

def test_flow_documents_do_not_write_state() -> None:
    """Every published host variant uses private research and public staging only."""
    # FILL IN: AC5 and AC6 scan commands, skills, workflows, templates and their
    # packaged copies. Allow only Jira intent and actual E2E output under state.
    # Check private staging and expected-file lists as well as write commands.
```

**Why** — The workflow and Python contracts must agree in a fresh clone, a linked checkout and the packaged kit.

### FILL IN checklist

- [ ] `test_state_tracking.py` — Test both storage lifetimes and scan tracked instructions. Check AC5, AC6, AC13, AC18 as applicable.

## Acceptance Criteria

Covers: AC5, AC6, AC13, AC18

- [ ] Both ignore policies protect local scratch while shared checkpoints survive its absence.
- [ ] Flow scans catch old writes and private staging across host variants and assets without flagging E2E and Jira exceptions.
- [ ] Active citation and spike regressions still pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_state_tracking.py -q`

## Test Specification

Scan only declared command, skill and template sources and twins. Distinguish run output and Jira intents from research and confirm active tasks still pass. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6907
- Feature: private-sdd-research
- Implementation SHA: 26529f9a5d945c93a32d636dd16e788b224029d8
- Closed at (UTC): 2026-12-30T11:11:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| verification | Verified both ignore policies, exact research grant, scratch removal and checkpoint survival. Checked host and package parity and staging. All 16 state tests passed on host. |
