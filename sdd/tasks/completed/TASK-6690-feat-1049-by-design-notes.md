# TASK-6690: Record the FEAT-1049 by-design choices at their sites

**Feature**: FEAT-1063 — DatasetManager tool fixes: hide seed_public_snapshot, record FEAT-1049 by-design choices
**Spec**: `sdd/specs/dataset-manager-tool-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6689
**Assigned-to**: unassigned
**Discovered-from**: `issue:b7577e64da63`

---

## Context

This task implements spec module M2 ("Record the FEAT-1049 by-design choices").

issue:b7577e64da63 is a FEAT-1049 review list. Commit `f5e6553c5a` fixed most of it. The owner decided on 2026-12-20
that the three remaining items are by design (spec §1). This task writes a short note at each site, so that later
reviews do not raise them again. **The task changes only comments and docstrings; behaviour stays as it is.**

1. Repeated authorization with uncached store reads. `_pre_execute` revalidates every bound alias,
   `fetch_dataset` revalidates again in its private `_semantic_operation` scope, the executor reauthorizes the plan,
   and `_finish_fetch` rechecks authority. FEAT-1049 requires each of these boundaries.
2. `_close_semantic_scope` closes a scope instead of resetting a ContextVar token. `ToolkitTool._execute` does not
   run `_post_execute` when the tool raises, so a scope can outlive its call.
3. `Executor._resolve_bound_credentials` does not reuse the general credential resolvers, which start from driver
   defaults and accept overrides or caller-provided credentials.

---

## Scope

**Ladder**: R6 · reuses existing docstrings of `_pre_execute` (`tool.py:4799`), `_close_semantic_scope` (`tool.py:4867`), `Executor._resolve_bound_credentials` (`execution.py:141`) · est. 0 LOC

- Add a comment block inside the `if self._semantic_bindings:` branch of `DatasetManager._pre_execute` (item 1).
- Extend the docstring of `DatasetManager._close_semantic_scope` (item 2).
- Extend the docstring of `Executor._resolve_bound_credentials` (item 3).
- Each note cites `issue:b7577e64da63` and FEAT-1049.

**NOT in scope**:
- Any executable statement change: authorization frequency, caching, scope lifecycle and credential resolution stay as they are.
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py`: `_resolve_fresh` already documents that it bypasses the caches.
- Batching fresh catalog reads per revalidation pass (spec §1 Deferred).
- issue:73061b3b688a (another group).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Comment in `_pre_execute`; docstring of `_close_semantic_scope` |
| `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` | MODIFY | Docstring of `Executor._resolve_bound_credentials` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.

Verified on origin/dev `2cb43f41d1`. TASK-6689 inserts 3 lines at `tool.py:874`, so every `tool.py` line number below
moves down by 3 after it lands. Locate the anchors by `grep`, not by line number.

### Verified Imports
None. No import changes.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):
    async def _semantic_authority(self, alias: str, source: Any) -> str:  # line 2372; calls catalog.resolve_semantic_binding
    async def _revalidate_semantic_frames(self) -> bool:  # line 2409
    async def _semantic_operation(self) -> AsyncIterator[None]:  # line 2468; uses _semantic_scope.set(...) / reset(token)
    async def fetch_dataset(  # line 5446; bound path sets outer = _semantic_scope.set(None), opens _semantic_operation
    async def _pre_execute(self, tool_name: str, /, **kwargs) -> None:  # line 4799
        # :4826 self._close_semantic_scope()
        # :4833 "        if self._semantic_bindings:"
        # :4834 "            _semantic_scope.set(_SemanticScope())"
        # :4835 "            await self._revalidate_semantic_frames()"
    @staticmethod  # line 4866
    def _close_semantic_scope() -> None:  # line 4867
        """Expire the tool call's validated scope (also one left open by a failed call)."""  # line 4868 (one-line docstring)

# packages/ai-parrot/src/parrot/tools/toolkit.py — ToolkitTool._execute
#   :186 await toolkit._pre_execute(self.name, **hook_kwargs)
#   :206 result = await toolkit._post_execute(self.name, result, **kwargs)   (not in a finally: skipped when the tool raises)

# packages/ai-parrot/src/parrot/datacatalog/catalog.py
#   async def _resolve_fresh(self, caller: CallerScope) -> CatalogView:  (uncached store reads for semantic checks)
#   async def resolve_semantic_binding(  # line 542

# packages/ai-parrot-semantic/src/parrot/semantic/execution.py
#   :14  from parrot.interfaces.database import get_default_credentials
#   :38  class ConnectionResolver:   :46 def resolve(self, connection: str, driver: str) -> dict[str, Any]:
#        (defaults for the driver overlaid with PARROT_SEMANTIC_CONN_<CONNECTION>_<KEY>)
#   :72  class Executor:
#   :141     def _resolve_bound_credentials(self, binding: SemanticBinding, driver: str) -> dict[str, Any]:
#   :142-145 docstring opening, ending "        catalog grants were written against is the value dispatched."
#   :146 blank line, :147 "        Args:"

# packages/ai-parrot/src/parrot/tools/databasequery/tool.py
#   :177 class DatabaseQueryTool(AbstractTool):   :309 def _get_default_credentials(   :341 def _get_credentials(
```

### Does NOT Exist
- ~~`DatabaseQueryToolkit._get_credentials`~~: the method is on `DatabaseQueryTool` (`databasequery/tool.py:341`), not on the toolkit
- ~~Any `issue:b7577e64da63` citation in `tool.py` or `execution.py`~~: none today
- ~~A `_scope_tokens` / reset-token store for `_semantic_scope` in `DatasetManager`~~: none, and none may be added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-semantic/src/parrot/semantic/execution.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._pre_execute",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager._close_semantic_scope",
    "sym:packages/ai-parrot-semantic/src/parrot/semantic/execution.py#Executor._resolve_bound_credentials"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Comments and docstrings only. `git diff` of this task must show no change to any executable line.
- Lines ≤ 120 columns (black/ruff line length).
- Keep the existing first line of each docstring; append the new paragraph after it, before `Args:` where there is one.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the comment block in `_pre_execute`. *Why*: the double revalidation looks redundant, and a reader must
   see that FEAT-1049 requires it.
2. Replace the one-line docstring of `_close_semantic_scope` with the multi-line one below. *Why*: it is the site the
   reviewer flagged for the missing reset token.
3. Insert the paragraph into `_resolve_bound_credentials`'s docstring. *Why*: the overlap with the general resolvers
   is deliberate.
4. Run `git diff` and confirm that only comment and docstring lines changed, then run the Validation Commands.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY): `_pre_execute`
```python
# occurrences: 1 (verified: grep -c '        if self._semantic_bindings:' packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py)
# AFTER — insert below `        if self._semantic_bindings:` (verified: tool.py:4833 before TASK-6689; :4836 after)
            # By design (FEAT-1049, issue:b7577e64da63): every tool call revalidates each bound alias from uncached
            # store reads (DataCatalog._resolve_fresh); a bound fetch_dataset revalidates again in its own private
            # scope, the executor reauthorizes the plan, and _finish_fetch rechecks authority. Each is a required
            # authorization boundary: never memoize or cache semantic authority across calls or boundaries.
```
**Why**: The note sits on the branch that starts the first boundary, where a reader would think of an optimization.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY): `_close_semantic_scope`
```python
# occurrences: 1 (verified: grep -c 'Expire the tool call'"'"'s validated scope (also one left open by a failed call)' tool.py)
# REPLACE the one-line docstring (verified: tool.py:4868 before TASK-6689; :4871 after) with:
        """Expire the tool call's validated scope (also one left open by a failed call).

        By design (FEAT-1049, issue:b7577e64da63) the scope is closed on entry instead of restored with a ContextVar
        reset token: ToolkitTool._execute skips _post_execute when the tool raises, so a scope can outlive its call,
        and closing it here keeps a later call from inheriting it. The close fails closed (bound frames are hidden
        without an active scope). Nested operations join through _semantic_operation, which keeps a token.
        """
```
**Why**: This keeps the original summary line and adds the rationale. The method body is unchanged.

### `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'catalog grants were written against is the value dispatched.' packages/ai-parrot-semantic/src/parrot/semantic/execution.py)
# AFTER — insert below `        catalog grants were written against is the value dispatched.` (verified: execution.py:145),
# preceded by one blank docstring line, so the paragraph ends before the existing blank line and "Args:"

        By design (FEAT-1049, issue:b7577e64da63) this does not reuse ConnectionResolver.resolve /
        get_default_credentials or DatabaseQueryTool._get_credentials: those start from driver defaults and
        accept environment overrides or caller-provided credentials, which could send a bound plan to a target
        the catalog grants were not written against.
```
**Why**: It explains the overlap the reviewer raised, at the method that owns the decision.

### FILL IN checklist
- [ ] None. Every block is complete; re-run each anchor's `grep -c` (expect 1) and confirm that `git diff` touches only comments and docstrings.

---

## Acceptance Criteria

- [ ] The three notes are present at `_pre_execute`, `_close_semantic_scope` and `Executor._resolve_bound_credentials`, each citing `issue:b7577e64da63` (spec AC 4).
- [ ] No executable statement changed in either file (spec AC 5).
- [ ] The Validation Commands pass; `ruff check` is clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_dataset_manager.py -q`
- `pytest packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py -q`
- `pytest packages/ai-parrot-semantic/tests/test_execution.py -q`

---

## Test Specification

No new tests: behaviour does not change. The Validation Commands are regression guards for the two edited modules.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `dev`
   (`parrot sdd worktree ensure --slug dataset-manager-tool-fixes --feature-id FEAT-1063`)
2. **Read the spec** at the path listed above
3. **Check dependencies**: every `Depends-on` task must be `"done"` in `sdd/tasks/index/dataset-manager-tool-fixes.json`
4. **Verify the Codebase Contract** before writing code (re-run the `grep -c` of every anchor)
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; never change a path or anchor it fixes
7. **Verify** every acceptance criterion with the Validation Commands (`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-semantic/src`)
8. **Commit the code**, staging only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6690 dataset-manager-tool-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6690
- Feature: dataset-manager-tool-fixes
- Implementation SHA: c41c06a3c2658632736d273a2ed4b3207ae631ba
- Closed at (UTC): 2026-12-20T01:52:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 99s · Tokens: 444739 in / 1949 out |
