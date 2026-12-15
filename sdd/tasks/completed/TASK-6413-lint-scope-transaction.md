# TASK-6413: Confine the lint pass and recover interrupted writes

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6411, TASK-6412
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Consumes TASK-6411 run_bounded(input_text) in procs.py and TASK-6412 candidate helpers plus LintReport.skipped; also serializes lint.py/test_lint.py writes after TASK-6412.

## Context

Implements spec §3 M1 and its corresponding §4 regressions. Replace whole-file mutation with the seven-step immutable-scope and candidate protocol in spec §2, retaining the exact public run_lint_pass signature.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R7 · reuses `lint.py:150,216`, `models.py:191,220`, `procs.py:92`; search N1 in spec §6 · est. ~320 LOC (whole M1; this task owns only its slice)

- Replace whole-file mutation with the seven-step immutable-scope and candidate protocol in spec §2, retaining the exact public run_lint_pass signature.
- Before apply, recover a provably owned interrupted journal; then require clean tracked worktree/empty index and reject selected untracked/unsafe paths. Resolve the base commit and use it only if ancestor of HEAD; otherwise derive merge-base ownership without changing engine gate bases.
- Capture original source/config bytes and HEAD; derive NUL-delimited rename/copy-aware Git status and literal-path hunk ranges before any tool. New files alone get whole-file authorization; unchanged/deletion-only paths get none; renames/copies and unsupported encodings skip.
- Pin every configured Ruff check/format child to the config path, run from that config directory with relative arguments/stdin filename, and remap report paths to checkout-relative paths. Collect JSON using --no-fix --no-fix-only --no-unsafe-fixes, respecting repository and roster unfixable rules.
- Without Ruff configuration, skip fixes/style diagnostics and run only isolated non-empty error_select correctness rules. Configured Black must still work without Ruff. Do not hide correctness findings on untouched lines.
- Build formatter candidates through explicit stdin, mapping ranges after accepted Ruff edits only as an optimization. Reject entire expanded/invalid-syntax formatter output; keep independently valid Ruff edits only when final original-byte confinement holds.
- Recheck all snapshots before writes. Journal HEAD plus pre-image/candidate blob IDs in this worktree's Git directory before first write; stage/commit only written paths. On error restore only bytes/index entries still provably owned; on ambiguous recovery touch nothing and report interrupted_pass.
- Provide an optional invocation-local overall deadline via private machinery shared with the CLI, preserving the public signature and default engine behavior. Each child gets min(LINT_TIMEOUT_S, remaining), and expired pre-write passes write nothing. Do not use a mutable process-global deadline.
- Report every policy/failure reason using the spec's skipped convention; populate tool_error for actual tool/Git failures. Disabled/read-only/no-op runs must never create source/index/commit changes.

**NOT in scope**: engine.py, new public interfaces/files/dependencies, iterative autofix, changed baseline/test/security gates, host assets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` | MODIFY | Immutable scope, candidate orchestration, owned commits and recovery |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` | MODIFY | Byte-preservation and transaction integration regressions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import asyncio
import ast
import json
import os
import time
from contextvars import ContextVar
from pathlib import Path
from typing import List, Optional, Tuple
import pytest
from parrot.flows.dev_loop.procs import run_bounded
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport
```

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

Public run_lint_pass(cwd: str, changed: List[str], *, config: LintConfig, commit_message: str, diff_base: Optional[str] = None) -> LintReport at lint.py:216 is fixed. changed_line_ranges at :150 returns Tuple[Optional[List[Tuple[int,int]]], str]; inspect error before interpreting None. Existing private _run at :36 calls run_bounded; _format_files at :171 currently mutates live files and may change its private interface. _ruff_findings at :94 currently lacks config pinning. TASK-6411 adds input_text; TASK-6412 creates the three private helpers and skipped field. Engine.merge already passes _consolidate_diff_base's value; leave engine.py untouched. Test fixture helpers: _repo_with_unclean_base at test_lint.py:221 and _repo_with_python_file at :279; existing merge tests use git_sandbox_feature.

Exact existing symbol IDs:

- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#changed_line_ranges`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#_run`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#_format_files`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#_ruff_findings`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#detect_formatter`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#run_bounded`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport`

### Does NOT Exist

- No journal/recovery or invocation deadline transport exists in lint.py; implement private helpers only inside this file.
- None ranges plus an error is NOT full-file authorization. There is no legal missing-base fallback.
- No external transactional fixer, CLI flag to widen scope, or permission to edit engine.py exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#changed_line_ranges",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#_run",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#_format_files",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#_ruff_findings",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#detect_formatter",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#run_bounded",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport"
  ]
}
```

## Implementation Notes

Use the shared main-checkout venv and prefix worktree tests with
`PYTHONPATH=packages/ai-parrot/src`. Do not run `uv sync` in the worktree.
Use Black for Python formatting only within authorized edits; never use a whole-file
autofix as a validation shortcut. Keep logs under `artifacts/logs/FEAT-1025/`.
No new dependency, public API, package or undeclared file is authorized.
Blueprint gaps are planning instructions; delivered source must contain no placeholders.


## Implementation Blueprint

### Steps (in order)

1. Integrate immutable base/path/config/source snapshots and private deadline context — compute permission before transforms and keep concurrent invocations isolated.
2. Replace live Ruff/formatter writes with pinned diagnostic JSON and stdin candidates — only validated final bytes may reach disk.
3. Implement exact-path journal/write/commit/rollback and conservative recovery — timeout or process death must not orphan owned edits or overwrite foreign bytes.
4. Replace unsafe fallback tests and cover nested configs, non-ancestor sibling edits, interrupted writes and deadlines — verify the safety invariant through actual Git state.
5. Retain correctness diagnostics, disabled/no-op behavior and existing engine tests — scope controls writing, not whether errors are visible.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:216`.

```text
async def run_lint_pass(
```

```python
async def run_lint_pass(
    cwd: str, changed: List[str], *, config: LintConfig,
    commit_message: str, diff_base: Optional[str] = None,
) -> LintReport:
    """Apply only verified owned edits; report skips without overwriting state."""
    # FILL IN: spec §2 steps 1–7; use TASK-6412 helpers and TASK-6411 input_text.
    # Recover owned journal BEFORE clean-tree check; read-only mode never recovers.
    # Freeze base/HEAD/config/source; derive scope before Ruff/formatting.
    # For non-ancestor bases use merge-base for ownership, not for engine gates.
    # Run every pinned Ruff child in its config directory; remap paths.
    # Generate candidates without source writes; reject unsafe/syntax-invalid edits.
    # Revalidate snapshots, journal blobs, write/stage/commit exact accepted paths.
    # On error restore only provably owned state; retain journal if ambiguous.
    # Keep whole-file correctness diagnostics and existing report fields.
    # No deadline expiry before writes may cause a source/index/commit mutation.

# Extend private _run to forward input_text and cap each child by remaining time.
# Replace _format_files' live-file behavior with candidate generation/validation.
# FILL IN: private ContextVar-based deadline transport or equivalent invocation-local
# mechanism consumed by the CLI; retain this public signature. Document its name
# and lifetime in TASK-6414's contract before implementing that dependent task.
```

**Why**: Immutable scope, candidate orchestration, owned commits and recovery implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py:246`.

```text
async def test_unusable_diff_base_falls_back_to_whole_file(tmp_path):
```

```python
# REPLACE the anchored unsafe-fallback test, do not preserve its old expectation.
async def test_unusable_diff_base_authorizes_no_writes(tmp_path: Path) -> None:
    """An invalid base produces scope_unavailable with unchanged bytes/index/HEAD."""
    # FILL IN: real Git fixture; assert zero mutations and visible failure; AC5.

async def test_lint_pass_preserves_unrelated_original_bytes(tmp_path: Path) -> None:
    """A two-line enum addition leaves old datetime/import bytes intact."""
    # FILL IN: TASK-5940 reproduction with UP/I configured; AC1, AC3.

async def test_lint_pass_recovers_interrupted_write(tmp_path: Path) -> None:
    """Kill mid-write, then recover exactly the owned pre-images on next apply."""
    # FILL IN: owned and foreign-byte/moved-HEAD cases; AC7, AC15.

async def test_lint_pass_nested_config_and_remerge(tmp_path: Path) -> None:
    """Nested relative policy and sibling-task hunks do not broaden authority."""
    # FILL IN: separate nested per-file-ignore and non-ancestor regressions; AC14.

# FILL IN: no-config/hostile-parent, added/unchanged/deletion-only/rename/copy,
# dirty/staged/untracked/traversal/symlink, stale file/config/HEAD, add/commit failure,
# expired deadline and child budgets, formatter expansion/invalid syntax, missing
# tools, configured Black without Ruff, F401/unfixable, no-op/repeated passes.
# Update tests omitting diff_base to explicitly choose addition/refusal/file opt-in.
# Pure helper tests from TASK-6412 must still run when a Ruff binary is absent;
# move broad module-level tool skipping to only tests requiring real Ruff.
```

**Why**: Byte-preservation and transaction integration regressions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Complete original-snapshot config/scope and stdin candidate pipeline.
- [ ] Implement and test journal lifecycle, exact-path rollback, stale-state refusal and kill recovery.
- [ ] Implement private invocation deadline transport; pin it for the CLI without extending public API.
- [ ] Replace old unsafe expectations and cover every M1 case in spec §4 with byte/index/HEAD assertions.

## Acceptance Criteria

- [ ] Default apply preserves all unrelated original bytes; full-file processing is restricted to verified additions or safeguarded explicit engine file scope (AC1–AC6).
- [ ] Nested config invocations honor path-based settings and non-ancestor bases cannot authorize sibling edits (AC14).
- [ ] Dirty/stale/foreign state is preserved, commits contain only owned candidates, failed add/commit rolls back only owned changes (AC7).
- [ ] Killed apply is recoverable from a per-worktree Git journal, or refuses with interrupted_pass without touching ambiguous state (AC15).
- [ ] Deadline expiry before writing yields zero source/index/commit writes; children honor remaining budget. Disabled/read-only/no-op runs remain mutation-free (AC9).
- [ ] F401/repository unfixable, correctness diagnostics, report shapes and engine merge gates retain behavior (AC8).

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py -q`

## Test Specification

1. Default apply preserves all unrelated original bytes; full-file processing is restricted to verified additions or safeguarded explicit engine file scope (AC1–AC6).
2. Nested config invocations honor path-based settings and non-ancestor bases cannot authorize sibling edits (AC14).
3. Dirty/stale/foreign state is preserved, commits contain only owned candidates, failed add/commit rolls back only owned changes (AC7).
4. Killed apply is recoverable from a per-worktree Git journal, or refuses with interrupted_pass without touching ambiguous state (AC15).
5. Deadline expiry before writing yields zero source/index/commit writes; children honor remaining budget. Disabled/read-only/no-op runs remain mutation-free (AC9).
6. F401/repository unfixable, correctness diagnostics, report shapes and engine merge gates retain behavior (AC8).

Use temporary repositories and controlled tool output for failures; real installed
tools only for the integration cases that require them. Never use provider credentials.
Preserve existing regression coverage and assert observable outputs/state, not implementation details.

## Agent Instructions

1. Work in the FEAT-1025 feature worktree based on `dev`; provision it through
   `parrot sdd worktree ensure` under the sdd-start workflow.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/sdd-lint-diff-scope.json`.
3. Reverify this contract and every dependency-created anchor before editing.
   Update stale contract evidence first; stop on a spec/convention conflict.
4. Implement only the declared files and complete every bounded blueprint gap.
5. Run the Validation Commands and applicable source/asset checks; save evidence.
6. Commit only task-owned implementation files, preserving unrelated staging.
7. Finalize using `parrot sdd task finalize` with real `TaskCompletionEvidence`
   and the exact implementation HEAD. Let it own the Completion Note and move;
   inspect and commit only its returned SDD staged paths. Do not manually move
   this file, fabricate evidence or fall back to legacy close scripts.

## Completion Note


- Task: TASK-6413
- Feature: sdd-lint-diff-scope
- Implementation SHA: 6f6df023a1f80bbe42ff5ce4542eba7a9cbe08f1
- Closed at (UTC): 2026-12-14T18:59:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (attempt 1 kimi-k3 empty_delivery) · Duration: 1060s+200s · Tokens: n/a |
