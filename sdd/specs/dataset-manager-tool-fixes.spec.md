---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot]
tags: [dataset-manager, datacatalog, semantic, tech-debt]
docs:
  policy: none
---

# Feature Specification — DatasetManager tool fixes: hide seed_public_snapshot, record FEAT-1049 by-design choices

**Feature ID**: FEAT-1063
**Status**: approved
**Date**: 2026-12-20
**Author**: agent:sdd-fix:3a14e137

## 1. Motivation & Business Requirements

### Problem Statement

This spec covers `fixgroup:197524ecee69`, which holds two ledger issues on
`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`:

- issue:0f6e2bc2936c (minor, bug). `DatasetManager.seed_public_snapshot(cache: CatalogSnapshotCache)` (FEAT-1034) is a
  public async method of the toolkit. It is listed in neither `_BASE_EXCLUDED_TOOLS` nor `_ADMIN_AND_INTERNAL_TOOLS`, so
  `get_tools()` registers it as the LLM-callable tool `dataset_seed_public_snapshot`, and schema generation warns about the
  `CatalogSnapshotCache` parameter type. The method is internal plumbing that `parrot/bots/data.py` calls from Python.
  The model must never be offered it.
- issue:b7577e64da63 (low, tech_debt). This is a FEAT-1049 review list. Commit `f5e6553c5a` already fixed the
  `public.` normalization (`physical_table_identity`), the `_fresh_guard_keys`/`_fresh_rows` forwarders and the
  class-name error check in `fetch_dataset`. Three items are still open, and the owner decided on 2026-12-20 that they are
  **by design**. Each gets an explanatory note at its site, and nothing in the code changes:
  1. A bound fetch authorizes several times, with uncached full store reads: in the `_pre_execute` pass, in the
     `_semantic_operation` of `fetch_dataset`, in plan reauthorization before dispatch, and in the authority recheck
     in `_finish_fetch`. FEAT-1049 requires revalidation at every authorization boundary
     (`sdd/specs/semantic-data-access-integration.spec.md`: "Bypass both caches for semantic checks", "Revalidate
     before seeding and after execution").
  2. `_pre_execute` closes any open semantic scope and sets a new one without keeping a ContextVar reset token.
     `ToolkitTool._execute` (`packages/ai-parrot/src/parrot/tools/toolkit.py:186-206`) does not run `_post_execute`
     when the tool raises, so a scope can be left open. Closing on entry means no later call inherits that scope, and the
     close fails closed, because bound frames are hidden while no active scope holds them. Nested operations join
     through `_semantic_operation`, which does use a token.
  3. `Executor._resolve_bound_credentials` (`packages/ai-parrot-semantic/src/parrot/semantic/execution.py:141`) overlaps
     the general credential resolvers. It is kept separate on purpose: `ConnectionResolver.resolve` (the unbound path,
     `execution.py:46`) starts from `get_default_credentials(driver)` and overlays `PARROT_SEMANTIC_CONN_*`
     variables, and `DatabaseQueryTool._get_credentials` (`packages/ai-parrot/src/parrot/tools/databasequery/tool.py:341`)
     merges defaults with caller-provided credentials. Through either path a bound query could reach a target that the
     catalog grants were not written against.

### Goals
- `seed_public_snapshot` is never an LLM tool, with or without `expose_admin_tools=True`, and stays callable from Python.
- Each of the three FEAT-1049 by-design items carries a short note at its site, so that later reviews do not raise it again.

### Non-Goals (explicitly out of scope)
- No change to authorization frequency, caching, scope lifecycle or credential resolution. The notes record the current
  behaviour; they do not change it.
- issue:73061b3b688a (FEAT-1057 nitpicks) touches the same files but belongs to another group and is not claimed here.
- Deferred: batching the per-alias fresh catalog read into one read per revalidation pass. Revisit if profiling
  shows catalog store reads dominate bound-fetch latency.

---

## 2. Architectural Design

### Overview
This feature has two small, independent edits. M1 adds one name to an existing exclusion tuple and adds a test. M2 adds
comment and docstring text only. It adds no new symbols, interfaces or dependencies.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractToolkit.get_tools()` / `exclude_tools` | uses | `DatasetManager.exclude_tools = _BASE_EXCLUDED_TOOLS + _ADMIN_AND_INTERNAL_TOOLS` (`tool.py:892`); `expose_admin_tools=True` sets `self.exclude_tools = self._BASE_EXCLUDED_TOOLS` (`tool.py:972-973`) |
| `parrot/bots/data.py:1085` | unchanged caller | still calls `await manager.seed_public_snapshot(cache)` from Python |

### New Public Interfaces
None.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: hide seed_public_snapshot | R6 | `DatasetManager._BASE_EXCLUDED_TOOLS` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:863` | Goal 1, AC 1-3 | one tuple entry | ~2 |
| M2: by-design notes | R6 | existing docstrings of `_pre_execute` (`tool.py:4799`), `_close_semantic_scope` (`tool.py:4867`), `Executor._resolve_bound_credentials` (`packages/ai-parrot-semantic/src/parrot/semantic/execution.py:141`) | Goal 2, AC 4-5 | comments/docstrings only | ~0 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 0 · deferred 1 · est. new LOC ~2

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: hide seed_public_snapshot | yes | add `"seed_public_snapshot"` to `_BASE_EXCLUDED_TOOLS` beside the FEAT-1049 host-only entries; test as below | — |
| M2: by-design notes | yes | note text and sites fixed in §1 items 1-3 | — |

### Module 1: Hide seed_public_snapshot from the LLM
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (`DatasetManager._BASE_EXCLUDED_TOOLS`, line 863)
- **Responsibility**: Add `"seed_public_snapshot"` to `_BASE_EXCLUDED_TOOLS`, with a short comment ("FEAT-1034:
  host-only snapshot adoption, called from Python by the server"). It goes in `_BASE_EXCLUDED_TOOLS` and not in
  `_ADMIN_AND_INTERNAL_TOOLS`, so that `expose_admin_tools=True` cannot restore it.
- **Tests**: `packages/ai-parrot/tests/test_dataset_manager.py`. Add
  `test_seed_public_snapshot_is_never_an_llm_tool`, which asserts:
  `"seed_public_snapshot" in DatasetManager._BASE_EXCLUDED_TOOLS`; `"dataset_seed_public_snapshot"` is absent from
  `{t.name for t in DatasetManager().get_tools()}` and from `DatasetManager(expose_admin_tools=True).get_tools()`; and
  `DatasetManager.seed_public_snapshot` is still a coroutine function. The existing
  `test_dataset_manager_default_exclude_tools` and `test_dataset_manager_expose_admin_tools_opt_in` must keep passing
  unchanged.
- **Depends on**: nothing.

### Module 2: Record the FEAT-1049 by-design choices
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`, `packages/ai-parrot-semantic/src/parrot/semantic/execution.py`
- **Responsibility** (comment and docstring text only, no statement changes):
  - `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (`DatasetManager._pre_execute`, the
    `if self._semantic_bindings:` block). Note that every tool call revalidates bound aliases from fresh store reads,
    and that `fetch_dataset` revalidates again in its own private scope. Both are required by FEAT-1049 at each
    authorization boundary, so authority must not be memoized or cached across calls or boundaries. Cite
    `DataCatalog._resolve_fresh` and issue:b7577e64da63.
  - `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (`DatasetManager._close_semantic_scope` docstring).
    Explain that the scope is closed on entry and not restored with a reset token, because `ToolkitTool._execute` skips
    `_post_execute` when the tool raises. The close fails closed. Nested operations join through
    `_semantic_operation`, which keeps a token.
  - `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` (`Executor._resolve_bound_credentials` docstring).
    Explain that it intentionally does not reuse `ConnectionResolver.resolve` / `get_default_credentials` or
    `DatabaseQueryTool._get_credentials`, because those start from driver defaults and accept environment overrides
    or caller-provided credentials.
- **Tests**: none new, because no behaviour changes. The Validation Contract files must pass on the final HEAD.
- **Depends on**: M1 (same file, sequential edits in one worktree).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_seed_public_snapshot_is_never_an_llm_tool` | M1 | excluded in both default and `expose_admin_tools=True` modes; method still callable from Python |

### Validation Contract

tests:
- packages/ai-parrot/tests/test_dataset_manager.py
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_refresh_snapshots.py
- packages/ai-parrot-semantic/tests/test_execution.py
markers: none

### Validation Notes

Run from the worktree with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-semantic/src`.

---

## 5. Acceptance Criteria

- [ ] `"seed_public_snapshot"` is in `DatasetManager._BASE_EXCLUDED_TOOLS` (issue:0f6e2bc2936c).
- [ ] `dataset_seed_public_snapshot` is absent from `get_tools()` for `DatasetManager()` and `DatasetManager(expose_admin_tools=True)`.
- [ ] `seed_public_snapshot` remains callable from Python; the existing seed tests in `test_dataset_manager_catalog.py` pass.
- [ ] The three by-design notes of §1 are present at `_pre_execute`, `_close_semantic_scope` and `Executor._resolve_bound_credentials`, each citing issue:b7577e64da63.
- [ ] M2 changes only comments and docstrings: no executable statement changes in `tool.py` or `execution.py`.
- [ ] The Validation Contract tests pass; `ruff check` is clean on the touched files.

---

## 6. Codebase Contract

Verified on origin/dev `2cb43f41d1`:

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:863` `_BASE_EXCLUDED_TOOLS: Tuple[str, ...] = (` (ends with
  `"add_semantic"`, `"set_semantic_toolkit"` at 872-873); `:877` `_ADMIN_AND_INTERNAL_TOOLS`; `:892`
  `exclude_tools = _BASE_EXCLUDED_TOOLS + _ADMIN_AND_INTERNAL_TOOLS`; `:972-973` `expose_admin_tools` → `self.exclude_tools = self._BASE_EXCLUDED_TOOLS`.
- `tool.py:3839` `async def seed_public_snapshot(self, cache: CatalogSnapshotCache) -> Tuple[str, ...]:`.
- `tool.py:2372` `async def _semantic_authority`; `:2409` `async def _revalidate_semantic_frames`; `:2468`
  `async def _semantic_operation` (uses `_semantic_scope.set`/`reset(token)`).
- `tool.py:4799` `async def _pre_execute(self, tool_name: str, /, **kwargs) -> None:` (calls `self._close_semantic_scope()`,
  then `_semantic_scope.set(_SemanticScope())` and `await self._revalidate_semantic_frames()` when `self._semantic_bindings`);
  `:4866-4867` `@staticmethod def _close_semantic_scope() -> None:`.
- `packages/ai-parrot/src/parrot/tools/toolkit.py:186` `await toolkit._pre_execute(...)`; `:206`
  `result = await toolkit._post_execute(...)` (not in a `finally`).
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:542` `async def resolve_semantic_binding`; `_resolve_fresh` above it.
- `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:141`
  `def _resolve_bound_credentials(self, binding: SemanticBinding, driver: str) -> dict[str, Any]:`; `:14`
  `from parrot.interfaces.database import get_default_credentials`; `:38` `class ConnectionResolver`.
- `packages/ai-parrot/tests/test_dataset_manager.py:740` `test_dataset_manager_default_exclude_tools`; `:754`
  `test_dataset_manager_expose_admin_tools_opt_in`.
- Does NOT exist: any `seed_public_snapshot` entry in either exclusion tuple; a tool-name test for `dataset_seed_public_snapshot`.

### Edit Sites (Blueprint Anchors)

Verified against: `2cb43f41d1`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    _BASE_EXCLUDED_TOOLS: Tuple[str, ...] = (` | `tool.py:863` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    async def _pre_execute(self, tool_name: str, /, **kwargs) -> None:` | `tool.py:4799` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    def _close_semantic_scope() -> None:` | `tool.py:4867` | 1 |
| `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` | MODIFY | `    def _resolve_bound_credentials(self, binding: SemanticBinding, driver: str) -> dict[str, Any]:` | `execution.py:141` | 1 |
| `packages/ai-parrot/tests/test_dataset_manager.py` | MODIFY | `def test_dataset_manager_expose_admin_tools_opt_in():` | `test_dataset_manager.py:754` | 1 |

---

## 7. External Dependencies and Risks

No new packages. Risk: a host that relied on the LLM calling `dataset_seed_public_snapshot` would lose that path. No such
caller exists; the only caller is `parrot/bots/data.py:1085`, from Python.

---

## 8. Open Questions

None. The owner settled the scope of issue:b7577e64da63 on 2026-12-20 (record as by-design).

---

## 10. Documentation

- **Policy**: `none`. The notes are in-code; `wiki/tools/data-catalog.md` already describes `seed_public_snapshot` as host-side.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.2 | 2026-12-20 | agent:sdd-fix:3a14e137 | /sdd-task: the general resolvers are `ConnectionResolver.resolve` and `DatabaseQueryTool._get_credentials` (not `DatabaseQueryToolkit`) |
| 0.1 | 2026-12-20 | agent:sdd-fix:3a14e137 | From `fixgroup:197524ecee69` (issue:0f6e2bc2936c, issue:b7577e64da63); owner decision: the remaining FEAT-1049 items are by design |
