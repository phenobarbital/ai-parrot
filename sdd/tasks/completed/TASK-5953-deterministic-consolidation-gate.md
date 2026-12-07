# TASK-5953: Deterministic consolidation gate core

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Module 7 of the spec (§3 "Module 7: Gate core", Phase 2). This is a pure module with no I/O, no
clock and no randomness. It decides which groups of items may reach a consolidation LLM, and emits
one receipt per executed stage, holding only a reason code and integer counts. The user-plane adapter
(TASK-5959) and the dream-cycle adapter (TASK-5960) both import it. Configuration (TASK-5956) embeds
`GateConfig`.

The owner resolved §8 Q1 on 2026-12-03: the defaults are provisional v1 values, and `GateConfig`
gains a coherence validator (AC33).

---

## Scope

**Ladder**: R7 · reuses stdlib `hashlib`, `math`; the three cosine helpers in `memory/` are private to their owners, so the gate carries its own · est. ~170 LOC

- Create `memory/gate.py` with the models of spec §2 (`GateConfig` with its validator, `GateItem`,
  `GateAnchor`, `GateStage`, `GateReceipt`, `GateCluster`, `GateResult`) and the functions
  `connected_components` and `run_gate`.
- Write `tests/memory/test_gate.py`.

**NOT in scope**: loading user atoms, embeddings or persisting receipts (TASK-5959), the dream-cycle
flag (TASK-5960), and any LLM call (Phase 3).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/gate.py` | CREATE | Models, `connected_components`, `run_gate` |
| `packages/ai-parrot/tests/memory/test_gate.py` | CREATE | Determinism, stage reasons, partitions, attach, budget, config validation |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import BaseModel, ConfigDict, Field, model_validator   # pydantic v2, used across memory/ (e.g. memory/unified/models.py:17)
```
Standard library only besides pydantic: `math`, `collections.abc.Sequence`, `datetime`, `typing.Literal`.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/runner.py:64 — the private cosine helper this module must NOT import
def _cosine_similarity(a: list[float], b: list[float]) -> float: ...
```
The dream runner imports this module (TASK-5960), so importing anything from `memory/dream` here would
create an import cycle.

### Does NOT Exist
- ~~`parrot.memory.gate`~~, ~~`ConsolidationGate`~~, ~~`GateReceipt`~~: `grep -rn "ConsolidationGate\|GateReceipt" memory/` → 0.
- ~~`numpy`, `scikit-learn`, `hdbscan`, `datasketch`~~: not dependencies (spec §7 External Dependencies). Use pure Python.
- ~~a shared public cosine helper in `memory/`~~: the ones at `dream/runner.py:64`, `unified/routing.py:116` and `episodic/recall.py:411` are private.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/gate.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/memory/test_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Reason codes (closed set; decided at decomposition)
The spec fixes `insufficient_new_evidence`, `below_support`, `deferred`, the dream receipt `clustered`
and the `admitted` outcome the Phase 3 header waits for. The full set below completes them. A receipt
is emitted for every stage that runs; the run stops at the first stage that leaves nothing.

| Stage | Reason | Counts keys | Stops? |
|---|---|---|---|
| `triage` | `insufficient_new_evidence` | `items` | yes, when `len(items) < min_new_items` |
| `triage` | `triaged` | `items` | no |
| `dedup` | `deduplicated` | `items`, `duplicates` | no (at least one item survives) |
| `cluster` | `clustered` | `items`, `clusters` | no |
| `attach` | `attached` | `clusters`, `attached` | yes, when every cluster attached |
| `admission` | `admitted` | `clusters`, `admitted` | no |
| `admission` | `below_support` | `clusters`, `admitted` (=0) | yes |
| `budget` | `deferred` | `admitted`, `deferred` | no; overflow clusters are dropped |
| `budget` | `within_budget` | `admitted`, `deferred` (=0) | no |

### Determinism rules
- Sort `items` by `item_id` and `anchors` by `anchor_id` first. Every later step iterates in that order, so any input permutation gives the same `GateResult` (AC14).
- Dedup: equal `dedup_key` → keep the smallest `item_id`. Then, for items with vectors, drop an item whose cosine to an already-kept item is `>= dup_threshold`.
- Cluster only inside one `partition`. Items with vectors go through `connected_components(vectors, link_threshold)`; items without vectors group by equal `group_key`. Never mix the two paths in one cluster.
- Attach: a cluster goes to an anchor of the same partition when its centroid cosine is `>= attach_threshold` (vector path), or on an equal `group_key` (vector-less path). With several matches, pick the highest cosine, then the smallest `anchor_id`. `attached[anchor_id]` holds the sorted `item_ids`, merged when several clusters attach to one anchor.
- Admission: `len >= min_support`, distinct `session_key >= min_sessions`, `(max(observed_at) - min(observed_at)).days >= min_span_days`.
- Budget: order admitted clusters by `(-len(item_ids), item_ids[0])` and keep the first `max_clusters`.

### Key Constraints
- No I/O, no clock, no randomness, no logging of content. Receipts hold reason codes and integers only (spec decision `no-consolidation-llm-without-admitted-cluster`).
- Pydantic v2 models; `frozen=True` where spec §2 says frozen; `GateConfig` is `extra="forbid"`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the models exactly as spec §2, with `GateConfig._validate_coherence`. *Why*: TASK-5956 embeds `GateConfig` in two configs, and AC33 is enforced there.
2. Write `_cosine` and `_centroid` as private helpers. *Why*: the gate must not import the dream runner's private helper (import cycle).
3. Implement `connected_components` with union-find over `i < j` pairs. *Why*: it is transitive and order-independent (spec §3 M7).
4. Implement `run_gate` stage by stage in the order of the table above, appending one receipt per executed stage. *Why*: AC15–AC17.
5. Write the tests. *Why*: AC14–AC17 and AC33.

### `packages/ai-parrot/src/parrot/memory/gate.py` (CREATE)
```python
"""Deterministic consolidation gate (FEAT-942): decides what may reach a consolidation LLM.

Pure: no I/O, no clock, no randomness. Each executed stage emits a ``GateReceipt`` holding a reason
code and integer counts only — never content or record ids.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GateStage = Literal["triage", "dedup", "cluster", "attach", "admission", "budget", "filter", "induce"]
_INT_FIELDS = ("min_new_items", "min_support", "min_sessions", "min_span_days", "max_clusters")


class GateConfig(BaseModel):
    """Thresholds of the gate. Provisional v1 defaults (spec §8 Q1), tunable per agent."""

    model_config = ConfigDict(extra="forbid")

    min_new_items: int = 3
    min_support: int = 3
    min_sessions: int = 2
    min_span_days: int = 7
    dup_threshold: float = 0.92
    link_threshold: float = 0.75
    attach_threshold: float = 0.80
    max_clusters: int = 5

    @model_validator(mode="after")
    def _validate_coherence(self) -> GateConfig:
        """Reject ints below 1, thresholds outside (0, 1] and link > attach > dup orderings (AC33)."""
        for name in _INT_FIELDS:
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be >= 1")
        for name in ("dup_threshold", "link_threshold", "attach_threshold"):
            if not 0.0 < getattr(self, name) <= 1.0:
                raise ValueError(f"{name} must be in (0, 1]")
        if not self.link_threshold <= self.attach_threshold <= self.dup_threshold:
            raise ValueError("thresholds must satisfy link_threshold <= attach_threshold <= dup_threshold")
        return self


class GateItem(BaseModel):
    """One candidate item; ``vector`` is optional."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    dedup_key: str
    group_key: str
    partition: str
    session_key: str
    observed_at: datetime
    vector: tuple[float, ...] | None = None


class GateAnchor(BaseModel):
    """An existing consolidated unit a new cluster may attach to."""

    model_config = ConfigDict(frozen=True)

    anchor_id: str
    partition: str
    group_key: str
    vector: tuple[float, ...] | None = None


class GateReceipt(BaseModel):
    """Reason code and integer counts of one executed stage."""

    model_config = ConfigDict(frozen=True)

    stage: GateStage
    reason: str
    counts: dict[str, int]


class GateCluster(BaseModel):
    """An admitted cluster."""

    model_config = ConfigDict(frozen=True)

    item_ids: tuple[str, ...]
    partition: str
    sessions: int
    span_days: int


class GateResult(BaseModel):
    """Outcome of one gate run."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    admitted: tuple[GateCluster, ...] = ()
    attached: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    receipts: tuple[GateReceipt, ...] = ()


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; 0.0 for a zero vector or a length mismatch."""
    # FILL IN: dot / (norm_a * norm_b) with math.sqrt; 0.0 when lengths differ or a norm is 0


def _centroid(vectors: Sequence[Sequence[float]]) -> tuple[float, ...]:
    """Component-wise mean of equal-length vectors."""
    # FILL IN: mean per dimension; callers only pass non-empty, equal-length vectors


def connected_components(vectors: Sequence[Sequence[float]], threshold: float) -> list[list[int]]:
    """Group indices whose cosine similarity is >= threshold, transitively (union-find).

    Independent of input order: each component is sorted and components are ordered by their
    smallest index.
    """
    # FILL IN: union-find over every pair i < j with _cosine >= threshold; return sorted components
    #   ordered by their smallest index — bounded by AC14


def run_gate(
    items: Sequence[GateItem],
    config: GateConfig,
    *,
    anchors: Sequence[GateAnchor] = (),
    run_id: str,
) -> GateResult:
    """Run triage, dedup, cluster, attach, admission and budget; stop at the first stage that empties the input.

    No I/O, no clock, no randomness: the same items in any order give the same result.
    Reason codes and counts are listed in the task's Implementation Notes table.
    """
    ordered = sorted(items, key=lambda item: item.item_id)
    receipts: list[GateReceipt] = []
    # FILL IN: triage -> dedup -> cluster (per partition; vector path vs group_key path) -> attach ->
    #   admission -> budget, appending one GateReceipt per executed stage and returning early with
    #   GateResult(run_id=run_id, receipts=tuple(receipts)) when a stage leaves nothing — bounded by
    #   the determinism rules above, AC14-AC17
```
**Why this shape**: the models are fixed by spec §2 and are complete. The stage bodies are the
judgement part, bounded by the rule tables above. `GateStage` keeps `filter` and `induce` because
Phase 3 persists receipts for those stages through the same model; this task never emits them.

### `packages/ai-parrot/tests/memory/test_gate.py` (CREATE)
```python
"""Unit tests for the deterministic consolidation gate (FEAT-942 M7)."""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, timezone

import pytest

from parrot.memory.gate import GateAnchor, GateConfig, GateItem, connected_components, run_gate

_T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _item(item_id: str, *, group: str = "pref:units", partition: str = "ctx", session: str = "s1",
          day: int = 0, vector: tuple[float, ...] | None = None, dedup: str | None = None) -> GateItem:
    return GateItem(item_id=item_id, dedup_key=dedup or item_id, group_key=group, partition=partition,
                    session_key=session, observed_at=_T0 + timedelta(days=day), vector=vector)


def test_order_independence() -> None:
    """Shuffled input gives the same GateResult (AC14)."""
    # FILL IN: >= 5 items over 2 partitions, mixed vectors; compare run_gate over several
    #   itertools.permutations of the list


def test_stage_reasons() -> None:
    """Each stop reason and its counts, with and without vectors (AC15-AC17)."""
    # FILL IN: insufficient_new_evidence; below_support; admitted with sessions/span counts;
    #   repeat the admitted case once with vectors and once without


def test_partition_never_mixes() -> None:
    """Items of different partition never share a cluster."""
    # FILL IN


def test_attach_and_budget() -> None:
    """Anchored clusters are attached; overflow is deferred deterministically."""
    # FILL IN: GateAnchor on equal group_key and on centroid cosine; max_clusters=1 with 2 admissible
    #   clusters -> the larger one is kept, budget receipt reason "deferred"


@pytest.mark.parametrize(
    "overrides",
    [{"min_support": 0}, {"dup_threshold": 1.5}, {"link_threshold": 0.0},
     {"link_threshold": 0.9, "attach_threshold": 0.8}, {"attach_threshold": 0.95, "dup_threshold": 0.9}],
)
def test_config_rejects_incoherent_values(overrides: dict) -> None:
    """An int below 1, a threshold outside (0, 1], link > attach or attach > dup raises (AC33)."""
    with pytest.raises(ValueError):
        GateConfig(**overrides)


def test_connected_components_is_transitive() -> None:
    """a~b and b~c put a, b, c in one component even when a !~ c."""
    # FILL IN
```

### FILL IN checklist
- [ ] `gate.py::_cosine`, `_centroid`: pure math, zero-norm safe.
- [ ] `gate.py::connected_components`: union-find; sorted output (AC14).
- [ ] `gate.py::run_gate`: six stages, reasons and counts exactly as in the table; early return.
- [ ] `test_gate.py`: every `# FILL IN` test body.

---

## Acceptance Criteria

- [ ] AC14: `run_gate` returns the same result for any permutation of its input.
- [ ] AC15: fewer than `min_new_items` stops at triage with `insufficient_new_evidence`.
- [ ] AC16: a cluster is admitted only with `min_support` items, `min_sessions` sessions and `min_span_days` days.
- [ ] AC17: `run_gate` works without vectors (exact dedup, key grouping) and with them (cosine stages).
- [ ] AC33: `GateConfig` refuses an integer below 1, a threshold outside (0, 1] and any ordering other than `link_threshold <= attach_threshold <= dup_threshold`.
- [ ] `from parrot.memory.gate import GateConfig, GateReceipt, run_gate, connected_components` works and imports nothing from `parrot.memory.dream`.
- [ ] `ruff check` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/test_gate.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `test_gate.py::test_order_independence` | AC14 |
| `test_gate.py::test_stage_reasons` | AC15–AC17 |
| `test_gate.py::test_partition_never_mixes` | partitions isolated |
| `test_gate.py::test_attach_and_budget` | attach both paths; `deferred` budget |
| `test_gate.py::test_config_rejects_incoherent_values` | AC33 |
| `test_gate.py::test_connected_components_is_transitive` | union-find transitivity |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§2 Data Models, §3 Module 7, §8 Q1).
3. **Check dependencies**: none.
4. **Verify the Codebase Contract** before writing any code.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5953 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note


- Task: TASK-5953
- Feature: memory-overlay
- Implementation SHA: 00533b888e9e639baaa62c60bf57b509db35679c
- Closed at (UTC): 2026-12-03T18:18:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 349.8s · Tokens: n/a |
