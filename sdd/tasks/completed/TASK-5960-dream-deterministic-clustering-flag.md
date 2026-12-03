# TASK-5960: Deterministic clustering in the dream cycle behind a flag

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5953
**Assigned-to**: unassigned

---

## Context

Module 9 of the spec (§3 "Module 9: Brain adapter", Phase 2). The dream cycle clusters episodes with a
greedy single pass whose result depends on input order (F005). Behind
`DreamConfig.deterministic_clustering` (default `False`), this task routes `_cluster_by_embedding`
through the gate's `connected_components`. With the flag on, the cycle report carries one
`GateReceipt`. Governing decision `dream-clustering-change-is-flagged`: no other dream behaviour changes.

Cross-feature: FEAT-944 (`dream-runner-fixes`) is merged into `dev` (verified at decomposition:
TASK-5938/TASK-5939 done, branch an ancestor of `origin/dev`). Its edits moved the spec's §6 anchors
in `runner.py`. The lines below are the current ones. FEAT-889 Phase 2, not yet decomposed, edits the
same file and rebases over this change.

---

## Scope

**Ladder**: R6 · reuses `DreamConfig` `dream/models.py:64`, `_cluster_by_embedding` `dream/runner.py:366`, `DreamCycleReport` `dream/models.py:123` · est. ~30 LOC

- `DreamConfig.deterministic_clustering: bool = False`.
- `DreamCycleReport.gate_receipts: list[GateReceipt]`.
- `_cluster_by_embedding`: when the flag is on, group by `connected_components(vectors, similarity_threshold)` mapped back to episodes. Otherwise keep the existing loop byte-for-byte.
- `run_cycle`: when the flag is on, append one `GateReceipt(stage="cluster", reason="clustered", counts={"items": ..., "clusters": ...})` right after clustering.
- Write `tests/memory/dream/test_runner_gate.py`.

**NOT in scope**: minimum-support admission in the dream cycle (spec Non-Goals), persisted brain
receipts (deferred), the category fallback (untouched), and any user-memory access from `memory/dream`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/models.py` | MODIFY | Flag and report field |
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | Flagged branch and receipt |
| `packages/ai-parrot/tests/memory/dream/test_runner_gate.py` | CREATE | AC21 and the import guard |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.gate import GateReceipt, connected_components   # created by TASK-5953
from .models import DistilledKnowledge, DreamConfig, DreamCycleReport, DreamState   # memory/dream/runner.py:22
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/models.py
class DreamConfig(BaseModel):                 # line 64
    similarity_threshold: float = 0.75        # line 93
    heuristic_distill: bool = True            # line 102 (anchor, last field)
class DreamCycleReport(BaseModel):            # line 123
    groups_rejected_privacy: int = 0          # line 154 (anchor, last field)

# packages/ai-parrot/src/parrot/memory/dream/runner.py
def _cosine_similarity(a: list[float], b: list[float]) -> float          # line 64 (private; unchanged)
class DreamCycleRunner:                                                  # line 82
    # run_cycle body:
            groups = await self._cluster(episodes)                       # line 143 (anchor)
            report.groups_formed = len(groups)                           # line 144
    async def _cluster(self, episodes) -> list[list[EpisodicMemory]]     # line 342
    def _cluster_by_embedding(self, episodes, vectors) -> list[list[EpisodicMemory]]   # line 366
        centroids: list[list[float]] = []                                # line 383 (anchor)
```
FEAT-944 moved these lines. The spec's §6 table has `:353` (centroids) and `:142` (the `_cluster` call);
re-verified at decomposition, each anchor still has one occurrence.

### Does NOT Exist
- ~~`DreamConfig.deterministic_clustering`~~, ~~`DreamCycleReport.gate_receipts`~~: created here.
- ~~a gate admission step in the dream cycle~~: deferred. Single-episode groups are still distilled (F019).
- ~~any import of `memory.user.intentions` / `memory.user.schemas` under `memory/dream`~~: forbidden (AC32 guard).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/dream/runner.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_runner_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DreamConfig",
    "sym:packages/ai-parrot/src/parrot/memory/dream/models.py#DreamCycleReport",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner._cluster_by_embedding",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner._cluster"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Flag off: `_cluster_by_embedding` and the report are identical to today. Do not touch the greedy loop. Do not append a receipt (AC21; decision `dream-clustering-change-is-flagged`).
- Flag on: `groups = [[episodes[i] for i in component] for component in connected_components(vectors, self._config.similarity_threshold)]`. The components are ordered by smallest index, so the episodes' collection order still breaks ties.
- The receipt is appended whenever the flag is on, including when `_cluster` fell back to category grouping, because the receipt counts groups, not the path. Counts: `{"items": len(episodes), "clusters": len(groups)}`.
- `parrot.memory.gate` imports nothing from `memory/dream`, so there is no cycle.

---

## Implementation Blueprint

### Steps (in order)
1. Add the flag and the report field. *Why*: G5 opt-in; the report is the only place a brain receipt lives (§7 Known Shortcuts).
2. Add the flagged branch at the top of `_cluster_by_embedding`. *Why*: order independence with the flag on, identical behaviour off.
3. Append the receipt after clustering in `run_cycle`. *Why*: spec §3 M9.
4. Write the tests. *Why*: AC21 and AC32.

### `packages/ai-parrot/src/parrot/memory/dream/models.py` (MODIFY)
```python
# FILL IN (imports at the top of models.py): add `from parrot.memory.gate import GateReceipt`

# occurrences: 1 (verified: grep -c '    heuristic_distill: bool = True' memory/dream/models.py)
# AFTER — insert below `    heuristic_distill: bool = True` (verified: memory/dream/models.py:102)
    deterministic_clustering: bool = False
    """When True, cluster by connected components at ``similarity_threshold`` instead of the greedy single pass."""

# occurrences: 1 (verified: grep -c '    groups_rejected_privacy: int = 0' memory/dream/models.py)
# AFTER — insert below `    groups_rejected_privacy: int = 0` (verified: memory/dream/models.py:154)
    gate_receipts: list[GateReceipt] = Field(default_factory=list)
```
Also document both fields in the class docstrings' `Attributes:` lists.

### `packages/ai-parrot/src/parrot/memory/dream/runner.py` (MODIFY)
```python
# AFTER — insert below `from .models import DistilledKnowledge, DreamConfig, DreamCycleReport, DreamState` (verified: memory/dream/runner.py:22)
from ..gate import GateReceipt, connected_components

# occurrences: 1 (verified: grep -c '            groups = await self._cluster(episodes)' memory/dream/runner.py)
# AFTER — insert below that line (verified: memory/dream/runner.py:143)
            if self._config.deterministic_clustering:
                report.gate_receipts.append(
                    GateReceipt(stage="cluster", reason="clustered", counts={"items": len(episodes), "clusters": len(groups)})
                )

# occurrences: 1 (verified: grep -c '        centroids: list\[list\[float\]\] = \[\]' memory/dream/runner.py)
# BEFORE — insert above `        groups: list[list[EpisodicMemory]] = []` (line 382), which precedes
#          `        centroids: list[list[float]] = []` (verified: memory/dream/runner.py:383)
        if self._config.deterministic_clustering:
            components = connected_components(vectors, self._config.similarity_threshold)
            return [[episodes[index] for index in component] for component in components]
```
**Why**: two flag-guarded insertions, with no edit to existing lines, keep the default path identical
and make the FEAT-889 Phase 2 rebase trivial. Use the relative import style of `runner.py`'s other
local imports.

### `packages/ai-parrot/tests/memory/dream/test_runner_gate.py` (CREATE)
```python
"""Deterministic clustering flag of the dream cycle (FEAT-942 M9)."""

from __future__ import annotations

import ast
from pathlib import Path

import parrot.memory.dream as dream_package
from parrot.memory.dream.models import DreamConfig


def test_flag_off_keeps_greedy_grouping() -> None:
    """Default output identical to the current algorithm on an order-sensitive fixture (AC21)."""
    # FILL IN: build a DreamCycleRunner as tests/memory/dream/test_runner_fairness.py does; call
    #   _cluster_by_embedding on vectors where greedy order matters; assert the greedy grouping


def test_flag_on_is_order_independent() -> None:
    """Same groups for permuted episodes; the report carries one receipt (AC21)."""
    # FILL IN: compare grouping as sets of episode ids across permutations; run one cycle (or the
    #   minimal run_cycle path used by existing runner tests) and assert len(report.gate_receipts) == 1


def test_dream_package_never_imports_user_derived() -> None:
    """Guard: no module under memory/dream imports memory.user.schemas or memory.user.intentions (AC32)."""
    root = Path(dream_package.__file__).parent
    # FILL IN: ast-parse every *.py under root; collect Import/ImportFrom module names; assert none
    #   ends with "user.schemas" or "user.intentions"
```

### FILL IN checklist
- [ ] `models.py`: the `GateReceipt` import and docstring attributes.
- [ ] `test_runner_gate.py`: the three test bodies; reuse the runner construction of the existing dream tests.

---

## Acceptance Criteria

- [ ] AC21: with `deterministic_clustering=False` the dream cycle groups exactly as before; with `True` grouping is order-independent.
- [ ] AC32 (second half): no module under `memory/dream` imports the intention or schema modules.
- [ ] Existing dream tests still pass.
- [ ] `ruff check` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_runner_gate.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_privacy.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_eligibility.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_runner_fairness.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `dream/test_runner_gate.py::test_flag_off_keeps_greedy_grouping` | AC21 (off) |
| `dream/test_runner_gate.py::test_flag_on_is_order_independent` | AC21 (on), one receipt |
| `dream/test_runner_gate.py::test_dream_package_never_imports_user_derived` | AC32 guard |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§3 Module 9, §7 Known Risks, Worktree Strategy).
3. **Check dependencies**: TASK-5953 must be `done`.
4. **Verify the Codebase Contract**: re-run each `grep -c` in `runner.py`. If FEAT-889 Phase 2 merged meanwhile, re-locate the anchors.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5960 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note


- Task: TASK-5960
- Feature: memory-overlay
- Implementation SHA: bdc096f79182c0597853951a80979440bd3e9df8
- Closed at (UTC): 2026-12-03T18:32:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 193.0s · Tokens: 128553 total |
