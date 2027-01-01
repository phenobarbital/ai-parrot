# TASK-7015: Never plan or retry a codex seat for a task that writes `.agents/` or `.codex/`

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-7014
**Assigned-to**: unassigned
**Discovered-from**: `issue:db4f2d2be956`
**Discovered-from**: `issue:38564036f855`

## Context

The codex sandbox keeps `.agents/` and `.codex/` read-only. A task that declares a file there is still
planned on codex seats: every codex attempt ends as `empty_delivery`, two of three attempts are lost and
the orchestrator implements the task itself (seen on FEAT-1048 TASK-6786/TASK-6779 and on execution
84a676aa). Both ledger issues describe this one defect. Spec Module 6.

(The second symptom of the first issue — `git worktree add failed` for a later native attempt — is the
attempt-number defect fixed by TASK-7018.)

## Scope

**Ladder**: R7 · reuses `eligible_seats` (`roster.py:483`) · est. 40 LOC

- `roster.py`: constant `CODEX_READONLY_PREFIXES` and function `seats_able_to_write`.
- `engine.py`: method `SddCoderEngine._writable_labels`; apply the filter in `plan()` and on every retry
  label set; a task left without a seat is blocked with `details["codex_readonly_targets"]`.

**NOT in scope**: granting the codex sandbox write access; changing `eligible_seats`, `is_strong_seat`,
`ChunkAssigner`; re-routing an attempt that is already running; native seats (they are never removed).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | constant and filter function |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_writable_labels`; plan and retry wiring |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | unit test |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | planner test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# roster.py:14 — add Sequence to this line:
from typing import Any, Awaitable, Callable, Dict, List, Literal, Mapping, Optional, Set, Tuple
# roster.py:19
from parrot.flows.dev_loop.sdd_coder.models import PlanChunk, PlannedTask, RosterConfig, RosterSeat, SeatProbeResult
# engine.py:174 — multi-line import from roster (ChunkAssigner, RosterProbe, available_seats, default_smoke,
#   eligible_seats, is_cheap_seat, is_strong_seat, routing_band): add CODEX_READONLY_PREFIXES, seats_able_to_write
# test_roster.py:13
from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats, is_strong_seat, default_smoke
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:176` — `class RosterSeat(BaseModel)`: `label: str`, `kind` (`"mcp"` default / `"native"`), `backend: Optional[DevAgentBackend] = None` (line 192; the literal for codex is `"codex"`; a native seat has `backend=None`), `model`.
- `roster.py:483` — `def eligible_seats(assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy) -> List[RosterSeat]:`
- `roster.py:543` — `def available_seats(roster: RosterConfig, results: List[SeatProbeResult]) -> List[RosterSeat]:` (insert the new function before it).
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`:
  - `self._contract_bindings: Dict[Tuple[str, str], Tuple[str, Tuple[str, ...]]]` (line 1058) — key `(execution_id or "", task_id)`, value `(digest, targets)`; `targets` are the repo-relative declared paths. Written in `plan()` at `self._contract_bindings[(execution_id or "", task_ref.id)] = (digest, targets)`.
  - `self._executions` — `Dict[str, ExecutionPool]`; `pool.seats -> List[RosterSeat]` (`pool.py:290`); legacy seat list `self.seats`.
  - `plan()` (line 2877): `eligible = eligible_seats(assessment, seats, self._policy(execution_id))` (line 3008); seven lines below, `allowed = allowed if routed is None else routed`; the final `else:` branch builds a `ComplexityBlock(... details={"classification": ..., "required_models": ...})`.
  - `async def _eligible_retry_labels(self, ctx, task: PlannedTask, *, execution_id=None, failed_seat=None) -> Optional[Set[str]]:` (line 3343) — returns `await self._eligible_retry_labels_for_id(...)`; `None` means unrestricted.
  - `async def _eligible_retry_labels_for_id(...)` (line 3372) — second caller at line 6108: `allowed = await self._eligible_retry_labels_for_id(ctx, task_id, execution_id=execution_id, failed_seat=ladder_seat, assessment=assessment)`.
  - `def _stage_labels(self, seats, stage, policy=None) -> Set[str]:` (line 3330) — three strong-rung fallbacks call `self._stage_labels(pool.seats, "strong")`: lines 2625 (`strong = ...`), 2662 (`fallback = ...`) in the native-retry path where the task id variable is `task_id`, and line 7910 (`eligible_labels=self._stage_labels(pool.seats, "strong"),`) in the MCP attempt loop where the task is `task` (`task.task_id`).
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:375` — `class ComplexityBlock(BaseModel)`: `task_id`, `assessment_id`, `code`, `message`, `details`.
- `CoderPlan.chunks: List[PlanChunk]`, `PlanChunk.tasks: List[PlannedTask]` (`task_id`, `seat_label`), `CoderPlan.routing_blocks: List[ComplexityBlock]` (`models.py:420-452`).
- Test helpers: `_declare_for_task_0002(worktree, *rows)` (`test_engine_plan_merge.py:1080`), fixtures `git_sandbox_feature`, `noop_probe`.

### Does NOT Exist

- `roster.seats_able_to_write`, `roster.CODEX_READONLY_PREFIXES`, `SddCoderEngine._writable_labels` — this task creates them.
- `RosterSeat.can_write()` / `RosterSeat.sandbox` / `RosterSeat.readonly_paths` — a seat has no capability field; `backend == "codex"` is the only signal.
- A `ComplexityBlock` code `codex_readonly` — keep the code the branch already computes (`standard_seat_unavailable` / `complex_model_unavailable`) and add the detail key.
- `ChunkAssigner.exclude()` — filter the label sets before they reach the assigner.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#eligible_seats",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterSeat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.plan",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._eligible_retry_labels_for_id",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._stage_labels"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`

```python
# BEFORE the anchor `def available_seats(roster: RosterConfig, results: List[SeatProbeResult]) -> List[RosterSeat]:`
# (verified: roster.py:543, occurrences: 1) insert:
CODEX_READONLY_PREFIXES: tuple[str, ...] = (".agents/", ".codex/")
"""Directories the codex sandbox mounts read-only: a codex seat cannot deliver a file under them."""


def seats_able_to_write(seats: List[RosterSeat], targets: Sequence[str]) -> List[RosterSeat]:
    """``seats`` without codex seats when a target lies under a ``CODEX_READONLY_PREFIXES`` prefix.

    Args:
        seats: Candidate seats, in roster order.
        targets: Repo-relative paths the task declares.

    Returns:
        The same list when no target is affected; otherwise the seats whose backend is not ``codex``.
    """
    if not any(target.startswith(CODEX_READONLY_PREFIXES) for target in targets):
        return seats
    return [seat for seat in seats if seat.backend != "codex"]
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# 1. Import CODEX_READONLY_PREFIXES and seats_able_to_write in the roster block (line 174).

# 2. New method, placed right BEFORE `def _stage_labels(` (verified: engine.py:3330, occurrences: 1):
    def _writable_labels(
        self, labels: Optional[Set[str]], task_id: str, execution_id: Optional[str]
    ) -> Optional[Set[str]]:
        """``labels`` without seats that cannot write the task's bound targets; unchanged when none is removed.

        ``None`` (unrestricted) stays ``None`` unless a seat must be removed; then it becomes the explicit
        set of the remaining seats. A task with no contract binding is left as it is.
        """
        bound = self._contract_bindings.get((execution_id or "", task_id))
        if bound is None:
            return labels
        pool = self._executions.get(execution_id) if execution_id is not None else None
        seats = pool.seats if pool is not None else self.seats
        able = {seat.label for seat in seats_able_to_write(seats, bound[1])}
        if len(able) == len(seats):
            return labels
        return able if labels is None else labels & able

# 3. plan(): AFTER the anchor
#    `                eligible = eligible_seats(assessment, seats, self._policy(execution_id))`
#    (verified: engine.py:3008, occurrences: 1) insert:
                readonly_targets = [t for t in targets if t.startswith(CODEX_READONLY_PREFIXES)]
                eligible = seats_able_to_write(eligible, targets)
#    AFTER the line `                    allowed = allowed if routed is None else routed` insert (one indent less,
#    i.e. aligned with `if execution_id is not None:`):
                allowed = self._writable_labels(allowed, task_ref.id, execution_id) or set()
#    In the final `else:` branch, inside `details={...}` of the ComplexityBlock add as last entry:
                                **({"codex_readonly_targets": readonly_targets} if readonly_targets else {}),

# 4. _eligible_retry_labels (line 3343): wrap the return value:
        labels = await self._eligible_retry_labels_for_id(
            ctx, task.task_id, execution_id=execution_id, failed_seat=failed_seat
        )
        return self._writable_labels(labels, task.task_id, execution_id)

# 5. line 6108 caller: AFTER the statement `allowed = await self._eligible_retry_labels_for_id(...)` add:
        allowed = self._writable_labels(allowed, task_id, execution_id)

# 6. The three strong-rung fallbacks — wrap each `self._stage_labels(pool.seats, "strong")`:
#    line 2625: strong = self._writable_labels(self._stage_labels(pool.seats, "strong"), task_id, execution_id) or set()
#    line 2662: fallback = self._writable_labels(self._stage_labels(pool.seats, "strong"), task_id, execution_id) or set()
#    line 7910: eligible_labels=self._writable_labels(self._stage_labels(pool.seats, "strong"), task.task_id, execution_id),
```

**Why**: `plan()` writes the contract binding just above the routing code, so the same `targets` decide
planning and every later retry. Filtering label sets (not the assigner) keeps `ChunkAssigner` unchanged.
`or set()` keeps the type `Set[str]` where the surrounding code requires a set.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py`

```python
from parrot.flows.dev_loop.sdd_coder.roster import seats_able_to_write  # add to the import at line 13


def test_seats_able_to_write_drops_codex():
    """FEAT-1107 AC7: the codex sandbox cannot write `.agents/` or `.codex/`."""
    codex = RosterSeat(label="c", backend="codex", model="m")
    nova = RosterSeat(label="n", backend="nova", model="m")
    native = RosterSeat(label="h", kind="native")
    seats = [codex, nova, native]
    assert seats_able_to_write(seats, ["pkg/a.py"]) == seats
    assert seats_able_to_write(seats, ["pkg/a.py", ".agents/skills/x/SKILL.md"]) == [nova, native]
    assert seats_able_to_write(seats, [".codex/agents/w.toml"]) == [nova, native]
    assert seats_able_to_write([codex], [".claude/x.md", "agents/.agents/x"]) == [codex]
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py`

```python
async def test_plan_never_assigns_codex_to_agents_target(git_sandbox_feature, noop_probe):
    """FEAT-1107 AC7: a task declaring `.agents/` is blocked on a codex-only roster and routed elsewhere otherwise."""
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    await _declare_for_task_0002(worktree, "| `.agents/skills/demo/SKILL.md` | CREATE | skill |")
    codex = RosterSeat(label="c", backend="codex", model="model-c")

    engine = SddCoderEngine(roster=RosterConfig(seats=[codex]), probe=noop_probe, worktree_base_path=str(base_path))
    plan = await engine.plan("demo", str(worktree))
    planned = {t.task_id: t.seat_label for chunk in plan.chunks for t in chunk.tasks}
    assert "TASK-0002" not in planned and "TASK-0001" in planned
    block = next(b for b in plan.routing_blocks if b.task_id == "TASK-0002")
    assert block.details["codex_readonly_targets"] == [".agents/skills/demo/SKILL.md"]

    mixed = RosterConfig(seats=[codex, RosterSeat(label="n", backend="nova", model="model-n")])
    engine = SddCoderEngine(roster=mixed, probe=noop_probe, worktree_base_path=str(base_path))
    for _ in range(3):  # rotation must never land TASK-0002 on the codex seat
        plan = await engine.plan("demo", str(worktree))
        planned = {t.task_id: t.seat_label for chunk in plan.chunks for t in chunk.tasks}
        assert planned.get("TASK-0002") in (None, "n")
```

### Steps (in order)

1. `roster.py` and its unit test.
2. `engine.py` steps 1–6 in the order listed; re-locate each anchor by its text (line numbers moved after
   TASK-7010 and TASK-7014).
3. The planner test; run the Validation Commands.

### FILL IN checklist

- [ ] If the sandbox task file of TASK-0002 carries a `## Complexity Contract` JSON whose targets must match
  the table, update it in the test the same way `_declare_for_task_0002` rewrites the row — bounded by: the
  test must reach routing, not fail with `complexity_contract_invalid` (then `block.code` would say so).
- [ ] If a `(execution_id, task_id)` binding is absent in a retry path (legacy call without execution), the
  helper returns `labels` unchanged — do not raise; bounded by AC7 ("offers none" applies to bound tasks).

## Acceptance Criteria

Covers: AC7

- [ ] `plan()` assigns no codex seat to a task with a target under `.agents/` or `.codex/`.
- [ ] On a codex-only roster that task is blocked and `details["codex_readonly_targets"]` names the targets; other ready tasks are still planned.
- [ ] Retry label sets (ladder result, reviewed route, three strong fallbacks) pass through `_writable_labels`.
- [ ] `ruff check` is clean on the four files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_retry_native.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_seats_able_to_write_drops_codex` | `test_roster.py` | filter semantics |
| `test_plan_never_assigns_codex_to_agents_target` | `test_engine_plan_merge.py` | block and routing |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the four listed files. Do not change
`eligible_seats` or the assigner.

## Completion Note

*(filled at close)*
