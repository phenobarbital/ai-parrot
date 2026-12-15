# TASK-6416: Unify worker and closeout instructions across shipped hosts

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6414
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Consumes TASK-6414's lint check/apply verbs and modifies its newly created test_lint_scope_contract.py, serializing that shared writer. Instruction sources/mirrors are disjoint from TASK-6415's hook; hook behavior is tested in that separate task.

## Context

Implements spec §3 M3 and its corresponding §4 regressions. Replace direct mutation instructions in every declared worker/coder, sdd-done and sdd-fix host source. Capture standalone task-base before implementation, commit code before apply, pass owned paths, and validate/finalize the final HEAD.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R7 · reuses existing hook and host assets in spec §6; search N3 in spec §6 · est. ~35 LOC plus instruction edits (whole M3)

- Replace direct mutation instructions in every declared worker/coder, sdd-done and sdd-fix host source. Capture standalone task-base before implementation, commit code before apply, pass owned paths, and validate/finalize the final HEAD.
- Keep engine-backed lint engine-owned. Consume skips/errors/residual/tool_error without rerunning direct fixers; remove directives authorizing incidental cleanup of old findings.
- For sdd-done Step 4.5 use shared apply normally and check for dry-run with the feature index's own base. Inspect failure-class reasons even on exit 1; retain correctness issue handling and validation/checkpoint refresh.
- For sdd-fix Fast inline build, commit first then shared apply. Update docs/sdd/WORKFLOW.md hand-implementation steps 7/8 to check before commit and apply after it.
- Regenerate every declared shipped twin with the existing asset-sync workflow. Do not add mappings, edit unrelated generated assets, or change models/permissions/push behavior.
- Extend the CLI contract test with exact instruction source/twin coverage and absence of direct mutation/fallback/blanket legacy-cleanup directives. Hook runtime coverage belongs to TASK-6415; keep these new tests independent of its landing order.

**NOT in scope**: Hook source/runtime tests, lint implementation, unrelated closeout stages, manifest mappings, broad historical documentation cleanup.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.codex/agents/sdd-worker.toml` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.claude/agents/sdd-coder.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.claude/commands/sdd-done.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.agent/workflows/sdd-done.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | Regenerated declared host mirror |
| `docs/sdd/WORKFLOW.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.claude/commands/sdd-fix.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.agent/workflows/sdd-fix.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | Shared lint protocol and scoped cleanup instructions |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | Regenerated declared host mirror |
| `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` | MODIFY | Cross-host instruction and parity contract tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from pathlib import Path
import pytest
```

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

Every MODIFY anchor from spec §6 was checked with grep -Fnx against its complete target file and occurs once; each blueprint records the fresh line. Worker standalone instructions currently direct Ruff/Black at .claude/agents/sdd-worker.md:599 and .agents/agents/sdd-worker/agent.md:601. Codex steps start at :92 and already finalize with structured evidence; preserve that adaptation. sdd-done's unsafe full-file block begins at :172 (Claude) / :171 (AGY) and explicitly authorizes old-debt cleanup; replace the whole lint substep. Source/mirror mappings use asset_source_for(target: str) -> str at scripts/sdd/check_asset_sync.py:141; packaged_bytes(data: bytes) -> bytes at :188 normalizes baked guard hooks. No new asset entry means no manifest mapping change. TASK-6414 creates the contract test; its opening docstring is a dependency-produced anchor, not a current-file verification.

Exact existing symbol IDs:

- `sym:scripts/sdd/check_asset_sync.py#asset_source_for`
- `sym:scripts/sdd/check_asset_sync.py#packaged_bytes`

### Does NOT Exist

- No host-specific second lint implementation is authorized.
- The new contract-test docstring does not exist until TASK-6414 lands; verify it then rather than treating an invented line number as evidence.
- No permission to alter agent models, push behavior, installed asset maps or unrelated workflows is included.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": ".claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "docs/sdd/WORKFLOW.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_lint_scope_contract.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:scripts/sdd/check_asset_sync.py#asset_source_for",
    "sym:scripts/sdd/check_asset_sync.py#packaged_bytes"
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

1. Update each source's lint protocol and commit/validation ordering — safe apply requires committed implementation and final-HEAD evidence.
2. Replace closeout/fast-lane instructions and the manual workflow steps — otherwise an alternate surface can reintroduce whole-file churn.
3. Regenerate declared mirrors with the existing sync script — packaging normalization is authoritative.
4. Add instruction and source/twin regression checks — keep source/mirror coverage explicit and leave hook behavior to its own test file.
5. Run asset parity plus installed invocation smoke after regeneration — CLI scenarios must cover the newly documented command lines.

### `.claude/agents/sdd-worker.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.claude/agents/sdd-worker.md:599`.

```text
### e) Validate (in worktree)
```

```text
Standalone task sequence:
1. Capture the task-base SHA before implementation.
2. Implement and commit only the task-owned files.
3. Run parrot sdd lint apply --worktree <wt> --base <task-base-sha>
   --path <each-task-owned-python-path> (repeat --path per literal file).
4. Read skipped/errors/residual and tool_error on every exit; failure-class
   skips are not a performed lint pass. Do not repair unrelated old debt.
5. Validate the final source and finalize against the final implementation HEAD.
Engine-backed sequence: consume engine lint reports; no independent direct fixer.
FILL IN: integrate into the host's existing steps without duplicating commits
or moving finalization before post-lint validation (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.agents/agents/sdd-worker/agent.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.agents/agents/sdd-worker/agent.md:601`.

```text
### e) Validate (in worktree)
```

```text
Standalone task sequence:
1. Capture the task-base SHA before implementation.
2. Implement and commit only the task-owned files.
3. Run parrot sdd lint apply --worktree <wt> --base <task-base-sha>
   --path <each-task-owned-python-path> (repeat --path per literal file).
4. Read skipped/errors/residual and tool_error on every exit; failure-class
   skips are not a performed lint pass. Do not repair unrelated old debt.
5. Validate the final source and finalize against the final implementation HEAD.
Engine-backed sequence: consume engine lint reports; no independent direct fixer.
FILL IN: integrate into the host's existing steps without duplicating commits
or moving finalization before post-lint validation (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.codex/agents/sdd-worker.toml` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.codex/agents/sdd-worker.toml:92`.

```text
Per-task execution:
```

```text
Standalone task sequence:
1. Capture the task-base SHA before implementation.
2. Implement and commit only the task-owned files.
3. Run parrot sdd lint apply --worktree <wt> --base <task-base-sha>
   --path <each-task-owned-python-path> (repeat --path per literal file).
4. Read skipped/errors/residual and tool_error on every exit; failure-class
   skips are not a performed lint pass. Do not repair unrelated old debt.
5. Validate the final source and finalize against the final implementation HEAD.
Engine-backed sequence: consume engine lint reports; no independent direct fixer.
FILL IN: integrate into the host's existing steps without duplicating commits
or moving finalization before post-lint validation (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.claude/agents/sdd-coder.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.claude/agents/sdd-coder.md:178`.

```text
- Do NOT run `ruff`/`black` or spend turns on style: the engine runs `ruff check --fix` plus the
```

```text
- The engine owns lint writes through the shared diff-scoped pass.
- Consume skipped, errors, residual and tool_error. Fix correctness regressions
  only inside task scope; unrelated original code is not an implicit cleanup target.
- Do not rerun direct Ruff/Black mutation commands.
FILL IN: replace the old engine-fixer explanation and adjacent contradictory
style instructions while retaining all existing gates and host permissions.
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.claude/commands/sdd-done.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.claude/commands/sdd-done.md:172`.

```text
### 4.5. Full Lint Pass (once per feature)
```

```text
Normal: parrot sdd lint apply --worktree <wt> --base origin/<base_branch>
Dry-run: parrot sdd lint check --worktree <wt> --base origin/<base_branch>
Use the feature index's base_branch. The shared pass resolves files/config and
owns every write/commit; remove the direct formatter, staging and commit block.
Read skipped/tool_error even on exit 1. Exit 2, or a failure-class reason with
exit 1, must not be reported as a performed pass. Preserve existing tool-failure
handling, correctness-error issue/blocker path and validation/checkpoint refresh.
Unrelated pre-existing findings are residual debt, never deliberate cleanup.
FILL IN: replace the complete Step 4.5 mutation instructions, retaining adjacent
unrelated closeout steps and issue workflow (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.agent/workflows/sdd-done.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.agent/workflows/sdd-done.md:171`.

```text
### 4.5. Full Lint Pass (once per feature)
```

```text
Normal: parrot sdd lint apply --worktree <wt> --base origin/<base_branch>
Dry-run: parrot sdd lint check --worktree <wt> --base origin/<base_branch>
Use the feature index's base_branch. The shared pass resolves files/config and
owns every write/commit; remove the direct formatter, staging and commit block.
Read skipped/tool_error even on exit 1. Exit 2, or a failure-class reason with
exit 1, must not be reported as a performed pass. Preserve existing tool-failure
handling, correctness-error issue/blocker path and validation/checkpoint refresh.
Unrelated pre-existing findings are residual debt, never deliberate cleanup.
FILL IN: replace the complete Step 4.5 mutation instructions, retaining adjacent
unrelated closeout steps and issue workflow (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.agents/skills/sdd-done/SKILL.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.agents/skills/sdd-done/SKILL.md:91`.

```text
4.5. Full lint pass, once per feature, only when the repository configures ruff (`ruff.toml`,
```

```text
Normal: parrot sdd lint apply --worktree <wt> --base origin/<base_branch>
Dry-run: parrot sdd lint check --worktree <wt> --base origin/<base_branch>
Use the feature index's base_branch. The shared pass resolves files/config and
owns every write/commit; remove the direct formatter, staging and commit block.
Read skipped/tool_error even on exit 1. Exit 2, or a failure-class reason with
exit 1, must not be reported as a performed pass. Preserve existing tool-failure
handling, correctness-error issue/blocker path and validation/checkpoint refresh.
Unrelated pre-existing findings are residual debt, never deliberate cleanup.
FILL IN: replace the complete Step 4.5 mutation instructions, retaining adjacent
unrelated closeout steps and issue workflow (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:599`.

```text
### e) Validate (in worktree)
```

```text
# Regenerate this declared twin from .claude/agents/sdd-worker.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:601`.

```text
### e) Validate (in worktree)
```

```text
# Regenerate this declared twin from .agents/agents/sdd-worker/agent.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:92`.

```text
Per-task execution:
```

```text
# Regenerate this declared twin from .codex/agents/sdd-worker.toml using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md:178`.

```text
- Do NOT run `ruff`/`black` or spend turns on style: the engine runs `ruff check --fix` plus the
```

```text
# Regenerate this declared twin from .claude/agents/sdd-coder.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:172`.

```text
### 4.5. Full Lint Pass (once per feature)
```

```text
# Regenerate this declared twin from .claude/commands/sdd-done.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:171`.

```text
### 4.5. Full Lint Pass (once per feature)
```

```text
# Regenerate this declared twin from .agent/workflows/sdd-done.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:91`.

```text
4.5. Full lint pass, once per feature, only when the repository configures ruff (`ruff.toml`,
```

```text
# Regenerate this declared twin from .agents/skills/sdd-done/SKILL.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `docs/sdd/WORKFLOW.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `docs/sdd/WORKFLOW.md:78`.

```text
7. **Validate**: `ruff check --fix <files>`; run the task's
```

```text
7. **Validate**: parrot sdd lint check --worktree <wt> --base origin/<base_branch>
   --path <files> (repeat --path for each literal owned file); run task tests.
8. Commit task code, then parrot sdd lint apply with the same worktree/base/paths;
   rerun validation for any applied changes and use the final HEAD for evidence.
FILL IN: integrate into existing numbered hand-implementation steps, retaining
the workflow's other actions and scoped commit discipline (AC10).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.claude/commands/sdd-fix.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.claude/commands/sdd-fix.md:99`.

```text
     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,
```

```text
Fast lane inline build: implement and commit the scoped fix, then run
parrot sdd lint apply --worktree <wt> --base origin/<base_branch>.
Read the report and validate the final post-lint HEAD; keep existing issue
resolution/evidence requirements and tool-failure handling.
FILL IN: replace only the direct-fixer sentence and necessary ordering; no
permission, model, push or unrelated workflow changes (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.agent/workflows/sdd-fix.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.agent/workflows/sdd-fix.md:103`.

```text
     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,
```

```text
Fast lane inline build: implement and commit the scoped fix, then run
parrot sdd lint apply --worktree <wt> --base origin/<base_branch>.
Read the report and validate the final post-lint HEAD; keep existing issue
resolution/evidence requirements and tool-failure handling.
FILL IN: replace only the direct-fixer sentence and necessary ordering; no
permission, model, push or unrelated workflow changes (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `.agents/skills/sdd-fix/SKILL.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `.agents/skills/sdd-fix/SKILL.md:110`.

```text
     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,
```

```text
Fast lane inline build: implement and commit the scoped fix, then run
parrot sdd lint apply --worktree <wt> --base origin/<base_branch>.
Read the report and validate the final post-lint HEAD; keep existing issue
resolution/evidence requirements and tool-failure handling.
FILL IN: replace only the direct-fixer sentence and necessary ordering; no
permission, model, push or unrelated workflow changes (AC10, AC12).
```

**Why**: Shared lint protocol and scoped cleanup instructions implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md:99`.

```text
     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,
```

```text
# Regenerate this declared twin from .claude/commands/sdd-fix.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md:103`.

```text
     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,
```

```text
# Regenerate this declared twin from .agent/workflows/sdd-fix.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md:110`.

```text
     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,
```

```text
# Regenerate this declared twin from .agents/skills/sdd-fix/SKILL.md using
# python scripts/sdd/check_asset_sync.py --write.
# Retain packaged_bytes normalization and existing mappings.
# FILL IN: verify only declared mirrors changed; no manifest mapping edits (AC12).
```

**Why**: Regenerated declared host mirror implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` (MODIFY)

Dependency-created file: the exact opening docstring below is declared in TASK-6414. Verify its single occurrence after that task lands; no current line/count is claimed.

```python
# Dependency-created file: TASK-6414 creates this module docstring exactly:
# """Contract tests for the shared diff-scoped SDD lint CLI."""
# Planned occurrence: 1. It is absent at planning time; verify after TASK-6414.
# Append tests without replacing its CLI behavior cases.
def test_host_lint_instructions_share_the_cli() -> None:
    """Every declared instruction source uses the shared executable policy."""
    # FILL IN: explicit source list from this task's file table, read source text.
    # Assert check/apply/base/owned-path contracts where relevant, and reject
    # direct Ruff fix/Black mutation and blanket old-debt cleanup instructions.
    # Hook runtime behavior is owned/tested separately in TASK-6415; do not make
    # these instruction tests depend on it landing first.

def test_host_lint_instruction_mirrors_match() -> None:
    """Each declared source/twin pair obeys existing packaging normalization."""
    # FILL IN: explicit pairs and packaged_bytes rules; AC12.
    # No broad grep across unrelated historical tasks or external projects.
```

**Why**: Cross-host instruction and parity contract tests implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Integrate task-base capture and pre-apply commit into each worker's ordering.
- [ ] Replace all three closeout and Fast lane host protocols plus manual steps.
- [ ] Regenerate only declared mirrors and complete explicit source/twin contract tests.

## Acceptance Criteria

- [ ] All declared host source instructions use the shared executable lint policy, correct task/feature bases and final-HEAD evidence (AC10).
- [ ] No declared instruction authorizes direct whole-file fixer fallback or incidental old-debt cleanup; correctness/tool-failure handling remains (AC8/AC10/AC12).
- [ ] Every declared shipped twin matches source under packaging normalization; existing asset checks and installed command scenario pass (AC12).
- [ ] No unrelated workflow, model, permission, push or manifest mapping change is made (AC13).

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_lint_scope_contract.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -q`

## Test Specification

1. All declared host source instructions use the shared executable lint policy, correct task/feature bases and final-HEAD evidence (AC10).
2. No declared instruction authorizes direct whole-file fixer fallback or incidental old-debt cleanup; correctness/tool-failure handling remains (AC8/AC10/AC12).
3. Every declared shipped twin matches source under packaging normalization; existing asset checks and installed command scenario pass (AC12).
4. No unrelated workflow, model, permission, push or manifest mapping change is made (AC13).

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


- Task: TASK-6416
- Feature: sdd-lint-diff-scope
- Implementation SHA: e8166c9ef2f4bc0fea9ec75261cb973c4be2b982
- Closed at (UTC): 2026-12-14T22:21:55+00:00
- Fix commits: b0372b0c71520c76cbb326dea023894e23def08f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: nova · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: n/a · Tokens: n/a. Host-only files applied from host (56864e2619, 01c2935aa5). |
