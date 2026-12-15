# TASK-6415: Route the stop hook through the scoped lint CLI

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6414
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Consumes TASK-6414's parrot sdd lint apply CLI. Owns only the hook, its exact packaged mirror and test_sdd_worker_format_hook.py; disjoint from TASK-6416's instructions/contract tests.

## Context

Implements spec §3 M3 and its corresponding §4 regressions. Retain JSON agent_type/cwd input, non-worker no-op, PARROT_SKIP_SDD_FORMAT, protected-branch and in-progress Git operation guards, advisory exit 0 and read-only pylint behavior.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R7 · reuses existing hook and host assets in spec §6; search N3 in spec §6 · est. ~35 LOC plus instruction edits (whole M3)

- Retain JSON agent_type/cwd input, non-worker no-op, PARROT_SKIP_SDD_FORMAT, protected-branch and in-progress Git operation guards, advisory exit 0 and read-only pylint behavior.
- Find exactly one per-spec/per-brief index matching this worktree branch by feature ID, brief key or slug; use that index's base_branch as origin/<base_branch>. Missing/ambiguous index or unresolved ref reports/skips; no repo config/origin HEAD/HEAD~1 fallback.
- Resolve parrot from PATH, then existing worktree/project/shared-checkout venv candidates. Invoke parrot sdd lint apply --worktree <cwd> --base origin/<base_branch> --deadline-s 120 once.
- Remove direct Black/Ruff writes and hook-owned add/commit logic. Read skipped/tool_error even on exit 1; failure-class reasons do not count as a performed pass. Missing CLI/base or dirty worktree cannot trigger a fallback.
- Retain the 150-second pylint cap and 300-second enclosing hook timeout. Use the existing asset sync command to regenerate only the declared mirror and verify parity.

**NOT in scope**: Hook timeout settings, instructions/closeout, CLI internals, new helpers/files, permission/model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/hooks/sdd-worker-format.sh` | MODIFY | One bounded shared lint invocation |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh` | MODIFY | Regenerated hook mirror |
| `packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py` | MODIFY | Hook base, lookup and refusal regressions |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
import pytest
```

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

The hook's header at .claude/hooks/sdd-worker-format.sh:2 occurs once; guards precede its old file discovery at :58 and direct Black at :119. test_sdd_worker_format_hook.py:20 HOOK points to the packaged asset, _repo(tmp_path: Path, pyproject: str) -> tuple[Path,dict[str,str]] at :37 creates a real repo and fake Black, _run(repo: Path, env: dict[str,str]) -> subprocess.CompletedProcess[str] at :67 sends existing JSON. asset_source_for(target: str) -> str at scripts/sdd/check_asset_sync.py:141 maps exact source/mirror pairs; --write and --check are supported. TASK-6414 creates the CLI; its report/exit protocol is spec §2. Use shell/jq already present in the hook and tests.

Exact existing symbol IDs:

- `sym:packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py#_repo`
- `sym:packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py#_run`
- `sym:scripts/sdd/check_asset_sync.py#asset_source_for`

### Does NOT Exist

- Current hook has no shared lint CLI dispatch or per-flow unique-index base resolver.
- No legitimate HEAD~1 or direct Black fallback remains after this task; missing CLI is a reported skip.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/hooks/sdd-worker-format.sh",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py#_repo",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py#_run",
    "sym:scripts/sdd/check_asset_sync.py#asset_source_for"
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

After source edits run `python scripts/sdd/check_asset_sync.py --write`, inspect the resulting diff, then `python scripts/sdd/check_asset_sync.py --check` and `git diff --check`. Regenerate/stage only the declared mirrors; if unrelated drift appears, report it without including or reverting another task's changes.


## Implementation Blueprint

### Steps (in order)

1. Preserve guards and replace base discovery with unique flow-index matching — the repository default can differ from a feature's base.
2. Replace formatting/staging/committing with one resolved CLI call — a single implementation must own mutation/recovery.
3. Retain bounded read-only pylint and inspect failure reports — advisory completion must not claim failed lint ran.
4. Regenerate the declared hook twin and update real shell tests — the tests execute the installed artifact, not only source text.

### `.claude/hooks/sdd-worker-format.sh` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.claude/hooks/sdd-worker-format.sh:2`.

```text
# SubagentStop / Stop hook — run black + pylint after an sdd-worker finishes.
```

```bash
# Replace the header and mutation path; preserve existing guards and note().
# FILL IN: unique per-spec/per-brief index match for BRANCH; AC11.
# FILL IN: validate origin/<index.base_branch>; never guess another base.
# Resolve PARROT from PATH, then existing .venv/bin fallback candidates.
# The shared pass is the sole source/index/commit writer:
"$PARROT" sdd lint apply --worktree "$CWD" --base "origin/$BASE_BRANCH" --deadline-s 120
LINT_RC=$?
# FILL IN: capture/parse JSON and show skipped/tool_error on every exit.
# No direct Black/Ruff, git add or git commit in the hook.
# Keep read-only pylint at timeout 150 and final advisory exit 0.
```

**Why**: One bounded shared lint invocation implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh:2`.

```text
# SubagentStop / Stop hook — run black + pylint after an sdd-worker finishes.
```

```bash
# Regenerate from .claude/hooks/sdd-worker-format.sh with the existing
# python scripts/sdd/check_asset_sync.py --write workflow.
# Preserve packaged_bytes normalization; do not hand-maintain this twin.
# FILL IN: inspect diff and stage only this declared mirror (AC12).
```

**Why**: Regenerated hook mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py:86`.

```text
def test_black_runs_and_commits_when_repository_configures_it(tmp_path: Path) -> None:
```

```python
# Replace direct-Black success expectations with a fake parrot recording argv.
def test_hook_uses_flow_base_and_deadline(tmp_path: Path) -> None:
    """A staging-based flow overrides repository dev and receives 120 seconds."""
    # FILL IN: matching feature/brief index, origin/staging, one CLI call; AC11.

def test_hook_finds_shared_venv_cli(tmp_path: Path) -> None:
    """A linked worktree without parrot on PATH uses the shared venv."""
    # FILL IN: real git worktree and fake shared executable; AC11.

def test_hook_refusals_never_mutate(tmp_path: Path) -> None:
    """Missing/ambiguous base, missing CLI and failure reports cannot fallback."""
    # FILL IN: assert source/index/HEAD stable and fake Black never invoked.
    # Cover dirty tree, exit 2, exit 1 with failure, non-worker/protected/in-progress.
# Retain a read-only pylint invocation/budget assertion; no real environment edits.
```

**Why**: Hook base, lookup and refusal regressions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Complete exact flow-index identification and CLI fallback lookup.
- [ ] Implement report-aware hook dispatch without independent write paths.
- [ ] Regenerate twin and complete shell regressions for every refusal and guard.

## Acceptance Criteria

- [ ] Hook invokes the shared CLI once with matching flow base and --deadline-s 120, including staging and brief cases (AC10/AC11).
- [ ] PATH and shared-venv CLI discovery work; missing/ambiguous index/ref/CLI and dirty/error cases preserve source/index/HEAD with no direct fallback (AC11).
- [ ] Guard behavior, advisory exit 0, 150-second pylint cap and 300-second outer timeout remain unchanged (AC11).
- [ ] Source and shipped hook match existing packaging rules, and packaged-hook regressions pass (AC12).

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py -q`

## Test Specification

1. Hook invokes the shared CLI once with matching flow base and --deadline-s 120, including staging and brief cases (AC10/AC11).
2. PATH and shared-venv CLI discovery work; missing/ambiguous index/ref/CLI and dirty/error cases preserve source/index/HEAD with no direct fallback (AC11).
3. Guard behavior, advisory exit 0, 150-second pylint cap and 300-second outer timeout remain unchanged (AC11).
4. Source and shipped hook match existing packaging rules, and packaged-hook regressions pass (AC12).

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


- Task: TASK-6415
- Feature: sdd-lint-diff-scope
- Implementation SHA: e8166c9ef2f4bc0fea9ec75261cb973c4be2b982
- Closed at (UTC): 2026-12-14T22:21:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: native-sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a. Protected .claude hook applied from host (85b754e6c4). |
