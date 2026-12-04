# TASK-5961: Documentation for confirmation, intentions, the gate and the dream clustering flag

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5958, TASK-5959, TASK-5960
**Assigned-to**: unassigned

---

## Context

The spec's §10 sets the documentation policy to `required`. This task creates and updates the five
declared `wiki/` pages for what Phases 1 and 2 ship: confirm/reject, schema version 4, prospective
intentions, the agent tools, configuration, the deterministic gate with its receipts and opt-in
embeddings, and the dream `deterministic_clustering` flag. It runs last because the pages link to
the public symbols the earlier tasks create.

**Phase boundary (decomposition):** Phase 3 (M10–M13) is not decomposed, because its gate (§8 Q3)
waits for real receipts. The Schema Ledger, the forget-to-schema cascade, the special-category filter
and the profiling items of the deployer privacy checklist (§8 Q2) are documented by Phase 3's own
documentation task. This task writes their pages' Phase 1–2 content and a short "Phase 3 (not shipped)"
note where the spec's §10 mentions them.

---

## Scope

- `wiki/memory/user-memory.md`: update with confirm/reject (`resolve_pending`), schema version 4, and the `UserMemoryToolkit` tools.
- `wiki/memory/prospective-intentions.md`: create with the lifecycle, tool contract, boundary with `ReminderToolkit`, expiry and demotion, and the lazy-sweep limit.
- `wiki/memory/consolidation-gate.md`: create with the stages, the reason-code table (TASK-5953), receipts, embeddings opt-in, the provisional threshold defaults (§8 Q1), and the Phase 1–2 part of the deployer privacy checklist (§8 Q2).
- `wiki/memory/dream-cycle.md`: update with the `deterministic_clustering` flag and the amendment over FEAT-889.
- `wiki/memory/agent-memory.md`: update with the new configuration keys and their dependencies.

**NOT in scope**: Phase 3 symbols (`SchemaStore`, `special_category`, `UserConsolidator.induce`). They
do not exist yet and must not be linked as `ref:`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/memory/user-memory.md` | MODIFY | Confirm/reject, schema 4, agent tools |
| `wiki/memory/prospective-intentions.md` | CREATE | Intention lifecycle and tool contract |
| `wiki/memory/consolidation-gate.md` | CREATE | Gate, receipts, embeddings, thresholds, deployer checklist |
| `wiki/memory/dream-cycle.md` | MODIFY | `deterministic_clustering` flag |
| `wiki/memory/agent-memory.md` | MODIFY | New configuration keys |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
Public symbols the pages may link with `ref:` (each created by an earlier task of this feature):
```python
from parrot.memory.gate import GateConfig, GateReceipt, GateResult, run_gate, connected_components   # TASK-5953
from parrot.memory.user.intentions import IntentionStore, ProspectiveIntention, IntentionReceipt     # TASK-5955
from parrot.memory.user.tools import UserMemoryToolkit                                               # TASK-5958
from parrot.memory.user.consolidation import UserConsolidator                                        # TASK-5959
from parrot.memory.user.store import UserMemoryStore            # memory/user/store.py:118 — resolve_pending (TASK-5954), transaction (TASK-5952)
from parrot.memory.agent_memory.models import AgentMemoryConfig # memory/agent_memory/models.py:34
from parrot.memory.dream.models import DreamConfig              # memory/dream/models.py:64
```

### Existing Signatures to Use
```
sdd/templates/techwiki-page.md   — frontmatter (title, summary) + sections Purpose / Public API /
                                   Configuration & Parameters / Usage Examples / Gotchas / Related
packages/ai-parrot/tests/memory/agent_memory/test_documentation.py
  REQUIRED_PAGES (line 20-24): agent-memory.md, user-memory.md, memory-dynamics.md
  test_required_pages_follow_the_techwiki_template (line 55)
  test_reference_links_point_at_real_public_symbols (line 66) — every ref: link must import
  test_relative_links_resolve_to_existing_files (line 74)
```

### Does NOT Exist
- ~~`parrot.memory.user.schemas`, `parrot.memory.user.special_categories`~~: Phase 3. No `ref:` link to them.
- ~~hyphens in page titles~~: wiki titles carry no hyphens, and feature ids are written `(FEAT 942)` (spec §7 Patterns; a hyphenated title hides dangling refs).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/memory/user-memory.md", "action": "MODIFY"},
    {"path": "wiki/memory/prospective-intentions.md", "action": "CREATE"},
    {"path": "wiki/memory/consolidation-gate.md", "action": "CREATE"},
    {"path": "wiki/memory/dream-cycle.md", "action": "MODIFY"},
    {"path": "wiki/memory/agent-memory.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- New pages follow `sdd/templates/techwiki-page.md` exactly (frontmatter `title`/`summary`; the six sections).
- Every `ref:` link must resolve to a real public symbol. `test_documentation.py` enforces this for `user-memory.md` and `agent-memory.md`; apply the same rule to the new pages.
- State the confirmation rule in `user-memory.md` Gotchas: code cannot verify that the user agreed before `confirm_memory`, and rejection is always available (spec §7 Known Risks).
- `consolidation-gate.md` deployer checklist, Phase 1–2 items: the legal basis for storing inferred facts and intentions; the transparency text shown before confirmation; erasure (forget deletes rows, vectors and, from Phase 3, schemas); embeddings are opt-in and used only by the gate; receipts hold no content. Add "Phase 3 adds: profiling assumption, art. 9(1) lexicon limits" as a note.
- Write in English; titles without hyphens.

---

## Implementation Blueprint

### Steps (in order)
1. Create the two new pages from the template. *Why*: `parrot sdd techwiki check` requires every declared page to exist with a title.
2. Update the three existing pages in their existing sections. Do not restructure them. *Why*: the existing doc tests check the template sections of two of them.
3. Run the doc tests and the techwiki check. *Why*: dangling `ref:` links fail `test_documentation.py`.

### `wiki/memory/prospective-intentions.md` (CREATE)
```markdown
---
title: Prospective Intentions
summary: Time triggered user intentions kept in code, injected when due, demoted to facts on expiry (FEAT 942)
---

# Prospective Intentions

## Purpose
<!-- FILL IN: what an intention is; due is derived; boundary with ReminderToolkit (no push) -->

## Public API
- [`IntentionStore`](ref:parrot.memory.user.intentions.IntentionStore) — open intentions of one user
- [`ProspectiveIntention`](ref:parrot.memory.user.intentions.ProspectiveIntention) — one open intention
- [`UserMemoryToolkit`](ref:parrot.memory.user.tools.UserMemoryToolkit) — agent tools that create and manage them

## Configuration & Parameters
<!-- FILL IN: enable_intentions, intention_context_tokens, intention_horizon_hours, intention_grace_hours -->

## Usage Examples
<!-- FILL IN: AgentMemoryConfig snippet; the create_intention ISO-with-offset contract -->

## Gotchas
<!-- FILL IN: lazy sweep (a user who never returns keeps rows); terminal states deleted; two reminder-like tools -->

## Related
- [User Memory](./user-memory.md) — where demoted intentions land as facts
- [Consolidation Gate](./consolidation-gate.md) — the other FEAT 942 capability
```

### `wiki/memory/consolidation-gate.md` (CREATE)
```markdown
---
title: Consolidation Gate
summary: Pure deterministic gate deciding what may reach a consolidation LLM, with content free receipts (FEAT 942)
---

# Consolidation Gate

## Purpose
<!-- FILL IN: no admitted cluster, no LLM call; user plane adapter; dream flag -->

## Public API
- [`run_gate`](ref:parrot.memory.gate.run_gate) — the six stages
- [`GateConfig`](ref:parrot.memory.gate.GateConfig) — thresholds and their validator
- [`GateReceipt`](ref:parrot.memory.gate.GateReceipt) — reason code and integer counts
- [`UserConsolidator`](ref:parrot.memory.user.consolidation.UserConsolidator) — user plane adapter

## Configuration & Parameters
<!-- FILL IN: enable_user_consolidation, user_consolidation (provisional v1 defaults table), user_embedding -->

## Usage Examples
<!-- FILL IN: reading memory_gate_receipts to calibrate thresholds -->

## Gotchas
<!-- FILL IN: reason-code table; thresholds uncalibrated; session_key fallback; deployer privacy checklist (Phase 1-2 items + Phase 3 note) -->

## Related
- [Dream Cycle](./dream-cycle.md) — deterministic_clustering flag
- [Agent Memory](./agent-memory.md) — configuration keys
```

### Existing pages (MODIFY)
```markdown
<!-- wiki/memory/user-memory.md: Public API — add resolve_pending/transaction and UserMemoryToolkit;
     Configuration & Parameters — enable_user_memory_tools; Gotchas — confirmation rule, schema version 4 -->
<!-- wiki/memory/dream-cycle.md: add a "Deterministic clustering (FEAT 942)" subsection: the flag, default
     False, connected components at similarity_threshold, one GateReceipt in the report, category fallback untouched -->
<!-- wiki/memory/agent-memory.md: Configuration & Parameters — the eleven new keys with defaults and the
     dependency rules (each needs enable_user_memory; schemas and user_embedding need enable_user_consolidation) -->
```

### FILL IN checklist
- [ ] `prospective-intentions.md`: five FILL IN sections.
- [ ] `consolidation-gate.md`: five FILL IN sections, including the reason-code table and the deployer checklist.
- [ ] The three page updates.

---

## Acceptance Criteria

- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] Every `ref:` link resolves; `test_documentation.py` passes.
- [ ] No page links a Phase 3 symbol.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/agent_memory/test_documentation.py -q`

The techwiki check runs too: `parrot sdd techwiki check --spec sdd/specs/memory-overlay.spec.md --root .`.
It is not a registered test runner, so run it by hand.

---

## Test Specification

| Test | Asserts |
|---|---|
| `agent_memory/test_documentation.py` (existing) | template sections, resolvable `ref:` links, relative links |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§10, §8 Q1/Q2, §7).
3. **Check dependencies**: TASK-5958, TASK-5959 and TASK-5960 must be `done`. They cover every symbol-creating task transitively.
4. **Verify** each `ref:` target imports before linking it.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Write** the pages from the blueprint, completing every `FILL IN`.
7. **Verify**: run the Validation Commands and the techwiki check.
8. **Commit**: stage only the five pages.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5961 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (attempt 3, implemented in the feature worktree)
**Date**: 2026-12-03
**Notes**: Commit ce4a201b85. Seat minimax (nova, minimax.minimax-m2.5, attempt 8ce76cc7af2f4e768cafff906b25711f, 637.5s,
tokens 2785378 in / 16527 out) was rejected with `fidelity_violation`: it left the undeclared file `test_refs.py`.
Its branch was not merged. `test_documentation.py` 11 passed; `parrot sdd techwiki check` reported ok; every `ref:`
link in the five pages resolves. Closed with `scripts/sdd/close_task.sh`.

**Deviations from spec**: none
