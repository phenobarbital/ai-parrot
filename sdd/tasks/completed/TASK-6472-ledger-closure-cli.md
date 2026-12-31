# TASK-6472: Closure CLI actions, JSON outcomes and safe default migration

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6471
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M4. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses Existing CLI at `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349`; Git/gh pattern at `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:438`; no closure merge-proof/retry coordinator (Does NOT Exist N4, query: `rg -g '*.py' -e confirm_closure -e retry_closures packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G2–G3, G6, AC12–AC17 · est. 260 LOC for M4 (shared across its subtasks).

- Extend existing resolve-issues dispatch with plan, record-resolution, prepare, confirm, retry and status.
- Accept existing feature-id/actor flags where meaningful; default omitted action to plan with a migration warning.
- Use exact action-specific required arguments, one JSON report and exit precedence 2 > 3 > 4 > 0.
- Ensure dry-run/read-only actions create no store, pin, ref, fetch, delivery or Jira side effect; report missing local proof.
- Keep the Python compatibility signature unchanged; do not expose claim actions until their implementation task lands.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | Scoped update described in its blueprint |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from parrot.sdd.scripts.close_resolved_issues import main
# Dependency TASK-6471 provides:
from parrot.sdd.scripts.issue_closure import prepare_closure, confirm_closure, retry_closures
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349
def main(argv: list[str] | None = None) -> int:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:244
def close_resolved_issues(
    *,
    worktree: Path,
    index_path: Path,
    base: str,
    feature_id: str | None = None,
    actor: str = "agent:sdd-done",
    dry_run: bool = False,
    changed_files: set[str] | None = None,
    ledger: LedgerRunner = _default_runner,
) -> CloseReport:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/project.py:1294
def load_effective_config(root: Path, env: str | None = None) -> WikiEffectiveConfig:
```

### Does NOT Exist

- No new CLI noun or hook event is needed; resolve-issues is already mounted.
- A prepared operation is not a closed issue; status must not invent success for excluded candidates.
- Claim dispatch is added by the following task; do not ship placeholder handlers.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#close_resolved_issues",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#load_effective_config"
  ]
}
```

## Implementation Notes

Pass the same confined inline `--index` through record-resolution, plan and prepare. The host supplies
the file. The CLI must never invent a missing index or silently fall back to a feature. Validate the path
and run ID before calling the pure planner. Plan reports unverified binding requirements without writes.
Show actionable failures for stale signing evidence and unresolved host prerequisites. Test the argument
matrix with an ignored inline index and with a missing or mismatched file.

Consumes prepare_closure/confirm_closure/retry_closures from TASK-6471 (packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py); its dependency path includes the earlier packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py and packages/ai-parrot/tests/sdd/test_close_resolved_issues.py writers.



Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Add action parsing at the existing main entry point — installed and repository callers must share semantics.
2. Dispatch lazily and preserve the compatibility function — avoid circular imports between planner and coordinator.
3. Implement side-effect-free status/dry-run and phase-specific JSON — operators need a reliable pending/conflict signal.
4. Update moved CLI cases — validate every exit class and absence of mutation in previews.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:` (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131)
# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349
def main(argv: list[str] | None = None) -> int:
    """Dispatch bounded closure actions, returning one JSON report and meaningful exit status."""
    # FILL IN: argparse per-action requirements and compatibility flags; AC17.
    # FILL IN: lazily import the three coordinator functions only for required actions.
    # FILL IN: read-only/dry-run paths, normalized reports, 2 > 3 > 4 > 0; AC17.
    raise NotImplementedError
```

**Why**: Preserve the installed CLI mount while making failures actionable and preventing old no-action invocations from closing early.

### `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` (MODIFY)

```python
# MODIFY the transferred suite from TASK-6468; preserve existing cases and fixtures.
# Anchor: `ISSUE_A = "issue:aaaaaaaaaaaa"`; base source verified: tests/sdd_scripts/test_close_resolved_issues.py:20.
# occurrences: 1 at the base source (grep -Fxc); verify again at the destination after the move.
# FILL IN: add argument matrix, default migration, JSON/exit aggregation and dry-run spies; AC17.
# Cover errors without using a live ledger, Jira, fetch or real worker.
```

**Why**: CLI compatibility is checked at the moved suite; inspect its current dependency-produced anchors before editing.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC17

- [ ] AC17: all six closure actions accept the documented arguments and produce one JSON report.
- [ ] Omitted action plans with a visible migration warning; no force or premerge close remains in the helper.
- [ ] Invalid/unsupported=2, conflict=3, pending=4, completed requested action=0 with documented aggregate precedence.
- [ ] Dry-run/status/plan neither create storage nor perform network, ref, ledger, outbox or Jira writes.
- [ ] Inline calls require the same validated index. Preview and error paths never create the file.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`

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

- Task: TASK-6472
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 259a2950c70932087bd999af2a8c1e5bd2c2007b
- Closed at (UTC): 2026-12-30T01:42:12+00:00
- Fix commits: 4c661bd763518a754e0e9699446f2f0b5ea7bda9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 616s · Tokens: n/a |
