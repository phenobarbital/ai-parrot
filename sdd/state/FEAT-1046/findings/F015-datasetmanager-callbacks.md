---
id: F015
query_id: Q029
type: grep
intent: "Find how DatasetManager stores callbacks/getters that may point at a discarded clone."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-020]
parent_id: null
depth: 0
---

# F015 — DatasetManager callback/getter slots that can pin a discarded clone

## Summary

The dataset manager keeps two single-slot, strongly-referenced hooks: `_on_change_callback` (set by `set_on_change`, invoked at tool.py:1373) and `_repl_locals_getter` (set by `set_repl_locals_getter`, awaited at tool.py:4624). The grep shows no unset/clear method for them - the only way to detach is to set another callable. `weakref` is used in this package only for snapshot seeds (`_snapshot_seeds`, tool.py:950) and refresh bookkeeping (refresh.py), not for these hooks.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 952
  symbol: `_on_change_callback`
  excerpt: |
            self._on_change_callback: Optional[Callable[[], None]] = None

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 957
  symbol: `_repl_locals_getter`
  excerpt: |
            self._repl_locals_getter: Optional[Callable[[], Awaitable[Dict[str, Any]]]] = None

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1337
  symbol: `set_on_change`
  excerpt: |
        def set_on_change(self, callback: Callable[[], None]) -> None:

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1339
  symbol: `set_on_change (assignment)`
  excerpt: |
            self._on_change_callback = callback

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1341
  symbol: `set_repl_locals_getter`
  excerpt: |
        def set_repl_locals_getter(self, getter: Callable[[], Awaitable[Dict[str, Any]]]) -> None:

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1349
  symbol: `set_repl_locals_getter (assignment)`
  excerpt: |
            self._repl_locals_getter = getter

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 1373
  symbol: `on-change invocation`
  excerpt: |
                    self._on_change_callback()

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 4624
  symbol: `repl locals getter call site`
  excerpt: |
            repl_locals = await self._repl_locals_getter()

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 950
  symbol: `_snapshot_seeds (weakref)`
  excerpt: |
            self._snapshot_seeds: Dict[str, Tuple[str, "weakref.ref[DatasetEntry]", "weakref.ref[pd.DataFrame]"]] = {}

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/refresh.py`
  lines: 792
  symbol: `refresh owner_ref (weakref)`
  excerpt: |
            self.owner_ref: weakref.ReferenceType[DatasetManager] = weakref.ref(owner)

## Notes

- Stage A.4 ('comprobar la identidad del enlace antes de retirarlo') needs either a small new API (e.g. clear-if-current) or the caller comparing private attributes. The handler's `on_change` is an anonymous lambda (agent.py:1653), so it must be kept in a variable to be compared later.
- Writers of these slots found in this lane: agent.py:1622, 1653-1654, 1666-1667 and data.py:965-966. dataset_manager/tool.py itself was not read (grep only), so the 'no clear method' statement rests on the grep pattern `callback|_getter|set_.*provider|weakref`.
