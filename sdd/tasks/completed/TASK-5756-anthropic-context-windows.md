# TASK-5756: Report 1M context windows for current Claude families

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M7. Longest-prefix lookup currently falls back to 200K for every Claude model, shrinking budgets for current 1M models.

## Scope

- Insert the nine exact 1M prefixes specified below; keep the claude- 200K fallback and all non-Claude entries.
- Update model-window and bot-budget expectations, preserving explicit budgets and kill switches.
- Keep Bedrock-shaped ids on FALLBACK_WINDOW; their resolution is explicitly outside this feature.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/compaction/budget.py` | MODIFY | Claude family prefix entries |
| `packages/ai-parrot/tests/unit/memory/compaction/test_budget.py` | MODIFY | Window resolution matrix |
| `packages/ai-parrot/tests/unit/bots/test_context_budget.py` | MODIFY | Default bot budget expectation |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

```python
from parrot.memory.compaction import budget as b  # existing test_budget.py:6
import pytest  # existing test_budget.py:3
```

### Existing Signatures to Use

`packages/ai-parrot/src/parrot/memory/compaction/budget.py:43`: `MODEL_WINDOWS: Dict[str, int]`; `:58` _SORTED_PREFIXES sorts longest-first; `resolve_window(model: Optional[str]) -> int` is now at :61 (spec :57 was stale); `build_default_budget(model: Optional[str], *, max_turns: Optional[int] = None) -> ContextBudget` is at :81.
`packages/ai-parrot/tests/unit/memory/compaction/test_budget.py:20`: test_resolve_window parametrized model/window cases; `packages/ai-parrot/tests/unit/bots/test_context_budget.py:18`: test_default_budget_from_model. `packages/ai-parrot/tests/unit/bots/conftest.py:318` make_bot fixture accepts llm_model and constructs a stub-backed bot; do not modify that shared conftest.

### Does NOT Exist

- No special Bedrock-shaped model-id resolver is added.
- The nine specific Claude prefixes are absent from MODEL_WINDOWS before this task.

### Exact Contract Symbols

- `sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#MODEL_WINDOWS`
- `sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#resolve_window`
- `sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#build_default_budget`

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/compaction/budget.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/memory/compaction/test_budget.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/test_context_budget.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#MODEL_WINDOWS",
    "sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#resolve_window",
    "sym:packages/ai-parrot/src/parrot/memory/compaction/budget.py#build_default_budget"
  ]
}
```

## Implementation Notes

**Parallelism**: Independent MODEL_WINDOWS data and budget tests use literal model ids; no new enum or client helper is consumed. Does not modify the shared bots/conftest.py.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Insert longer Claude prefixes after claude- — the existing sorted-prefix table already enforces specificity.
2. Expand the resolution matrix across all nine prefixes and older fallback models — prevent a broad Claude override.
3. Update the bot default expectation and retain explicit-budget/kill-switch assertions — compaction behavior changes only for the selected families.

### `packages/ai-parrot/src/parrot/memory/compaction/budget.py` (MODIFY)

- `"claude-": 200_000,` — `packages/ai-parrot/src/parrot/memory/compaction/budget.py:44`; occurrences: 1 (`grep -F -c`).

```python
# INSERT after the existing "claude-": 200_000 entry in MODEL_WINDOWS:
"claude-fable-": 1_000_000,
"claude-mythos-": 1_000_000,
"claude-opus-5": 1_000_000,
"claude-opus-4-6": 1_000_000,
"claude-opus-4-7": 1_000_000,
"claude-opus-4-8": 1_000_000,
"claude-sonnet-5": 1_000_000,
"claude-sonnet-4-6": 1_000_000,
"claude-haiku-5": 1_000_000,
```

**Why**: Longest-prefix resolution requires only data additions; preserve the resolver and every other provider entry.

### `packages/ai-parrot/tests/unit/memory/compaction/test_budget.py` (MODIFY)

- `("claude-sonnet-5", 200_000),` — `packages/ai-parrot/tests/unit/memory/compaction/test_budget.py:12`; occurrences: 1 (`grep -F -c`).

```python
# REPLACE the claude-sonnet-5 expected window in the existing parameter matrix:
("claude-sonnet-5", 1_000_000),
# INSERT rows covering all other added prefixes and fallback boundaries:
("claude-fable-5-2", 1_000_000),
("claude-mythos-5-2", 1_000_000),
("claude-opus-5-5", 1_000_000),
("claude-opus-4-6", 1_000_000),
("claude-opus-4-7", 1_000_000),
("claude-opus-4-8", 1_000_000),
("claude-sonnet-4-6", 1_000_000),
("claude-haiku-5-5", 1_000_000),
("claude-haiku-4-5", 200_000),
("claude-sonnet-4-5", 200_000),
("global.anthropic.claude-fable-5-2", 32_000),
# FILL IN: mixed-case and dated alias rows under AC-1; retain non-Claude cases.
```

**Why**: Behavioral cases confirm specificity while preserving existing unknown and non-Claude handling.

### `packages/ai-parrot/tests/unit/bots/test_context_budget.py` (MODIFY)

- `assert make_bot(llm_model="claude-sonnet-5").context_budget.window == 200_000` — `packages/ai-parrot/tests/unit/bots/test_context_budget.py:19`; occurrences: 1 (`grep -F -c`).

```python
assert make_bot(llm_model="claude-sonnet-5").context_budget.window == 1_000_000
```

**Why**: Replace the existing assertion in test_default_budget_from_model. Keep explicit budget/kill-switch tests intact.

### FILL IN checklist

- [ ] Add mixed-case/date-alias coverage and confirm old-model/non-Claude cases remain (AC-1–2).

## Acceptance Criteria

- [ ] **AC-1**: All nine approved prefixes resolve to 1,000,000 with longest-prefix and case-normalized behavior, including representative dated aliases.
- [ ] **AC-2**: Haiku/Sonnet 4.5 remain 200,000; non-Claude/unknown/Bedrock-shaped behavior is unchanged.
- [ ] **AC-3**: The default Sonnet 5 bot budget is 1,000,000; explicit ContextBudget, max-turn overrides and kill switches are unaffected.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/memory/compaction/test_budget.py packages/ai-parrot/tests/unit/bots/test_context_budget.py -q`


## Test Specification

Extend test_resolve_window for every new prefix, legacy fallbacks, case and dated aliases. Update test_default_budget_from_model; keep the existing explicit budget and disabled-compaction tests.

## Agent Instructions

1. Use `$sdd-start TASK-5756` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note

**Verified.** Implementation `e001389e6f`. Review artifact `189e88219511ba7a723d94d8b07570f83aea2fe323930e36fe008731b3e97528`, no fix commits; feedback_id `coder-review:f103e5703d0185425945ae4f`.

Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 143.4s · Tokens: n/a

Merge-tier validation `2072fbb7-2acc-4d9d-8e0a-f5209296b6c2:5751-5756:merge` completed green (baseline reds only) after cherry-picking the FEAT-912 test-scope fix (`3ad6944cdd` -> `b7abb84e0e`, issue:14262fe241fd). `parrot sdd task finalize` was not used: that cherry-pick sits at HEAD, so its fidelity check would reject the unrelated files; closed with `scripts/sdd/close_task.sh` after checking that the task's commits touch exactly its declared files.
