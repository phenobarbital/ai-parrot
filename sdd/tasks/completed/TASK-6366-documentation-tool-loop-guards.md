# TASK-6366: Documentation — wiki/clients/tool-loop-guards.md, wiki/clients/abstract-client.md

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6364, TASK-6365
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`) and acceptance criterion 10. Document the core guard, its per-request binding,
the `_execute_tool` gate, what each provider gets, and the benchmark evidence behind the default threshold; and
record the new constructor keyword and second entry adapter on the `AbstractClient` page. Runs last: it documents
symbols created by TASK-6360 … TASK-6364 and the switch from TASK-6365.

---

## Scope

**Ladder**: R6 · reuses `sdd/templates/techwiki-page.md` and the existing page `wiki/clients/abstract-client.md` · est. 1 new page + 1 page update

- Create `wiki/clients/tool-loop-guards.md` from `sdd/templates/techwiki-page.md` (frontmatter `title` / `summary`;
  sections Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas, Related). Cover:
  - architecture: `ToolLoopGuard` in `parrot.clients.tool_loop_guard`; one guard per `ask()` / `ask_stream()` call,
    bound by `tool_loop_guard_entry` in a client-owned ContextVar (per step for streams, reused by nested calls,
    never stored on `self`); the `AbstractClient._execute_tool` gate (refusal without dispatch, outcome recording,
    interrupts not counted);
  - `ToolLoopGuardConfig` fields, defaults and bounds; the kill switch `ToolLoopGuardConfig(enabled=False)`;
  - duplicate-failure blocking vs. polling preservation (successful calls are never cached or refused); what counts
    as empty (the fixed envelope keys) and the "empty is not always failure" gotcha;
  - what each provider gets: blocking and in-band refusals everywhere; spiral halt, in-band `loop_note`,
    `ANY → AUTO` and the streamed forced synthesis on `GoogleGenAIClient` only; computer-use bypass; `resume()` /
    `invoke()` not guarded; non-Google halting deferred to an extension of this spec;
  - the evidence behind the default `5` (spec §1 tables: recoveries cut at thresholds 3 / 4 / 5, ~45% fewer wasted
    searches in `hard_trap`), and how to reproduce it with `--client-guard {on,off}`.
- Update `wiki/clients/abstract-client.md`: the `tool_loop_guard` constructor keyword (Configuration & Parameters)
  and the second entry adapter (Gotchas bullet on wrapped public text methods), with a link to the new page.

**NOT in scope**: any code or test change; `wiki/_index.yaml` (it lists sections only, `clients` already exists).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/clients/tool-loop-guards.md` | CREATE | New techwiki page for the guard |
| `wiki/clients/abstract-client.md` | MODIFY | Constructor keyword + second entry adapter |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# Documented API (created by TASK-6360 / TASK-6361 / TASK-6362) — verify each in the worktree before citing it
from parrot.clients import ToolLoopGuard, ToolLoopGuardConfig
from parrot.clients.tool_loop_guard import ToolGuardDecision, tool_loop_guard_entry
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md        — frontmatter title/summary; Purpose, Public API (links as `ref:<module>`),
                                          Configuration & Parameters, Usage Examples, ...
wiki/clients/abstract-client.md       — 317 lines; headings: "## Configuration & Parameters" (line 158),
                                          "## Gotchas" (line 285), "## Related" (line 311)
  line 160: Constructor: `AbstractClient.__init__(preset=None, tools=None, use_tools=False, debug=True, tool_manager=None, **kwargs)`.
  line 294: - **Public text methods are wrapped for budgets.** `__init_subclass__` wraps each subclass's own `ask`, `ask_stream`,   (count 1)
wiki/_index.yaml                      — sections only (`- id: clients`, line 5); no per-page entries
spec §10 api_modules: parrot.clients.tool_loop_guard, parrot.clients.base, parrot.clients.google.client
```

### Does NOT Exist
- ~~`parrot.clients.google.tool_loop_guard`~~ — never cite it; the guard is core.
- ~~`max_iterations` on the OpenAI / Anthropic / Bedrock `ask()`~~ — do not document a round limit for them.
- ~~A per-page entry list in `wiki/_index.yaml`~~ — nothing to register.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/clients/tool-loop-guards.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/clients/abstract-client.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Read the merged code in the worktree before writing: the page must describe what TASK-6360 … TASK-6365 actually
  shipped (including any deviation recorded in their Completion Notes, e.g. TASK-6364's synthesis message), not the
  spec's intent.
- Public API links use `ref:<defining_module>` targets: `ref:parrot.clients.tool_loop_guard`, `ref:parrot.clients.base`,
  `ref:parrot.clients.google.client`.
- **The frontmatter `title` must contain no literal hyphen** (the H1 may keep one): `page_name()` rejects it and
  `assemble()` then drops EVERY authored page from the bundle (`"authored": 0`), which also hides dangling-link
  errors. Write FEAT ids with a space (`FEAT 1013`). Confirm with
  `parrot sdd techwiki bundle --root . --out <tmp> --release test --json --strict --dry-run` and check `authored > 0`.

---

## Implementation Blueprint

### Steps (in order)
1. Copy `sdd/templates/techwiki-page.md` to `wiki/clients/tool-loop-guards.md` and fill every section — *why*: spec §10 page 1.
2. Edit `wiki/clients/abstract-client.md` at the two anchors below — *why*: spec §10 page 2.
3. Run `parrot sdd techwiki check --spec sdd/specs/google-tool-loop-guards.spec.md --root .` and the Validation Command.

### `wiki/clients/tool-loop-guards.md` (CREATE)
```markdown
---
title: "Tool Loop Guards: Duplicate Failure Blocking and Spiral Halts"
summary: "Per-request ToolLoopGuard bound by AbstractClient: refuses repeats of failed tool calls, exhausts tools after consecutive failures, and lets GoogleGenAIClient stop a tool spiral."
---

# Tool-Loop Guards: Duplicate-Failure Blocking and Spiral Halts

## Purpose

<!-- FILL IN: the problem (spirals after failing/empty tool results, spec §1) and what the guard does -->

## Public API

- [`ToolLoopGuardConfig`](ref:parrot.clients.tool_loop_guard) — validated settings
- [`ToolLoopGuard`](ref:parrot.clients.tool_loop_guard) — per-request state machine
- [`tool_loop_guard_entry`](ref:parrot.clients.tool_loop_guard) — per-call binding adapter
- [`AbstractClient`](ref:parrot.clients.base) — `tool_loop_guard=` keyword and the `_execute_tool` gate
- [`GoogleGenAIClient`](ref:parrot.clients.google.client) — spiral halt and `ask_stream()` parity

## Configuration & Parameters

<!-- FILL IN: field table (name, default, bounds, meaning) and the kill switch -->

## Usage Examples

<!-- FILL IN: LLMFactory.create("google:...", tool_loop_guard=ToolLoopGuardConfig(max_consecutive_tool_failures=3));
     disabling it; the benchmark --client-guard commands -->

## What each provider gets

<!-- FILL IN: blocking everywhere; Google-only halt / loop_note / ANY->AUTO / streamed synthesis; computer use;
     resume()/invoke() unguarded; non-Google halting is a planned extension -->

## Gotchas

<!-- FILL IN: threshold vs recoveries (evidence), empty is not always failure, polling tools, batched parallel
     calls in one round, refusals on providers that cannot halt -->

## Related

- [AbstractClient](abstract-client.md)
- [Token budgets](token-budgets.md)
```

### `wiki/clients/abstract-client.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'Constructor: `AbstractClient.__init__(preset=None, tools=None, use_tools=False, debug=True, tool_manager=None, \*\*kwargs)`.' abstract-client.md) — line 160 -->
<!-- REPLACE `tool_manager=None, **kwargs` in that line with `tool_manager=None, tool_loop_guard=None, **kwargs`, and
     AFTER the bullet list of that section add: -->
- **`tool_loop_guard`** takes a `ToolLoopGuardConfig` (default: enabled, threshold 5); a fresh `ToolLoopGuard` is
  bound per `ask()` / `ask_stream()` call. `ToolLoopGuardConfig(enabled=False)` restores the unguarded behaviour.
  See [Tool-loop guards](tool-loop-guards.md).

<!-- occurrences: 1 (verified: grep -c 'Public text methods are wrapped for budgets.' abstract-client.md) — line 294 -->
<!-- FILL IN: extend that bullet — `ask` / `ask_stream` are also wrapped with tool_loop_guard_entry, inside budget_entry
     (budget outermost), and each wrapper is applied once -->
```

### FILL IN checklist
- [ ] `tool-loop-guards.md` — Purpose, Configuration, Usage Examples, providers, Gotchas sections
- [ ] `abstract-client.md` — the Gotchas bullet extension

---

## Acceptance Criteria

- [ ] Both pages of spec §10 exist and describe the shipped behaviour (spec AC 10).
- [ ] `parrot sdd techwiki check --spec sdd/specs/google-tool-loop-guards.spec.md --root .` passes.
- [ ] Every Python name the pages cite exists in the merged code.
- [ ] Regression (outside the spec's Validation Contract): `pytest packages/ai-parrot/tests/clients/test_tool_loop_docs.py -q`
      still passes — it parses `wiki/clients/abstract-client.md` (FEAT-848 AC-6), the page this task edits.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_capability.py -q`  (docs task: the real gate is `parrot sdd techwiki check --spec sdd/specs/google-tool-loop-guards.spec.md --root .` — see Acceptance Criteria)

---

## Test Specification

No tests: documentation only. The pytest command above is the contract's existing tool-loop test; the techwiki
check and `test_tool_loop_docs.py` are the real gates for the two pages.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-tool-loop-guards --feature-id FEAT-1013`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/google-tool-loop-guards.json`
4. **Verify the Codebase Contract** — before writing ANY text that names code:
   - Confirm every documented import and symbol exists in the worktree
   - **NEVER** document an attribute or method you have not verified
5. **Update status** in `sdd/tasks/index/google-tool-loop-guards.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `FILL IN` marker
7. **Verify** all acceptance criteria are met — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6366 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6366
- Feature: google-tool-loop-guards
- Implementation SHA: e763f9885be52625c23550e74be84d6a07cafcd6
- Closed at (UTC): 2026-12-11T20:23:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 242.1s · Tokens: 2163274/22937 |
