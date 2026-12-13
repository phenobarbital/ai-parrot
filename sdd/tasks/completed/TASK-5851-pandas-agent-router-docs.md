# TASK-5851: Documentation — wiki/bots/pandas-agent-capabilities.md

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5844, TASK-5845, TASK-5849, TASK-5850
**Assigned-to**: unassigned

---

## Context

Spec Module 4 and §10 (`docs.policy: required`). The existing page `wiki/bots/pandas-agent-capabilities.md`
must describe what this feature shipped, using the names that actually landed in the code.

---

## Scope

Update `wiki/bots/pandas-agent-capabilities.md` (follow `sdd/templates/techwiki-page.md` conventions) with:

- Router configuration: `dataset_router`, `dataset_router_model`, `dataset_router_timeout` (kwargs and class
  attributes), the three routes and the Tier 0 / Tier 1 pipeline, fail-open behaviour.
- Google-only initial support (`supports_enforced_request_tools`) and the `ValueError` for other providers.
- Streaming parity (`ask_stream()` routes like `ask()`), and that caller `use_tools=False` always wins.
- Enforcement guarantee: request-only tools run through `ToolManager` (`request_tools=`), never registered.
- Trimmed `DatasetManager` default tool list and the `expose_admin_tools=True` migration opt-in (list the 13 names).
- Gemini 3.7/3.8 Flash: removed from combined mode, prompt-schema JSON mode, `prompt_schema_prefixes` /
  `combined_call_prefixes` overrides, reformat model `gemini-3.6-flash`, split `invoke()` executes tools first.
- AgentTalk session REPL scoping for router-enabled agents.

**NOT in scope**: any source or test file; other wiki pages; committing `agents/pokemon_finance.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/pandas-agent-capabilities.md` | MODIFY | Document router, enforcement, tool hygiene, Gemini schema strategy |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Names to document — verify each in the merged feature branch before writing it:
from parrot.bots.data import PandasAgent, DataToolRoute, DataRouteDecision      # TASK-5847
from parrot.bots.base import RequestToolPreparation                             # TASK-5846
from parrot.clients.google.client import GoogleGenAIClient                      # TASK-5842..5844
from parrot.tools.dataset_manager.tool import DatasetManager                    # TASK-5845
from parrot.tools.manager import ToolManager                                    # TASK-5840
from parrot.clients.base import AbstractClient                                  # TASK-5841
```

### Existing Signatures to Use
```text
wiki/bots/pandas-agent-capabilities.md — exists (664 lines at task-authoring time). Read it fully first and
extend its existing structure; do not rewrite unrelated sections.
Spec frontmatter `docs.api_modules`: parrot.bots.data, parrot.clients.google.client,
parrot.tools.dataset_manager.tool, parrot.tools.manager, parrot.clients.base, parrot.bots.base
```

### Does NOT Exist
- ~~`dataset_router=True` on `PokemonFinance` in the repository~~ — `agents/` is gitignored; document the opt-in generically.
- ~~Router support for OpenAI / Anthropic~~ — explicitly unsupported in this feature.
- Do not document a symbol you have not found with `grep` in the feature branch.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/bots/pandas-agent-capabilities.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Measured numbers (27–40 s TTFT, ~3 s fast path, 34 → 21 tools) come from the spec §1; quote them as the
  spec states them, do not invent new measurements.
- The manual live check on `PokemonFinance` (spec §4 "Live Validation") is an operator step, not part of this task.

---

## Implementation Blueprint

### Steps (in order)
1. Read the page and `sdd/templates/techwiki-page.md` — *why*: extend the existing structure and front matter.
2. `grep` each symbol named in Scope in the feature branch — *why*: document what landed, not what the spec planned.
3. Add the sections below, then run the techwiki check.

### `wiki/bots/pandas-agent-capabilities.md` (MODIFY)
```markdown
<!-- AFTER — append these sections at the place the page's existing structure dictates (FILL IN: choose the
     insertion point after reading the page; keep its heading levels and front matter conventions). -->

## Dataset router (opt-in)

<!-- FILL IN: configuration table (dataset_router / dataset_router_model / dataset_router_timeout), the three
     routes with what each sends to the model, Tier 0 vs Tier 1, fail-open, precedence rules 1-4 of spec §2 -->

## Supported providers and enforcement

<!-- FILL IN: supports_enforced_request_tools, the ValueError on unsupported clients, request-only tools go
     through ToolManager.execute_tool(request_tools=...), nothing is registered persistently -->

## Streaming

<!-- FILL IN: ask_stream() parity via BaseBot._prepare_stream_request / RequestToolPreparation -->

## DatasetManager default tool surface

<!-- FILL IN: the 13 hidden tools, expose_admin_tools=True, Python API unchanged -->

## Gemini 3.7 / 3.8 Flash structured output

<!-- FILL IN: combined-mode removal, prompt_schema_prefixes, reformat model, split invoke(), how to revert via kwargs -->
```
**Why**: section list mirrors spec §10's page description, so `parrot sdd techwiki check` finds every
`api_modules` entry covered.

### FILL IN checklist
- [ ] Insertion point and heading levels consistent with the existing page
- [ ] Five sections written from verified symbols
- [ ] AgentTalk session-REPL note

---

## Acceptance Criteria

- [ ] `wiki/bots/pandas-agent-capabilities.md` documents every item listed in Scope
- [ ] `parrot sdd techwiki check --spec sdd/specs/pandas-agent-latency-and-dataset-router.spec.md --root .` passes
- [ ] No source or test file changed by this task
- [ ] The DatasetManager suite still passes (Validation Command)

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_dataset_manager.py -q`

---

## Test Specification

Documentation task: no new tests. The Validation Command is an existing related suite (the router suites run at the merge tier); the techwiki check
in the Acceptance Criteria is the documentation gate.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Confirm TASK-5844, TASK-5845, TASK-5849 and TASK-5850 are `done`.
2. Mark the task `in-progress`, commit only the index.
3. Write the page, run the techwiki check and the Validation Command
   (`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-client-google/src`).
4. Commit only the wiki page; close with `parrot sdd task close TASK-5851 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5851
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 28df2683857ab4903355a387e4ad10996d779cea
- Closed at (UTC): 2026-12-01T23:17:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: orchestrator-attempt3 · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
