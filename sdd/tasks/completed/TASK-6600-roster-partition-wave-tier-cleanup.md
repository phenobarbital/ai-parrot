# TASK-6600: ChunkAssigner uses partition_wave; remove eligible_seats_for_tier and expert_tier_seats

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6596
**Assigned-to**: unassigned
**Discovered-from**: `issue:b55431ca18d5`
**Discovered-from**: `issue:0af9c12f991c`
**Discovered-from**: `issue:262bbf38df9f`

---

## Context

Spec §1 F, §2 M7. `ChunkAssigner.assign` (roster.py:360) splits exclusive and parallel tasks itself (:388-395); that
rule belongs to `partition_wave` / `is_exclusive_batch` (FEAT-560 AC-3; merge `a157228617` lost the reuse).
`eligible_seats_for_tier` and `RosterConfig.expert_tier_seats` have no production caller; the owner chose removal.
`test_shipped_template_strong_plain_split` was red at the spec's research base and is already green on `origin/dev`
(see Implementation Notes); this task keeps it green.

---

## Scope

**Ladder**: R2 · reuses `partition_wave` (task_scheduler.py:113), `is_exclusive_batch` (task_scheduler.py:165) · est. 10 LOC new, ~100 LOC deleted

- `roster.py`: import `partition_wave` and `is_exclusive_batch` at module level; `assign` builds its batches from
  `partition_wave(wave)`: an exclusive batch stays alone, every other batch is re-chunked by seat count `n`.
  Output is identical for empty, all-exclusive, all-parallel and mixed waves. Update the first docstring line.
- `roster.py`: delete `eligible_seats_for_tier`.
- `models.py`: delete `RosterConfig.expert_tier_seats` and its docstring. `RosterConfig` has no `model_config`, so a
  roster that still carries the key validates (pydantic ignores extra keys by default).
- Wiki: delete the "Seat hints" bullet (83-84); docs test: delete the symbol entry (28); `git rm` `test_tier_seat_hint.py`.
- `test_roster.py`: drop the import and `test_eligible_seats_for_tier_plain_only`; add two tests.

**NOT in scope**: `default_smoke` (TASK-6601); the `eligible_seats` docstring (TASK-6602); wiring an expert tier into
planning; `engine.py` (no hit, no change); historical `sdd/` documents; `examples/sdd-coder-mcp.yaml` (no test reads it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | assign uses partition_wave; delete eligible_seats_for_tier |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | delete RosterConfig.expert_tier_seats + docstring |
| `wiki/experts/expert-stages-and-scope-grid.md` | MODIFY | delete the "Seat hints" bullet (lines 83-84) |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | drop the tier test and import; add two tests |
| `packages/ai-parrot/tests/experts/test_expert_stages_docs.py` | MODIFY | drop the eligible_seats_for_tier entry (line 28) |
| `packages/ai-parrot/tests/flows/dev_loop/test_tier_seat_hint.py` | DELETE | tests only the removed API |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (every file below is byte-identical there). Use these exact names.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.
> TASK-6595 and TASK-6596 add three lines to `ERROR_CODES` in models.py: `expert_tier_seats` then sits near :366, not :363.
> No earlier task of this feature edits roster.py, the wiki page or the three test files.

### Verified Imports
```python
from parrot.flows.dev_loop.task_scheduler import TaskRef  # roster.py:15 (this task extends the line)
from parrot.flows.dev_loop.task_scheduler import partition_wave, is_exclusive_batch  # task_scheduler.py:113, :165
from parrot.flows.dev_loop.sdd_coder import ChunkAssigner, RosterConfig, RosterProbe, RosterSeat, available_seats  # test_roster.py:8 (TaskRef: :7)
```

### Existing Signatures to Use
```python
# dev_loop/task_scheduler.py
class TaskRef(BaseModel):  # :80 ; parallel: bool = True  (False = exclusive)
def partition_wave(wave: Sequence[TaskRef]) -> List[List[TaskRef]]  # :113 — id order; exclusive alone first; ONE parallel batch
def is_exclusive_batch(batch: Sequence[TaskRef]) -> bool  # :165 — True only for a one-task batch with parallel=False
# sdd_coder/roster.py
def eligible_seats(assessment, seats, policy) -> List[RosterSeat]  # :276 (kept; still uses ComplexityAssessment)
def eligible_seats_for_tier(tier, seats, policy, config) -> List[RosterSeat]  # :318-338 (deleted here)
def available_seats(roster: RosterConfig, results: List[SeatProbeResult]) -> List[RosterSeat]  # :341 (kept)
class ChunkAssigner:
    def assign(self, wave: List[TaskRef], task_files: Dict[str, str], *,
               eligible_labels: Optional[Dict[str, Set[str]]] = None) -> List[PlanChunk]  # :360 ; split at :388-395
# sdd_coder/models.py
class RosterConfig(BaseModel):  # :351 — no model_config (extra keys ignored)
    expert_tier_seats: Dict[str, Literal["complex", "standard", "cheap"]] = Field(...)  # :363-366 (deleted here)
def _roster(n) ; def _wave(n)  # test_roster.py:20, :30 — seats q/g/c/h; ids TASK-0000.., all parallel
```

### Does NOT Exist
- ~~`roster.eligible_seats_for_tier`~~, ~~`RosterConfig.expert_tier_seats`~~ — removed by this task
- ~~`partition_wave` / `is_exclusive_batch` imports in roster.py~~ — added by this task
- ~~`test_assign_uses_partition_wave`, `test_roster_config_ignores_legacy_expert_tier_seats`~~ — added here
- `TaskScheduler.partition_wave` — no such method (module function); `parallel_width` only counts tasks, it does not split
- No `sdd_coder/__init__.py` export of `eligible_seats_for_tier` (nothing to remove there); no other "cheap" seat class
  in src (FEAT-1048/1049 plan one; do not add it)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "wiki/experts/expert-stages-and-scope-grid.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/experts/test_expert_stages_docs.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner.assign",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats_for_tier",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterConfig"
  ]
}
```

---

## Implementation Notes

- **Equivalence**: dev sorts by id, puts each `parallel=False` task alone first, then slices the parallel tasks by `n`.
  `partition_wave` does the same split (one parallel batch); re-chunking it by `n` gives the same batches, so seat
  rotation and the `eligible_labels` early close are unchanged (checked: old vs new batches equal on 5000 random waves).
- **Spy**: call the module global `partition_wave` inside `assign` (no alias, no `task_scheduler.` prefix).
- **FEAT-560 AC-3 grep** on dev hits roster.py:393, task_scheduler.py:138, :174 and parrot/sdd/scripts/check_task_graph.py:585.
  After this task roster.py has no hit. check_task_graph.py reads index entries (no dispatch split); leave it.
- **Complexity Contract omits the deleted file**: its parser accepts only CREATE/MODIFY and skips DELETE table rows, while
  the fidelity gate still declares `test_tier_seat_hint.py` from the Files table, so `git rm` passes.
- **Imports stay**: models.py still uses `Dict[` (9×) and `Literal[` (24×); roster.py still uses `ComplexityAssessment`
  (:277) and `RosterConfig` (:43, :341).
- **Shipped template**: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`, read through
  `importlib.resources.files("parrot.mcp")`. `examples/sdd-coder-mcp.yaml` is a separate example no test reads.
- **The filed red (issue:9d83f951bdc6, closed on `ae9a1240e1` during /sdd-task) is already fixed on dev.** At the research base `90141ca240` the test expected
  strong `{"gpt-5.6-sol", "opus", "kimi-k3", "agy"}` and plain with `"codex-spark"`; the template (after `e2aff985c2`)
  gave strong `{"gpt-5.6-sol", "opus", "kimi-k3"}`, so the first assert failed. `ae9a1240e1` (2026-12-19) dropped
  `codex-spark` and set strong `{"gpt-5.6-sol", "opus", "kimi-k3"}`, plain
  `{"qwen", "ergo", "minimax", "gemini", "gpt-5.6-terra", "haiku", "sonnet"}`. On `32640939fa` the test PASSES.
- A tree without `parrot/utils/types*.so` errors at conftest setup (`No module named 'parrot.utils.types'`): environment only.
- **Every hit** of the two names under packages/, wiki/, docs/, .claude/, .codex/: roster.py:318, :323, :334;
  models.py:363, :366; test_roster.py:9, :217, :233, :237, :241; test_tier_seat_hint.py:5, :23, :27, :33, :38, :44;
  test_expert_stages_docs.py:28; the wiki page :83, :84. None in docs/, .claude/, .codex/. Excluded (historical
  `sdd/` records): specs `strong-only-seats`, `expert-stages-and-delegation`, `sdd-coder-engine-tech-debt-2`;
  `sdd/proposals/sdd-coder-cheap-tier-utility-seat.brainstorm.md`; completed TASK-5626 and TASK-6211;
  `sdd/ledger/issues.jsonl`, `sdd/ledger/events.jsonl`; `sdd/experience/lessons/1090f5592f4af775.jsonl`, `83f266cbb7db705a.jsonl`.

---

## Implementation Blueprint

### Steps (in order)
1. roster.py: extend the import, replace the split in `assign`, update the docstring — *why*: one owner of the rule.
2. roster.py: delete `eligible_seats_for_tier`; models.py: delete the field — *why*: dead API.
3. Wiki bullet, docs-test entry, test_roster.py edits, `git rm` test_tier_seat_hint.py — *why*: docs/tests of removed API.
4. Run the AC-2 grep, the Validation Commands and `ruff check` on the changed files.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.flows.dev_loop.task_scheduler import TaskRef' roster.py) - :15 ; REPLACES the line:
from parrot.flows.dev_loop.task_scheduler import TaskRef, is_exclusive_batch, partition_wave  # verified: :80/:113/:165

# occurrences: 1 (verified: grep -cF 'def eligible_seats_for_tier(' roster.py) - :318 ; DELETE :318-:340 (function + two
# blank lines), up to 'def available_seats(' (1 occurrence, :341).

# occurrences: 1 (verified: grep -cF '"""Sort by id; each exclusive task alone first, then shared chunk k = shared[k*n:(k+1)*n];' roster.py) - :367
# REPLACES that one line with these two (:368-:381 stay):
        """Batches come from `partition_wave` (id order, each exclusive task alone first);
        the parallel batch is re-chunked as shared[k*n:(k+1)*n];

# occurrences: 1 (verified: grep -cF 'ordered = sorted(wave, key=lambda t: t.id)  # design research S3' roster.py) - :388
# occurrences: 1 (verified: grep -cF 'batches = [[t] for t in exclusive]' roster.py) - :395
# REPLACES :388-:395 ('ordered', the 4 comment lines, 'exclusive', 'shared', 'batches'). Keep :387 'n = len(self._seats)'
# (3 occurrences; the one inside assign) and :396 'chunks: List[PlanChunk] = []'.
        # Exclusive tasks (`parallel: false` under the index's exclusive semantics) get a
        # chunk of their own and come first: the orchestrator dispatches only chunks[0]
        # per round, so an exclusive task queued behind shared batches could starve while
        # new shared tasks keep unblocking. `partition_wave` owns that split (FEAT-560 AC-3);
        # only its parallel batch is re-chunked by seat count here.
        batches: List[List[TaskRef]] = []
        for group in partition_wave(wave):
            if is_exclusive_batch(group):
                batches.append(group)
            else:
                batches.extend(group[k : k + n] for k in range(0, len(group), n))
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'expert_tier_seats: Dict[str, Literal["complex", "standard", "cheap"]] = Field(' models.py) - :363
# occurrences: 1 (verified: grep -cF 'FEAT-890: expert tier name' models.py) - :366
# DELETE :363-:366 (field, default_factory line, ')', docstring); about +3 lines after TASK-6595/6596.
# Keep 'runners: RunnerConfig = ...' and its FEAT-559 docstring (:361-:362).
```

### `wiki/experts/expert-stages-and-scope-grid.md` (MODIFY)
```text
# occurrences: 1 (verified: grep -cF 'Seat hints' wiki/experts/expert-stages-and-scope-grid.md) - :83
# DELETE :83-:84 (the bullet ending "and `eligible_seats_for_tier` applies it."); :81-:82, :85 and '## Gotchas' (:86) stay.
```

### `packages/ai-parrot/tests/experts/test_expert_stages_docs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '"parrot.flows.dev_loop.sdd_coder.roster.eligible_seats_for_tier",' test_expert_stages_docs.py) - :28
# DELETE that line. The rest of PAGES stays.
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats, eligible_seats_for_tier, is_strong_seat' test_roster.py) - :9
# REPLACES it:
from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats, is_strong_seat

# occurrences: 1 (verified: grep -cF 'def test_eligible_seats_for_tier_plain_only():' test_roster.py) - :217
# DELETE :217-:246 (the test and the two blank lines after it), up to
# 'def test_eligible_seats_complex_restricts_to_strong_models():' (1 occurrence, :247).

# occurrences: 1 (verified: grep -cF 'def test_assign_exclusive_tasks_run_alone_and_first():' test_roster.py) - :124
# AFTER that test's body (:128), BEFORE 'def _assessment(classification: str)' (1 occurrence, :131):
def test_assign_uses_partition_wave(monkeypatch):
    """assign() takes its batches from task_scheduler.partition_wave (FEAT-560 AC-3); output is unchanged."""
    from parrot.flows.dev_loop.sdd_coder import roster as roster_mod

    calls, real = [], roster_mod.partition_wave

    def spy(wave):
        calls.append(sorted(t.id for t in wave))
        return real(wave)

    monkeypatch.setattr(roster_mod, "partition_wave", spy)
    wave = _wave(5)
    wave[1] = TaskRef(id="TASK-0001", status="pending", parallel=False)
    wave[3] = TaskRef(id="TASK-0003", status="pending", parallel=False)
    chunks = ChunkAssigner(_roster(2).seats).assign(list(reversed(wave)), {})
    assert calls == [[t.id for t in wave]]
    expected = [["TASK-0001"], ["TASK-0003"], ["TASK-0000", "TASK-0002"], ["TASK-0004"]]
    assert [[t.task_id for t in c.tasks] for c in chunks] == expected
    assert ChunkAssigner(_roster(2).seats).assign([], {}) == []
    only_exclusive = [TaskRef(id=f"TASK-000{i}", status="pending", parallel=False) for i in (2, 1)]
    chunks = ChunkAssigner(_roster(3).seats).assign(only_exclusive, {})
    assert [[t.task_id for t in c.tasks] for c in chunks] == [["TASK-0001"], ["TASK-0002"]]


def test_roster_config_ignores_legacy_expert_tier_seats():
    """A roster that still carries expert_tier_seats validates; the key is ignored (AC-3)."""
    cfg = RosterConfig.model_validate(
        {"seats": [{"label": "q", "backend": "nova"}], "expert_tier_seats": {"judgment": "complex"}}
    )
    assert [s.label for s in cfg.seats] == ["q"]
    assert "expert_tier_seats" not in cfg.model_dump()

# test_shipped_template_strong_plain_split (:565): no edit; it already matches the shipped template (AC-4 keeps it green).
```

### `packages/ai-parrot/tests/flows/dev_loop/test_tier_seat_hint.py` (DELETE)
`git rm packages/ai-parrot/tests/flows/dev_loop/test_tier_seat_hint.py` (5 tests, all of the removed API).

### FILL IN checklist
- [ ] none: every blueprint edit above is concrete

---

## Acceptance Criteria

- [ ] AC-1 `assign` builds its batches from the module-level `partition_wave` / `is_exclusive_batch`; chunks are
      unchanged for empty, all-exclusive, all-parallel and mixed waves; every existing `test_assign_*` passes unchanged;
      `grep -rnE "not [a-z_]+(\[0\])?\.parallel" packages/ai-parrot/src` finds nothing in roster.py.
- [ ] AC-2 `grep -rn 'eligible_seats_for_tier\|expert_tier_seats' packages/ wiki/ docs/ .claude/ .codex/` prints nothing;
      `test_tier_seat_hint.py` is deleted.
- [ ] AC-3 A roster dict that still carries `expert_tier_seats` validates as `RosterConfig`; the key is not in `model_dump()`.
- [ ] AC-4 `test_shipped_template_strong_plain_split` is green against the shipped template.
- [ ] AC-5 Validation Commands pass; `ruff check` is clean on the changed files; no file outside the Files table changes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_task_scheduler.py -q`
- `pytest packages/ai-parrot/tests/experts/test_expert_stages_docs.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
def test_assign_uses_partition_wave(monkeypatch):
    """Spy on roster.partition_wave: assign() calls it once per wave and its chunks are unchanged."""  # fails on dev
def test_shipped_template_strong_plain_split():
    """The shipped roster's strong/plain split equals the template as shipped."""  # green on dev since ae9a1240e1; must stay green
def test_roster_config_ignores_legacy_expert_tier_seats():
    """Added for AC-3 (not in spec §4): a legacy expert_tier_seats key validates and is dropped."""  # fails on dev
# removed: test_eligible_seats_for_tier_plain_only; test_tier_seat_hint.py (5 tests); test_expert_stages_docs.py only loses a PAGES entry
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-tech-debt-2 --feature-id FEAT-1050`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-tech-debt-2.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close <TASK-ID> sdd-coder-engine-tech-debt-2 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6600
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 2764eaeeec93712b53e36bbaee42e670d3fb58e2
- Closed at (UTC): 2026-12-19T02:04:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 275s · Tokens: n/a |
