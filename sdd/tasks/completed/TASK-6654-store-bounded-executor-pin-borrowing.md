# TASK-6654: Skill store: bounded inference executor, explicit pin hand-off, borrow_encoder_from with named errors

**Feature**: FEAT-1053 — skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)
**Spec**: `sdd/specs/skills-mixin-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6653
**Assigned-to**: unassigned

**Discovered-from**: `issue:dd935db5c09e`
**Discovered-from**: `issue:970e38286c54`
**Discovered-from**: `issue:6348d0d497f3`
**Discovered-from**: `issue:0b83da06fffd`

---

## Context

Implements spec §2 **M2** (§1 A store side, §1 C). `SkillRegistry._run_gated` (`store.py:506`) hands a lease pin to an
`asyncio.to_thread` worker through the private attribute `pin._skill_worker_started` set without a lock, so a cancelled
awaiter can release a pin the worker is about to enter (`issue:dd935db5c09e`, `issue:970e38286c54`). Synchronous
inference is gated by `_SYNC_EMBEDDING_GATES`, a module dict holding strong model references reclaimed only through
`sys.getrefcount(model) <= 3`, and a queued call blocks a default-executor thread while it waits on the semaphore
(`issue:6348d0d497f3`: `7de00ea1f3` already evicts the map, only its refcount rule and the blocked thread remain). Tenant
stores read the parent's private `_encoder_lease` through `getattr` and fail with a bare `RuntimeError` after the
parent's cleanup (the coupling and error parts of `issue:0b83da06fffd`). TASK-6653 created `SkillEncoderPin`.

---

## Scope

**Ladder**: R3 · reuses `concurrent.futures.ThreadPoolExecutor` with `loop.run_in_executor`, replacing the
`asyncio.to_thread` call sites at `store.py:506` · est. 70 LOC

- Delete `_SYNC_EMBEDDING_GATES`, `_SYNC_EMBEDDING_GATES_LOCK`, `_sync_embedding_gate`, `_reclaim_sync_embedding_gates`,
  `_run_sync_embedding`, `SkillRegistry._release_pin_if_idle` and the reclaim call in `cleanup()` (`store.py:1245-1248`).
  Keep `_SYNC_EMBEDDING_CONCURRENCY = 4`. Remove the `sys` import if nothing else uses it.
- Add the module function `_skill_embedding_executor()`: one process-wide
  `ThreadPoolExecutor(max_workers=_SYNC_EMBEDDING_CONCURRENCY, thread_name_prefix="skill-embedding")`, created lazily under a
  module `threading.Lock` and forgotten in a forked child (one `os.register_at_fork(after_in_child=...)` at import, guarded by
  `hasattr(os, "register_at_fork")`).
- Rewrite `_run_gated`: every synchronous call goes through `loop.run_in_executor(_skill_embedding_executor(), ...)`. With a
  lease, reserve `pin = lease.use()` before submission and, on ANY exception or cancellation of the await,
  `pin.release_if_unclaimed()` and re-raise.
- Rewrite `_run_pinned_sync(pin, function, args, kwargs)` (no `model` argument any more): `pin.claim()` first — when it returns
  `False` raise `RuntimeError("skill embedding cancelled before start")` without running inference — and `pin.release()` in
  `finally`.
- Add `SkillRegistry.borrow_encoder_from(parent)` and the attribute `_borrowed_from: str | None = None` (set in `__init__`);
  call it from `mixin.py:556` instead of the `getattr`.
- Named errors when `lease.use()` raises because the lease was released (chained `from` the original):
  `RuntimeError(f"Skill store {self.namespace!r} cannot embed: the shared encoder borrowed from {self._borrowed_from!r} was released")`
  for a borrowed lease, `RuntimeError(f"Skill store {self.namespace!r} cannot embed: its encoder lease was released by cleanup()")`
  for an owned one.
- Rewrite the two gate tests of `test_skill_tenant_store.py` and add the new Module 2 tests (Test Specification).

**NOT in scope**: `configure()` / `search_skills` changes (TASK-6655); agent identity in the mixin (TASK-6656); any other
line of `mixin.py`; `executor.shutdown()` from `cleanup()` (the executor is process-wide, spec §7); wiki pages (TASK-6659).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | bounded executor, pin protocol, `borrow_encoder_from`, named errors, gate map removed |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | one line: `registry.borrow_encoder_from(self._skill_registry)` at `mixin.py:556` |
| `packages/ai-parrot/tests/unit/test_skill_tenant_store.py` | MODIFY | gate tests rewritten, four new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.embeddings.registry import EmbeddingRegistry, SkillEncoderPin  # registry.py:130; SkillEncoderPin created by TASK-6653
from parrot.skills.store import SkillRegistry, create_skill_registry      # verified: store.py:244, :1251
from concurrent.futures import ThreadPoolExecutor                         # stdlib
import functools                                                          # stdlib (functools.partial for run_in_executor kwargs)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/store.py
_SYNC_EMBEDDING_CONCURRENCY = 4                                                   # line 61
_SYNC_EMBEDDING_GATES: dict[int, tuple[Any, threading.BoundedSemaphore]] = {}    # line 62 (delete)
_SYNC_EMBEDDING_GATES_LOCK = threading.Lock()                                     # line 63 (delete)
def _sync_embedding_gate(model: Any) -> threading.BoundedSemaphore: ...           # line 88 (delete)
def _reclaim_sync_embedding_gates() -> None: ...                                  # line 99 (delete; uses sys.getrefcount at :110)
def _run_sync_embedding(model: Any, function: Any, *args: Any, **kwargs: Any) -> Any: ...  # line 115 (delete)
class SkillRegistry:                                                              # line 244
    def __init__(self, namespace: str = "default", ...): ...                      # line 266; sets _encoder_lease (:302), _borrowed_encoder_lease (:303)
    async def _embedding_value(self, text: str) -> Any: ...                       # line 471 (calls _run_gated at :493 and :498)
    async def _run_gated(self, function: Any, *args: Any, **kwargs: Any) -> Any: ...  # line 506
    def _run_pinned_sync(pin: Any, model: Any, function: Any, args: tuple, kwargs: dict) -> Any: ...  # line 525 (staticmethod)
    def _release_pin_if_idle(pin: Any) -> None: ...                               # line 534 (staticmethod, delete)
    async def cleanup(self) -> None: ...                                          # line 1221 (reclaim call at :1248)
# packages/ai-parrot/src/parrot/embeddings/registry.py (after TASK-6653)
class SkillEncoderPin:  # claim() -> bool, release_if_unclaimed() -> bool, release() -> None
class SkillEncoderLease:
    def use(self) -> SkillEncoderPin: ...  # RuntimeError("SkillEncoderLease.use() called after release()") after release
# packages/ai-parrot/src/parrot/skills/mixin.py
    async def _configure_tenant_store_registries(self) -> None: ...               # line 532 (the getattr is at :556)
```

### Does NOT Exist
- ~~`_skill_embedding_executor`~~, ~~`SkillRegistry.borrow_encoder_from`~~, ~~`SkillRegistry._borrowed_from`~~ — not defined (this task).
- ~~`SkillEncoderLease.borrow`~~ / ~~`SkillEncoderLease.namespace`~~ — the lease knows no store; the store records the parent namespace.
- ~~`asyncio.to_thread(..., executor=...)`~~ — `to_thread` takes no executor; use `loop.run_in_executor`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/skills/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/skills/mixin.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/test_skill_tenant_store.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_SYNC_EMBEDDING_GATES",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_SYNC_EMBEDDING_GATES_LOCK",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_sync_embedding_gate",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_reclaim_sync_embedding_gates",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_run_sync_embedding",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._run_gated",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._run_pinned_sync",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._release_pin_if_idle",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.cleanup",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_tenant_store_registries",
    "sym:packages/ai-parrot/tests/unit/test_skill_tenant_store.py#test_ranking_equivalence",
    "sym:packages/ai-parrot/tests/unit/test_skill_tenant_store.py#test_cleanup_reclaims_inference_gate_after_owners_drain"
  ]
}
```

## Implementation Notes

### Key Constraints
- `asyncio.CancelledError` always propagates; the `except BaseException` around the await only releases an unclaimed pin.
- A call cancelled while still queued is cancelled in the executor (cancelling the asyncio future cancels the queued
  `concurrent.futures.Future`) and never runs; a running call keeps its pin until it returns (AC8).
- The executor is the only bound: at most four synchronous encoder calls run at once process-wide, and a queued call
  occupies no thread (AC7). `tests/skills/test_routing.py::test_sync_inference_is_offloaded_bounded_and_cancellation_safe`
  must pass unchanged.
- `test_skill_tenant_mixin.py:129` asserts `child._borrowed_encoder_lease is parent._encoder_lease`: keep that attribute.
- Thread workers are non-daemon and joined at exit; a hung encoder delays shutdown exactly as today (spec §7).

### References in Codebase
- `store.py:66` `_load_skill_encoder` — the module-function style to mirror.
- `registry.py` `_reset_skill_state_in_children` (TASK-6653) — the fork-reset pattern to mirror for the executor.

---

## Implementation Blueprint

### Steps (in order)
1. Delete the gate map and its helpers; add the executor helper — *why*: AC6, no module structure keyed by model identity.
2. Rewrite `_run_gated` / `_run_pinned_sync` on `SkillEncoderPin` — *why*: AC8, one release by the side that owns the pin.
3. Add `borrow_encoder_from` + `_borrowed_from` and the named errors — *why*: AC9/AC10.
4. Replace the `getattr` at `mixin.py:556` — *why*: AC9.
5. Rewrite the two gate tests, then add the four new tests — *why*: they read the deleted gate map.

### `packages/ai-parrot/src/parrot/skills/store.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_SYNC_EMBEDDING_GATES: dict\[int, tuple\[Any, threading.BoundedSemaphore\]\] = {}' store.py)
# REPLACE lines 62-63 (keep line 61) and DELETE _sync_embedding_gate / _reclaim_sync_embedding_gates / _run_sync_embedding (store.py:88-121)
_SKILL_EMBEDDING_EXECUTOR: ThreadPoolExecutor | None = None
_SKILL_EMBEDDING_EXECUTOR_LOCK = threading.Lock()


def _skill_embedding_executor() -> ThreadPoolExecutor:
    """Process-wide bounded executor for synchronous encoder calls; lazy, lock-guarded, reset in a forked child."""
    global _SKILL_EMBEDDING_EXECUTOR
    with _SKILL_EMBEDDING_EXECUTOR_LOCK:
        if _SKILL_EMBEDDING_EXECUTOR is None:
            _SKILL_EMBEDDING_EXECUTOR = ThreadPoolExecutor(
                max_workers=_SYNC_EMBEDDING_CONCURRENCY,
                thread_name_prefix="skill-embedding",
            )
        return _SKILL_EMBEDDING_EXECUTOR


def _forget_skill_embedding_executor_in_child() -> None:
    """A forked child has no executor threads: drop the inherited executor and lock."""
    global _SKILL_EMBEDDING_EXECUTOR, _SKILL_EMBEDDING_EXECUTOR_LOCK
    _SKILL_EMBEDDING_EXECUTOR = None
    _SKILL_EMBEDDING_EXECUTOR_LOCK = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_skill_embedding_executor_in_child)
```
**Why this shape**: spec §2 M2 — one process-wide pool (decision §8: skill encoders are one shared model per process).
`_forget_skill_embedding_executor_in_child` is private plumbing of the fork reset the spec requires; add `import os` if
the module lacks it.

```python
# occurrences: 1 (verified: grep -c '    async def _run_gated(self, function: Any, \*args: Any, \*\*kwargs: Any) -> Any:' store.py)
# REPLACE _run_gated, _run_pinned_sync and _release_pin_if_idle (store.py:506-541)
    async def _run_gated(self, function: Any, *args: Any, **kwargs: Any) -> Any:
        """Run one sync call on the bounded executor; with a lease reserve a pin first and release_if_unclaimed() on any error."""
        loop = asyncio.get_running_loop()
        executor = _skill_embedding_executor()
        lease = self._encoder_lease if self._encoder_lease is not None else self._borrowed_encoder_lease
        if lease is None:
            return await loop.run_in_executor(executor, functools.partial(function, *args, **kwargs))
        try:
            pin = lease.use()
        except RuntimeError as exc:
            # FILL IN: raise the named RuntimeError of the Scope (borrowed vs owned, using self._borrowed_from)
            # chained "from exc" — bounded by AC10
            raise
        try:
            return await loop.run_in_executor(executor, self._run_pinned_sync, pin, function, args, kwargs)
        except BaseException:
            pin.release_if_unclaimed()
            raise

    @staticmethod
    def _run_pinned_sync(pin: SkillEncoderPin, function: Any, args: tuple, kwargs: dict) -> Any:
        """Worker body: claim() or raise RuntimeError; release() in finally."""
        if not pin.claim():
            raise RuntimeError("skill embedding cancelled before start")
        try:
            return function(*args, **kwargs)
        finally:
            pin.release()

    def borrow_encoder_from(self, parent: "SkillRegistry") -> None:
        """Pin the parent's owned lease during this store's inference without owning it; record parent.namespace."""
        self._borrowed_encoder_lease = parent._encoder_lease
        self._borrowed_from = parent.namespace if parent._encoder_lease is not None else None
```
**Why**: the awaiter releases only a pin no worker claimed; the worker releases what it claimed (AC8). If the lease is
released between `use()` and submission nothing is pinned, because `use()` raised.

```python
# occurrences: 1 (verified: grep -c '            _reclaim_sync_embedding_gates()' store.py)
# DELETE that call and the two comment lines above it (store.py:1245-1248); keep "lease = None" only if still used
```

```python
# FILL IN: in SkillRegistry.__init__ next to self._borrowed_encoder_lease (store.py:303) add
#     self._borrowed_from: str | None = None
# — bounded by AC10 (the borrowed-lease message names the parent)
```

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            registry._borrowed_encoder_lease = getattr(self._skill_registry, "_encoder_lease", None)' mixin.py)
# REPLACE (verified: mixin.py:556)
            registry.borrow_encoder_from(self._skill_registry)
```
**Why**: AC9 — the tenant store asks the parent through a method instead of reading its private attribute.

### `packages/ai-parrot/tests/unit/test_skill_tenant_store.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -n '_SYNC_EMBEDDING_GATES' test_skill_tenant_store.py -> 398-413 in
# test_ranking_equivalence and 592-596 in test_cleanup_reclaims_inference_gate_after_owners_drain)
# FILL IN: disambiguate — in test_ranking_equivalence replace the gate assertions (lines 394-413) with the
# test_cancelled_running_call_keeps_pin_until_return check (entry.pins > baseline until the worker returns);
# replace test_cleanup_reclaims_inference_gate_after_owners_drain (line 571) with test_no_module_reference_keeps_encoder_alive;
# then add test_cancel_before_start_releases_pin_once and test_borrowed_lease_after_parent_cleanup_names_both_stores.
```

### FILL IN checklist
- [ ] named `RuntimeError` for a released lease (borrowed vs owned); AC10
- [ ] `_borrowed_from` initialised in `__init__`; AC10
- [ ] the four tests and the two rewrites in `test_skill_tenant_store.py`

---

## Acceptance Criteria

- [ ] AC6: `parrot.skills.store` defines none of `_SYNC_EMBEDDING_GATES`, `_sync_embedding_gate`, `_reclaim_sync_embedding_gates`,
  `_run_sync_embedding`, `SkillRegistry._release_pin_if_idle`, and uses no `sys.getrefcount`.
- [ ] AC7: at most four synchronous encoder calls run at once process-wide; a queued call occupies no thread;
  `test_sync_inference_is_offloaded_bounded_and_cancellation_safe` passes unchanged.
- [ ] AC8: a call cancelled while queued never runs and releases its pin; a running one keeps its pin until it returns.
- [ ] AC9: `mixin.py` no longer reads `_encoder_lease` through `getattr`; tenant stores use `borrow_encoder_from`.
- [ ] AC10: embedding through a released lease raises a `RuntimeError` naming the store (and the parent for a borrowed lease).
- [ ] `ruff check` is clean on every changed file.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_store.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -q`
- `pytest packages/ai-parrot/tests/skills/test_routing.py -q`
- `pytest packages/ai-parrot/tests/embeddings/test_registry.py -q`

## Test Specification

In `test_skill_tenant_store.py` (names from spec §4, Module 2), reusing `FakeEncoder`, `_fake_st_module`, `_patch_st` and the
`clean_embedding_registry` fixture:

- `test_cancel_before_start_releases_pin_once` — four blocked pinned calls fill the executor; a fifth is cancelled while
  queued -> its pin is released, its function never runs, `entry.pins` returns to the baseline after the blockers finish.
- `test_cancelled_running_call_keeps_pin_until_return` — (the rewritten gate part of `test_ranking_equivalence`) a cancelled
  awaiter of a running call leaves `entry.pins` above the baseline until the worker returns.
- `test_no_module_reference_keeps_encoder_alive` — replaces `test_cleanup_reclaims_inference_gate_after_owners_drain`: after
  `embed_text`, `cleanup()` and `del`, a `weakref` to the encoder dies after `gc.collect()` (poll up to 2 s, drop the task
  object first); `parrot.skills.store` has no attribute `_SYNC_EMBEDDING_GATES`.
- `test_borrowed_lease_after_parent_cleanup_names_both_stores` — parent with an owned lease, child via `borrow_encoder_from`;
  parent `cleanup()`; child `embed_text` -> `RuntimeError` whose message contains both namespaces.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug skills-mixin-tech-debt --feature-id FEAT-1053`), never on `dev`.
2. Read the spec (§1, §2 M2, §4, §5, §7); every `Depends-on` task must be `"done"` in `sdd/tasks/index/skills-mixin-tech-debt.json`.
3. Verify the Codebase Contract against the source before writing code; fix a stale entry first; never use anything
   listed under "Does NOT Exist".
4. Set this task `"in-progress"` (with `started_at`) in the index and commit only that file.
5. Implement from the Implementation Blueprint; complete every `# FILL IN:`; never change a signature or path it fixes.
6. Run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src` (the shared venv
   is editable-installed against the main checkout).
7. Commit only the files this task lists (never `git add .` / `-A`).
8. Close with `parrot sdd task close TASK-6654 skills-mixin-tech-debt verified` (never move the file by hand), fill in the
   Completion Note, and commit the SDD state.

---

## Completion Note


- Task: TASK-6654
- Feature: skills-mixin-tech-debt
- Implementation SHA: a51d5cdd1d298872f366236854e4c6bd16a6e2bc
- Closed at (UTC): 2026-12-19T10:45:04+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 240s · Tokens: 2179907/14426 |
