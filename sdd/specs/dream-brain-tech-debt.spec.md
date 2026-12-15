---
type: feature
base_branch: dev
projects:
  - ai-parrot
tags:
  - memory
  - dream-cycle
  - brain
  - privacy
docs:
  policy: required
  pages:
    - wiki/memory/agent-brain.md
    - wiki/memory/dream-cycle.md
  api_modules:
    - parrot.memory.dream
---

# Feature Specification: the agent brain fails closed on privacy and erasure

**Feature ID**: FEAT-1024
**Date**: 2026-12-14
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.0
**Discovered-from**: `issue:6a55618dbac5`

---

## 1. Motivation & Business Requirements

### Problem Statement

The agent brain (FEAT-889) is shared by every user of a tenant. Two of its safeguards fail open:

1. **Privacy flag.** The distillation prompt asks the model for `personal_data`, and a group flagged
   `true` is not archived. `DistilledKnowledge.personal_data` defaults to `False` (`models.py:128`), so a
   reply that omits the field is published as if the model had cleared it. The field is a lax `bool`, so
   `"false"` and `0` also pass.
2. **Erasure.** `BrainService.forget_derived` calls `BrainStore.delete_pages` (`service.py:203`), which
   logs a storage error and returns only the pages it did delete (`brain.py:177`). A caller that does not
   compare the lists believes the page is gone.

The same model field set has a third, smaller gap: `category` is any string. The page id is a hash of
title and category, so `"Lesson"` and `"lesson"` create two pages for one piece of knowledge.

The background path is already correct: `BrainService.drain_forgotten` uses `BrainStore.remove_pages`,
which reports failures, and retries them (FEAT-889 TASK-5825). Only the direct call is affected.

### Goals

- G1. Nothing a model distilled is published without an explicit boolean `personal_data: false`.
- G2. A reply refused for that reason is retried later and its text never reaches the log.
- G3. `forget_derived` never returns normally while a page it was asked to delete may still exist.
- G4. A distilled category is always one of the four documented values.

### Non-Goals (explicitly out of scope)

- The client-less heuristic path: it still publishes lessons when `DreamConfig.heuristic_distill` is true.
  The agent mixin already turns it off when it has no independent client (`mixin.py:382`).
- Pages that stay readable until the next drain: tracked as `issue:a6897dea613c`.
- Verifying the model's `false`: detection stays self-reported, as the wiki says.
- Migrating pages already stored under another category.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4b3b970fd1938c6840d67f14770222b1288b145da2a1a12a6bba29ba0454985c evaluation_digest=sha256:ecc2f8d1ec9924565754b224cf90f8f86c9073cf3503359a52fb2778888c48b7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Privacy.** `DistilledKnowledge.personal_data` becomes a required `StrictBool`. The runner needs no new
branch: a reply that does not validate already raises in `_llm_distill`, and `run_cycle` already counts
the group in `groups_skipped`, keeps its episodes pending and gives its slot to other groups. A required
field changes what that error says, though: Pydantic quotes the input, which is the distilled text being
refused, and the runner logs the error. `hide_input_in_errors` removes it.

The heuristic path builds a `DistilledKnowledge` itself, so it states `personal_data=False` explicitly,
with a comment saying nothing checked it. Its behaviour does not change.

**Category.** `category` becomes a `Literal` of the four documented values, which also puts them in the
JSON schema sent to the model. A validator that runs first lower-cases and trims the value and turns an
unknown one into `note`. A bad category is not a reason to lose the knowledge, and `note` is already what
low-confidence output becomes.

**Erasure.** `forget_derived` uses `remove_pages`, attempts every page, and raises `RuntimeError` naming
the pages left. Calling it again is safe: a page already gone counts as removed. `delete_pages` has no
other caller and is deleted, so no swallowing variant is left to pick by mistake.

### Component Diagram
```
LLM reply ─→ DistilledKnowledge (required StrictBool, normalised category)
                ├─ valid ───→ run_cycle: personal_data? ─ true → rejected │ false → archived
                └─ invalid ─→ ValueError, input hidden ─→ groups_skipped, episodes stay pending

forget_derived ─→ BrainStore.remove_pages ─→ (removed, failed) ─→ failed? RuntimeError : removed
drain_forgotten ─→ BrainStore.remove_pages        (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DistilledKnowledge` | modified | constructing one without `personal_data` is now an error |
| `DreamCycleRunner._heuristic_distill` | modified | passes the flag explicitly |
| `DreamCycleRunner._llm_distill`, `run_cycle` | none | already treat an invalid reply as a retryable skip |
| `BrainStore.remove_pages` | uses | docstring only |
| `BrainStore.delete_pages` | removed | `forget_derived` was its only caller |
| `BrainService.forget_derived` | modified | raises on failure; an absent page counts as removed |

### Data Models
```python
DistilledCategory = Literal["lesson", "decision", "concept", "note"]

class DistilledKnowledge(BaseModel):
    category: DistilledCategory = "lesson"
    personal_data: StrictBool          # required
```

### New Public Interfaces

`DistilledCategory` in `parrot.memory.dream.models`. It is not re-exported.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Distillation contract | R5 | Pydantic `StrictBool`, `ConfigDict(hide_input_in_errors=True)`, `field_validator` (`packages/ai-parrot/pyproject.toml:54`); the skip-and-retry path — verified: `packages/ai-parrot/src/parrot/memory/dream/runner.py:195` | G1, G2, G4 | one alias, one validator, two field types | ~20 |
| M2: Erasure reporting | R2 | `BrainStore.remove_pages` — verified: `packages/ai-parrot/src/parrot/memory/dream/brain.py:197` | G3 | one raise; one method removed | ~4 |
| M3: Documentation | R6 | `wiki/memory/agent-brain.md:144`, `wiki/memory/dream-cycle.md:49` — existing sections | AC8 | a few sentences | ~12 |

Totals: 3 modules — reuse 1 · stdlib/platform 0 · dependency 1 · single change 1 · new 0 · deferred 0 · est. new LOC ~36

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Distillation contract | no | — | seven files with small edits; a packet saves nothing |
| M2: Erasure reporting | no | — | same |
| M3: Documentation | no | — | prose |

### Module 1: Distillation contract
- **Path**: `packages/ai-parrot/src/parrot/memory/dream/models.py`, `packages/ai-parrot/src/parrot/memory/dream/runner.py`
- **Responsibility**: refuse a reply without an explicit privacy decision, without logging its text.
- **Depends on**: existing code only
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/memory/dream/models.py  (modifies; class at line 113)
  DistilledCategory = Literal["lesson", "decision", "concept", "note"]

  class DistilledKnowledge(BaseModel):
      model_config = ConfigDict(hide_input_in_errors=True)
      category: DistilledCategory = "lesson"   # verified: models.py:126
      personal_data: StrictBool                # verified: models.py:128
      @field_validator("category", mode="before")
      @classmethod
      def _known_category(cls, value: Any) -> Any:
          """Normalise the model's category; an unknown one becomes ``note``, the weakest."""
  ```

### Module 2: Erasure reporting
- **Path**: `packages/ai-parrot/src/parrot/memory/dream/brain.py`, `packages/ai-parrot/src/parrot/memory/dream/service.py`
- **Responsibility**: make a failed deletion impossible to miss.
- **Depends on**: Module 1 for `test_service.py` only (both edit it); no code dependency
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/dream/service.py  (modifies; line 189)
  async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]:
      """Return the page ids that no longer exist; raise RuntimeError naming any that could not be deleted."""
  ```

### Module 3: Documentation
- **Path**: `wiki/memory/agent-brain.md`, `wiki/memory/dream-cycle.md`
- **Responsibility**: state the refusal rule and the `forget_derived` contract.
- **Depends on**: Modules 1 and 2

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_unusable_privacy_flag_never_publishes` | M1 | flag missing, `null`, `"false"` and `0`: no page, group skipped, episode still collectable, reply text not logged |
| `test_distilled_category_is_normalised` | M1 | known value kept; `" Lesson "` → `lesson`; `"rule"` and `""` → `note` |
| `test_brain_remove_pages` | M2 | replaces `test_brain_delete_pages`: duplicates handled once, an unknown id counts as gone |

### Integration Tests
| Test | Description |
|---|---|
| `test_forget_derived_reports_undeleted_pages` | one of two deletions fails: the error names it, the other page is gone, a second call finishes |
| existing dream suites | every mock that builds a reply states `personal_data`; nothing else changes |

### Validation Contract

tests:
- tests/memory/dream/test_models.py
- tests/memory/dream/test_runner.py
- tests/memory/dream/test_brain.py
- tests/memory/dream/test_integration.py
- packages/ai-parrot/tests/memory/dream/test_runner_privacy.py
- packages/ai-parrot/tests/memory/dream/test_runner_fairness.py
- packages/ai-parrot/tests/memory/dream/test_runner_recovery.py
- packages/ai-parrot/tests/memory/dream/test_service.py
- packages/ai-parrot/tests/memory/agent_memory/test_brain_contract.py
markers: none

### Test Data / Fixtures
```python
# Reuse StubLLMClient and _episode (test_runner_privacy.py), and the `service` and
# `fake_episodic_store` fixtures with _episode/_store_episode (test_service.py).
```

---

## 5. Acceptance Criteria

- [ ] AC1. With a client whose reply omits `personal_data`, or gives `null`, `"false"` or `0`, a cycle
      writes no page, counts the group in `groups_skipped`, does not abort, and leaves the episode
      collectable on the next cycle.
- [ ] AC2. No log record of that cycle contains the title or body of the reply.
- [ ] AC3. `personal_data: true` is still counted in `groups_rejected_privacy`; `false` still publishes.
- [ ] AC4. `category` is always one of `lesson`, `decision`, `concept`, `note`, whatever the model sends.
- [ ] AC5. When a deletion fails, `forget_derived` raises `RuntimeError` naming that page id after
      attempting every page; a second call that succeeds returns every page id.
- [ ] AC6. `BrainStore.delete_pages` no longer exists and nothing refers to it.
- [ ] AC7. The client-less heuristic path behaves as before.
- [ ] AC8. Both wiki pages state the new rules (`parrot sdd techwiki check`).
- [ ] Every pre-existing test of the Validation Contract passes; apart from `test_brain_delete_pages`,
      the only change to them is adding `personal_data` to the values they build.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] `ruff check` reports nothing new on the changed files.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.

### Verified Imports
```python
from typing import Any, Literal, get_args                                            # stdlib; new in models.py
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator       # models.py:26 has BaseModel, Field
from parrot.memory.dream import BrainService, BrainStore, DistilledKnowledge, DreamConfig, DreamCycleRunner, DreamState
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/memory/dream/models.py
class DistilledKnowledge(BaseModel):                                                  # line 113
    title: str; body: str; category: str = "lesson"; confidence: float = 0.5; personal_data: bool = False

# packages/ai-parrot/src/parrot/memory/dream/runner.py
async def _llm_distill(self, group: list[EpisodicMemory]) -> DistilledKnowledge: ...  # line 449; raises ValueError
def _heuristic_distill(group: list[EpisodicMemory]) -> DistilledKnowledge | None: ... # line 541; builds one at 569

# packages/ai-parrot/src/parrot/memory/dream/brain.py
async def delete_pages(self, page_ids: Sequence[str]) -> list[str]: ...               # line 177 (removed here)
async def remove_pages(self, page_ids: Sequence[str]) -> tuple[list[str], list[str]]: ...  # line 197 -> (handled, failed)

# packages/ai-parrot/src/parrot/memory/dream/service.py
async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]: ...  # line 189
async def drain_forgotten(self, limit: int = 500) -> list[str]: ...                   # line 207 (unchanged)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| required `personal_data` | `run_cycle` skip branch | `ValueError` from `_llm_distill` | `runner.py:193` |
| `forget_derived` | `BrainStore.remove_pages` | call | `service.py:203` |

### Does NOT Exist (Anti-Hallucination)
- ~~`DistilledCategory`~~, ~~`DistilledKnowledge._known_category`~~ — this spec creates them
- ~~`BrainErasureError`~~ / ~~any brain-specific exception~~ — `RuntimeError` is enough; do not add one
- ~~a production caller of `forget_derived`~~ — only tests call it; the agent mixin checks that it exists
- ~~`DreamCycleReport.groups_invalid`~~ — an invalid reply is counted in `groups_skipped`

### Edit Sites (Blueprint Anchors)

Verified against: `5207d6a2dd`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/models.py` | MODIFY | `from pydantic import BaseModel, Field` | `models.py:26` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/models.py` | MODIFY | `class DistilledKnowledge(BaseModel):` | `models.py:113` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | `            confidence=0.5,` | `runner.py:573` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `    async def delete_pages(self, page_ids: Sequence[str]) -> list[str]:` | `brain.py:177` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `        deleted = await store.delete_pages(page_ids)` | `service.py:203` | 1 |
| `tests/memory/dream/test_models.py` | MODIFY | `DistilledKnowledge(title="t", body="b")` | `test_models.py:58`, `:89` | 2 |
| `tests/memory/dream/test_runner.py` | MODIFY | `"category": "lesson", "confidence": 0.` | `test_runner.py:78`, `:192`, `:219` | 3 |
| `tests/memory/dream/test_brain.py` | MODIFY | `    async def test_brain_delete_pages(self, brain):` | `test_brain.py:76` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_runner_fairness.py` | MODIFY | `category="lesson", confidence=0.9)` | `test_runner_fairness.py:148`, `:183` | 2 |
| `packages/ai-parrot/tests/memory/dream/test_runner_recovery.py` | MODIFY | `category="lesson", confidence=0.` | `test_runner_recovery.py:154`, `:253` | 2 |
| `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` | MODIFY | `"category": "lesson", "confidence": 0.9}` | `test_runner_privacy.py:301` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | `confidence=0.9)` | `test_service.py:423` | 1 |
| `wiki/memory/agent-brain.md` | MODIFY | `deleted_page_ids = await brain_service.forget_derived(tenant_id, episodes)` | `agent-brain.md:151` | 1 |
| `wiki/memory/dream-cycle.md` | MODIFY | `model flags` | `dream-cycle.md:52` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep the runner free of a special case for the missing flag: the generic skip branch is the behaviour.

### Known Risks / Gotchas
- **Do not drop `hide_input_in_errors`.** Without it the required field makes the runner log the reply,
  personal data included. `test_unusable_privacy_flag_never_publishes` pins it.
- **Do not replace `StrictBool` with `bool`.** `"false"` would become a privacy decision again.
- **A model that never sends the flag archives nothing.** That is intended. It shows as one
  `Distill failed` warning per group and a rising `groups_skipped`; episodes are kept.
- **`forget_derived` now raises** where it used to return a shorter list, and it returns pages that were
  already absent. Nothing in the repository calls it outside tests.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:4b3b970fd1938c6840d67f14770222b1288b145da2a1a12a6bba29ba0454985c evaluation_digest=sha256:ecc2f8d1ec9924565754b224cf90f8f86c9073cf3503359a52fb2778888c48b7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/577895274886/scratchpad/dev-clone/sdd/specs/dream-brain-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: brain, dream-cycle, privacy
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "brain",
      "dream-cycle",
      "privacy"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/577895274886/scratchpad/dev-clone/sdd/specs/dream-brain-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:ecc2f8d1ec9924565754b224cf90f8f86c9073cf3503359a52fb2778888c48b7",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:4b3b970fd1938c6840d67f14770222b1288b145da2a1a12a6bba29ba0454985c",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Does an unknown category reject the reply? — *Resolved here*: no. It becomes `note`; only the
      privacy decision is worth losing a distillation for.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `—` · Status: skipped (ledger-sourced fix, no exploration doc)
> · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/agent-brain.md` — update: the privacy rule of "What is consolidated", "Forget Derived
    Pages", and the "Personal data is self-reported" gotcha.
  - `wiki/memory/dream-cycle.md` — update: the distillation step (missing flag, category).
- **API modules** (informational — docstring completeness expectation):
  - `parrot.memory.dream`

---

## Worktree Strategy

- **Isolation**: one feature worktree (`feat-FEAT-1024-dream-brain-tech-debt`).
- **Module graph**: M2 after M1 because both edit `packages/ai-parrot/tests/memory/dream/test_service.py`.
  M3 after M1 and M2 because it documents their behaviour.
- **Shared files**: `packages/ai-parrot/tests/memory/dream/test_service.py` (M1, M2).
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | Jesus Lara | Initial spec from `issue:6a55618dbac5`; design prototyped against `5207d6a2dd` |
