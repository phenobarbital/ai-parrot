# TASK-6653: EmbeddingRegistry: one-shot SkillEncoderPin, fork reset registered once, dispose outside the lock, provider dimension in the cache key

**Feature**: FEAT-1053 — skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)
**Spec**: `sdd/specs/skills-mixin-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:2c1e7521f1cf`
**Discovered-from**: `issue:0b83da06fffd`
**Discovered-from**: `issue:8f00baa56eca`
**Discovered-from**: `issue:dd935db5c09e`
**Discovered-from**: `issue:970e38286c54`

---

## Context

Implements spec §2 **M1** (§1 A registry side, §1 B). `SkillEncoderLease.use()` returns a bare `contextlib` manager that
`skills/store.py` drives by hand behind a private flag (`issue:dd935db5c09e`, `issue:970e38286c54`); this task gives the
hand-off an explicit, lock-guarded pin (the store side is TASK-6654). It also stops each `EmbeddingRegistry()` from
registering a fork closure that keeps `self` alive (`issue:2c1e7521f1cf`, fork part of `issue:0b83da06fffd`), moves
`model.free()` out from under `_skill_lock`, and keys the cache on the provider dimension (`issue:8f00baa56eca`).

---

## Scope

**Ladder**: R7 · reuses `EmbeddingRegistry._skill_unpin` (`registry.py:513`) and stdlib `weakref.WeakSet` · est. 110 LOC

- Add `SkillEncoderPin` (spec §3 M1 skeleton) and make `SkillEncoderLease.use()` return it: the registry unpin runs
  exactly once, outside the pin's own lock; `use()` after release keeps raising the same `RuntimeError`.
- Replace the per-instance `_register_skill_fork_reset` with a module `weakref.WeakSet` of live registries and ONE
  `_reset_skill_state_in_children()` registered at import (guarded by `hasattr(os, "register_at_fork")`).
- Make `_skill_maybe_drain_locked` return the model to dispose; every caller disposes it after leaving `_skill_lock`.
- Add the sixth `CacheKey` element `output_dim` from a new static `_extract_output_dim(kwargs)` in both key sites, and
  name it in the eviction log and the `loaded_models()` docstring.
- Update the six 5-tuple test assertions and write the five Module 1 tests of spec §4.

**NOT in scope**: any change to `skills/store.py` (TASK-6654 replaces its `_run_gated` hand-off). Until then the store keeps
calling `pin.__enter__()` / `pin.__exit__(None, None, None)` by hand and assigns `pin._skill_worker_started = True`, so
`SkillEncoderPin` must NOT define `__slots__` and `__exit__` must accept the three exception arguments. Wiki pages (TASK-6659).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `SkillEncoderPin`, `use()` return type, module fork reset, drain returns the model, 6-element `CacheKey` |
| `packages/ai-parrot/tests/embeddings/test_registry.py` | MODIFY | 6-tuple assertions + five new tests |
| `packages/ai-parrot/tests/embeddings/test_matryoshka_registry.py` | MODIFY | 6-tuple assertion at line 131 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.embeddings.registry import EmbeddingRegistry, SkillEncoderLease  # verified: registry.py:130, :75
import os, threading, weakref  # stdlib; registry.py already uses os (:186) and threading (:175); add weakref
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/embeddings/registry.py
CacheKey = Tuple[str, str, Optional[int], Optional[str], Optional[str]]          # line 43
class _SkillEncoderEntry:                                                       # line 58 (owners, pins, future)
class SkillEncoderLease:                                                         # line 75
    def __init__(self, registry, key: str, entry: _SkillEncoderEntry, model: Any, reused: bool) -> None: ...  # line 78
    def use(self) -> ContextManager[Any]: ...                                    # line 93 (pins += 1 under registry._skill_lock, :106-109)
    async def release(self) -> None: ...                                         # line 120
class EmbeddingRegistry:                                                         # line 130
    def __init__(self, max_models: int = None) -> None: ...                      # line 152 (calls _register_skill_fork_reset at :177)
    def _register_skill_fork_reset(self) -> None: ...                            # line 179
    def _extract_matryoshka_dim(kwargs: dict) -> Optional[int]: ...              # line 223 (staticmethod)
    async def get_or_create(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any: ...  # line 322
    async def acquire_skill_encoder(self, model_name: str, *, loader: Callable[[str], Any]) -> SkillEncoderLease: ...  # line 395
    def _run_skill_loader(...): ...                                              # line 465
    def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> None: ...  # line 494
    def _skill_release_owner(self, key, entry) -> None: ...  # line 507;  _skill_unpin(self, key, entry) -> None  # line 513
    def _dispose_skill_model(self, model: Any) -> None: ...                       # line 519 (calls model.free())
    def get_or_create_sync(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any: ...  # line 590
    def loaded_models(self) -> List[CacheKey]: ...                                # line 650
    def clear(self) -> None: ...                                                  # line 682
# provider kwargs: ai-parrot-embeddings .../embeddings/google.py:16 (output_dimensionality), openai.py:13 (dimensions)
```

### Does NOT Exist
- ~~`SkillEncoderPin`~~ — `git grep -n "class SkillEncoderPin" -- packages` is empty (this task creates it).
- ~~`EmbeddingRegistry._extract_output_dim`~~, ~~`_reset_skill_state_in_children`~~ — not defined (this task).
- ~~`SkillEncoderLease.claim`~~, ~~`_SkillEncoderEntry.claimed`~~ — only the pin claims; the entry only counts `owners` / `pins`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/embeddings/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/embeddings/test_registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/embeddings/test_matryoshka_registry.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#CacheKey",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#SkillEncoderLease.use",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry._register_skill_fork_reset",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.get_or_create",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.get_or_create_sync",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.acquire_skill_encoder",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry._run_skill_loader",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry._skill_maybe_drain_locked",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry._skill_release_owner",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry._skill_unpin",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.loaded_models",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.clear",
    "sym:packages/ai-parrot/tests/embeddings/test_registry.py#TestLRUEviction.test_evicts_oldest_when_full",
    "sym:packages/ai-parrot/tests/embeddings/test_registry.py#TestLRUEviction.test_access_refreshes_lru",
    "sym:packages/ai-parrot/tests/embeddings/test_registry.py#TestPreloadUnload.test_preload_populates_cache",
    "sym:packages/ai-parrot/tests/embeddings/test_matryoshka_registry.py#TestMatryoshkaCacheKey.test_loaded_models_reports_full_key"
  ]
}
```

## Implementation Notes

### Key Constraints
- The pin lock guards only the pin's state; never call `_skill_unpin` (it takes `_skill_lock`) while holding it. `release()`
  is idempotent and thread-safe; `claim()` after `release()` returns `False` and never unpins twice.
- The fork reset holds no strong reference to a registry: the WeakSet is the only module-level reference.
- `_extract_output_dim`: `kwargs["output_dimensionality"]` first, else `kwargs["dimensions"]`, only when a positive
  `int` (reject `bool`); anything else `None`. Do not pop the kwarg: the provider constructor needs it.

---

## Implementation Blueprint

### Steps (in order)
1. Add `SkillEncoderPin` above `SkillEncoderLease` — *why*: `use()` returns it and TASK-6654 imports it.
2. Change `SkillEncoderLease.use()` to return the pin after the reservation — *why*: AC1/AC2, same reservation point as today.
3. Replace the per-instance fork hook with the module WeakSet + one registered function — *why*: AC3, `issue:2c1e7521f1cf`.
4. Make the drain return the model and move every dispose after the lock — *why*: AC4.
5. Add `_extract_output_dim` and the sixth key element in both key sites — *why*: AC5, `issue:8f00baa56eca`.
6. Update the six tuple assertions, then write the five tests — *why*: they assert the old 5-tuple.

### `packages/ai-parrot/src/parrot/embeddings/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'CacheKey = Tuple\[str, str, Optional\[int\], Optional\[str\], Optional\[str\]\]' registry.py)
# REPLACE the CacheKey alias (verified: registry.py:43) and add the pin class + WeakSet below it
CacheKey = Tuple[str, str, Optional[int], Optional[str], Optional[str], Optional[int]]
# (model_name, model_type, matryoshka_dim, backend, file_name, output_dim)

_LIVE_REGISTRIES: "weakref.WeakSet[EmbeddingRegistry]" = weakref.WeakSet()


class SkillEncoderPin:
    """One reserved in-flight use of a shared skill encoder, released exactly once (FEAT-1053)."""

    def __init__(self, registry: "EmbeddingRegistry", key: str, entry: "_SkillEncoderEntry", model: Any) -> None:
        self._registry = registry
        self._key = key
        self._entry = entry
        self.model: Any = model
        self._state = "reserved"
        self._lock = threading.Lock()

    def claim(self) -> bool:
        """Worker side: reserved -> claimed. False when the pin was already released (the worker must not run)."""
        # FILL IN: under self._lock, reserved -> claimed and return True; otherwise return False — bounded by AC1

    def release_if_unclaimed(self) -> bool:
        """Awaiter side: reserved -> released and unpin; True. False when claimed or already released."""
        # FILL IN: flip reserved -> released under self._lock, then call self._registry._skill_unpin(self._key, self._entry)
        # AFTER leaving the lock — bounded by AC1 (unpin exactly once, never under the pin lock)

    def release(self) -> None:
        """Idempotent: the first call unpins (outside the pin lock), later calls do nothing."""
        # FILL IN: any state -> released; unpin only on the first transition, outside self._lock — bounded by AC1

    def __enter__(self) -> Any:
        """claim() and return the model; RuntimeError when the pin was already released."""
        if not self.claim():
            raise RuntimeError("SkillEncoderPin entered after release()")
        return self.model

    def __exit__(self, *exc_info: Any) -> None:
        """release()."""
        self.release()
```
**Why this shape**: spec §3 M1 fixes names and states; the module WeakSet is what `_reset_skill_state_in_children` walks.
No `__slots__`: the store still sets `_skill_worker_started` on the pin until TASK-6654.

```python
# occurrences: 1 (verified: grep -c '    def use(self) -> ContextManager\[Any\]:' registry.py)
# REPLACE the whole method starting at that line (verified: registry.py:93-118)
    def use(self) -> SkillEncoderPin:
        """Reserve one pin; RuntimeError("SkillEncoderLease.use() called after release()") after release()."""
        registry = self._registry
        with registry._skill_lock:
            if self._released:
                raise RuntimeError("SkillEncoderLease.use() called after release()")
            self._entry.pins += 1
        return SkillEncoderPin(registry, self._key, self._entry, self.model)
```
**Why**: same reservation as today; only the returned object changes. Drop now-unused `contextmanager` imports (F401).

```python
# occurrences: 1 (verified: grep -c '    def _register_skill_fork_reset(self) -> None:' registry.py)
# DELETE that method (registry.py:179-196) and its call self._register_skill_fork_reset() (registry.py:177);
# put this at the end of __init__ instead:
        _LIVE_REGISTRIES.add(self)

# AFTER the EmbeddingRegistry class (module level, below registry.py:705):
def _reset_skill_state_in_children() -> None:
    """After fork in the child: new _skill_lock and empty _skill_entries for every live registry (registered once)."""
    for registry in list(_LIVE_REGISTRIES):
        registry._skill_lock = threading.Lock()
        registry._skill_entries = {}


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_skill_state_in_children)
```
**Why**: one callback per process and no closure over `self` (AC3); the child reset itself is unchanged.

```python
# occurrences: 1 (verified: grep -c '    def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> None:' registry.py)
# REPLACE that method (registry.py:494-505)
    def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> Any:
        """Drop an idle entry and return its model for disposal after the lock is released (None if nothing to free)."""
        if entry.owners > 0 or entry.pins > 0:
            return None
        if not entry.future.done():
            return None
        if self._skill_entries.get(key) is entry:
            del self._skill_entries[key]
        exc = entry.future.exception()
        return entry.future.result() if exc is None else None
# FILL IN: in _skill_release_owner, _skill_unpin, _run_skill_loader, acquire_skill_encoder's error path and clear(),
# keep the returned model(s) in a local and call self._dispose_skill_model(model) after the "with self._skill_lock:"
# block — bounded by AC4 (no free() under _skill_lock)
```

```python
# occurrences: 2 (verified: grep -c '        key: CacheKey = (model_name, model_type, matryoshka_dim, backend_val, file_name_val)' registry.py)
# FILL IN: disambiguate — the anchor appears in get_or_create (registry.py:351) and get_or_create_sync (registry.py:614);
# replace both with:
        output_dim = self._extract_output_dim(kwargs)
        key: CacheKey = (model_name, model_type, matryoshka_dim, backend_val, file_name_val, output_dim)

# AFTER _extract_matryoshka_dim (registry.py:223-250):
    @staticmethod
    def _extract_output_dim(kwargs: dict) -> Optional[int]:
        """output_dimensionality, else dimensions, when a positive int; otherwise None."""
        # FILL IN: read without popping; reject bool and non-positive values — bounded by AC5
```

### `packages/ai-parrot/tests/embeddings/test_registry.py` (MODIFY)
```python
# occurrences: 5 tuple literals (verified: grep -n '"huggingface", None, None, None)' test_registry.py -> lines 167, 229, 230, 254, 255)
# FILL IN: disambiguate — append ", None" inside each of the five tuples, e.g. ("model-0", "huggingface", None, None, None, None);
# then append the five Module 1 tests listed under Test Specification below.
```

### `packages/ai-parrot/tests/embeddings/test_matryoshka_registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'assert keys\[0\] == ("nomic-ai/nomic-embed-text-v1.5", "huggingface", 512, "onnx", "model.onnx")' test_matryoshka_registry.py)
# REPLACE (verified: test_matryoshka_registry.py:131)
        assert keys[0] == ("nomic-ai/nomic-embed-text-v1.5", "huggingface", 512, "onnx", "model.onnx", None)
```

### FILL IN checklist
- [ ] `SkillEncoderPin.claim / release_if_unclaimed / release` — state machine, unpin once outside the pin lock; AC1
- [ ] dispose-after-lock in the five callers; AC4
- [ ] `_extract_output_dim` and both key sites; AC5
- [ ] six tuple assertions + five tests

---

## Acceptance Criteria

- [ ] AC1: `SkillEncoderLease.use()` returns a `SkillEncoderPin`; `claim` / `release_if_unclaimed` / `release` unpin exactly once.
- [ ] AC2: `with lease.use() as model:` keeps working; `use()` after `release()` raises the same `RuntimeError`.
- [ ] AC3: building registries registers no fork callback; the module hook resets live registries; dropped ones are collected.
- [ ] AC4: no `free()` runs while `_skill_lock` is held (last release and `clear()`).
- [ ] AC5: `CacheKey` has six elements; different `output_dimensionality` or `dimensions` values get different instances.
- [ ] `packages/ai-parrot/tests/unit/test_skill_tenant_store.py` still passes (the store still drives the pin by hand).
- [ ] `test_cross_dist_matryoshka.py` (reads key index 2) still passes; `ruff check` is clean on every changed file.

## Validation Commands

- `pytest packages/ai-parrot/tests/embeddings/test_registry.py -q`
- `pytest packages/ai-parrot/tests/embeddings/test_matryoshka_registry.py -q`
- `pytest packages/ai-parrot-embeddings/tests/test_cross_dist_matryoshka.py -q`
- `pytest packages/ai-parrot-embeddings/tests/test_google_embedding_model.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_store.py -q`

## Test Specification

Add to `test_registry.py` (names from spec §4, Module 1):

- `test_pin_claim_release_state_machine` — `claim` then `release_if_unclaimed` -> `False`; `release_if_unclaimed` then
  `claim` -> `False`; `release()` twice unpins once (`entry.pins` back to the baseline).
- `test_pin_context_manager_compat` — `with lease.use() as model:` yields the model and unpins on exit; `use()` after
  `await lease.release()` raises.
- `test_fork_hook_registered_once_and_weak` — monkeypatch `os.register_at_fork` with a recorder: three `EmbeddingRegistry()`
  record no call; a `weakref.ref` to a dropped registry dies after `gc.collect()`; the module's
  `_reset_skill_state_in_children()` gives a live registry a new lock and empty entries.
- `test_dispose_runs_outside_skill_lock` — a model whose `free()` records `registry._skill_lock.acquire(blocking=False)`
  (and releases it again when that returned `True`) -> `True` on the last release and on `clear()`.
- `test_cache_key_separates_provider_dimensions` — patched `_build_model`: `output_dimensionality` 768 vs 1536 -> two
  instances; the same value -> one; `dimensions` likewise; `loaded_models()` key index 5 holds the value.
Reuse `test_registry.py`'s `_make_mock_model` and `patch.object(registry, "_build_model", ...)`, as its neighbours do.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug skills-mixin-tech-debt --feature-id FEAT-1053`), never on `dev`.
2. Read the spec (§1, §2 M1, §4, §5, §7); every `Depends-on` task must be `"done"` in `sdd/tasks/index/skills-mixin-tech-debt.json`.
3. Verify the Codebase Contract against the source before writing code; fix a stale entry first; never use anything
   listed under "Does NOT Exist".
4. Set this task `"in-progress"` (with `started_at`) in the index and commit only that file.
5. Implement from the Implementation Blueprint; complete every `# FILL IN:`; never change a signature or path it fixes.
6. Run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src` (the shared venv
   is editable-installed against the main checkout).
7. Commit only the files this task lists (never `git add .` / `-A`).
8. Close with `parrot sdd task close TASK-6653 skills-mixin-tech-debt verified` (never move the file by hand), fill in the
   Completion Note, and commit the SDD state.

---

## Completion Note


- Task: TASK-6653
- Feature: skills-mixin-tech-debt
- Implementation SHA: d575fd7da9760cc0886f8a584e3e6bb4a456f4a7
- Closed at (UTC): 2026-12-19T10:36:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 141s · Tokens: 1629325/10870 |
