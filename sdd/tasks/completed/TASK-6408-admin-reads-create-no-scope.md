# TASK-6408: Administrator reads never create a tenant scope

**Feature**: FEAT-1026 — brain reads honour a pending forget
**Spec**: `sdd/specs/dream-service-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:aae9d5b764b2`

---

## Context

`BrainAdminToolkit` reads a tenant's brain through `BrainRegistry.get`, which creates the scope directory.
A directory is what makes a tenant known, so the scheduler then visits every tenant id an administrator
mistyped (spec §1).

---

## Scope

**Ladder**: R7 · reuses `scope_dir` and `BrainRegistry.get` (`scope.py:69`) · est. 18 LOC

- `BrainRegistry.find`: the store of an existing scope, or `None`.
- `BrainService.list_pages` and `BrainService.read_page`, built on `find`.
- The toolkit's `search`, `list_pages` and `read_page` use them.

**NOT in scope**: `BrainService.search` and `BrainRegistry.get` (see Key Constraints), `run_cycle`,
`cycle_status`, hiding forgotten pages (TASK-6409), the wiki (TASK-6410).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/scope.py` | MODIFY | `BrainRegistry.find` |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `list_pages`, `read_page` |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | three administrator reads |
| `packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py` | MODIFY | two new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None to add: every name used is already imported in the file it is used in.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/scope.py
def scope_dir(brain_root: Path, tenant_id: str) -> Path: ...   # line 39; raises ValueError for an unsafe id, creates nothing
class BrainRegistry:                                           # line 55
    def get(self, tenant_id: str) -> BrainStore: ...           # line 69; creates the directory
    def known_tenants(self) -> list[str]: ...                  # line 87

# packages/ai-parrot/src/parrot/memory/dream/brain.py
async def list_pages(self, category: str | None = None, limit: int = 100) -> list[dict[str, Any]]: ...  # line 152
async def get_page(self, page_id: str) -> dict[str, Any] | None: ...                                    # line 164

# packages/ai-parrot/src/parrot/memory/dream/service.py
async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str: ...  # line 158

# packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py — fixture `service`; an autouse fixture grants the administrator request
```

### Does NOT Exist
- ~~`BrainRegistry.find`~~, ~~`BrainService.list_pages`~~, ~~`BrainService.read_page`~~ — this task creates them
- ~~a `create=` flag on `BrainRegistry.get`~~ — do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/dream/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/scope.py#BrainRegistry",
    "sym:packages/ai-parrot/src/parrot/memory/dream/service.py#BrainService",
    "sym:packages/ai-parrot/src/parrot/memory/dream/toolkit.py#BrainAdminToolkit"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Leave `BrainService.search` on `BrainRegistry.get`.** The directory its first call creates is the only
  way the scheduler learns a tenant. With `find` there, no new tenant would ever be consolidated.
- An unsafe tenant id raises `ValueError` from all three administrator reads. Until now `search` returned
  an empty string for one; the other two already raised.

---

## Implementation Blueprint

### Steps (in order)
1. Add `find` — *why*: the other edits need it.
2. Add the two service reads, then switch the toolkit to them.
3. Add the tests.

### `packages/ai-parrot/src/parrot/memory/dream/scope.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'def known_tenants(self) -> list[str]:' packages/ai-parrot/src/parrot/memory/dream/scope.py)
# BEFORE — insert above it (scope.py:87); keep the blank lines
    def find(self, tenant_id: str) -> BrainStore | None:
        """Return the scope's store, or ``None`` when the scope does not exist. Creates nothing.

        Raises:
            ValueError: For an unsafe, reserved or escaping tenant id.
        """
        if not scope_dir(self.brain_root, tenant_id).is_dir():
            return None
        return self.get(tenant_id)
```
**Why**: `get` creates the directory, and a directory is what makes a tenant known to the scheduler.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:' packages/ai-parrot/src/parrot/memory/dream/service.py)
# BEFORE — insert above it (service.py:170); keep the blank lines
    async def list_pages(self, tenant_id: str, category: str | None = None) -> list[dict[str, Any]]:
        """List the pages of an existing scope.

        Args:
            tenant_id: The tenant scope to read. An unknown one is not created.
            category: Optional category filter.

        Returns:
            Page stubs without bodies; empty when the scope does not exist.

        Raises:
            ValueError: If the tenant id is invalid.
        """
        store = self._registry.find(tenant_id)
        if store is None:
            return []
        return await store.list_pages(category=category)

    async def read_page(self, tenant_id: str, page_id: str) -> dict[str, Any] | None:
        """Read one page of an existing scope in full.

        Args:
            tenant_id: The tenant scope to read. An unknown one is not created.
            page_id: The page to read.

        Returns:
            The page, or ``None`` when it or its scope does not exist.

        Raises:
            ValueError: If the tenant id is invalid.
        """
        store = self._registry.find(tenant_id)
        if store is None:
            return None
        return await store.get_page(page_id)
```
**Why**: one place for the administrator reads, so the next task filters them once.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'return await self._service.search(query, tenant)' packages/ai-parrot/src/parrot/memory/dream/toolkit.py)
# REPLACE this line (toolkit.py:46) with the block below
        if self._service.registry.find(tenant) is None:
            return ""
        return await self._service.search(query, tenant)
```
**Why**: `BrainService.search` keeps creating the scope for the agent, so the administrator call checks first.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'return await self._service.registry.get(tenant).list_pages(category=category)' packages/ai-parrot/src/parrot/memory/dream/toolkit.py)
# REPLACE this line (toolkit.py:55) with the block below
        return await self._service.list_pages(tenant, category=category)
```
**Why**: no scope is created.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'return await self._service.registry.get(tenant).get_page(page_id)' packages/ai-parrot/src/parrot/memory/dream/toolkit.py)
# REPLACE this line (toolkit.py:64) with the block below
        return await self._service.read_page(tenant, page_id)
```
**Why**: no scope is created.

### `packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF -- 'async def test_cycle_status_and_run_cycle(service: BrainService) -> None:' packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py)
# BEFORE — insert above it (test_admin_toolkit.py:93); keep the blank lines
async def test_an_administrator_read_never_creates_a_scope(service: BrainService) -> None:
    """A tenant id typed by an administrator leaves no directory behind for the scheduler to visit."""
    toolkit = service.admin_toolkit()

    assert await toolkit.search("anything", "typo") == ""
    assert await toolkit.list_pages("typo") == []
    assert await toolkit.read_page("mem-x", "typo") is None
    assert service.registry.known_tenants() == []

    for call in (
        toolkit.search("anything", "../escape"),
        toolkit.list_pages("../escape"),
        toolkit.read_page("mem-x", "../escape"),
    ):
        with pytest.raises(ValueError):
            await call


async def test_the_agents_own_search_still_registers_its_tenant(service: BrainService) -> None:
    """The scheduler learns a tenant from the directory the agent's first search creates."""
    assert await service.search("anything", "acme") == ""
    assert service.registry.known_tenants() == ["acme"]
```
**Why**: the first test fails on the old code; the second guards the behaviour this task must not change.

### FILL IN checklist
- None: every block was applied in this order and run against `fabca4b0f4`.

---

## Acceptance Criteria

- [ ] The administrator `search`, `list_pages` and `read_page` return an empty result for an unknown tenant and create no directory (spec AC6)
- [ ] `BrainService.search` still creates the scope of a new tenant (AC7)
- [ ] `ruff check` reports nothing new on the changed files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_scope.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py -q`

---

## Test Specification

| Test | What it proves |
|---|---|
| `test_an_administrator_read_never_creates_a_scope` | no directory after reading an unknown tenant; `ValueError` for an unsafe one |
| `test_the_agents_own_search_still_registers_its_tenant` | the agent's path is unchanged (passes before and after) |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dream-service-tech-debt --feature-id FEAT-1026`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/dream-service-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/dream-service-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6408 dream-service-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6408
- Feature: dream-service-tech-debt
- Implementation SHA: 336cfaaf93a2ea4509c515923d96d3ff7ab83251
- Closed at (UTC): 2026-12-14T16:55:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 94s · Tokens: 303102 in / 3911 out |
