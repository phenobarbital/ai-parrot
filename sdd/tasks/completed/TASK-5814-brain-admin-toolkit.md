# TASK-5814: BrainAdminToolkit — superuser-only inspection and operation of a brain

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5813
**Assigned-to**: unassigned

---

## Context

Nothing limits who may inspect a brain as a whole, and operators have no surface to list pages,
read a cycle report or trigger a cycle (spec §1, defect 5). This task implements the toolkit half
of spec **Module 6**: `BrainAdminToolkit(AbstractToolkit)` with `tool_prefix = "brain_admin"` and
five `@requires_permission("brain.admin")` tools, plus `BrainService.admin_toolkit()` (moved here
from the M5 skeleton because it constructs this class) and the lazy `BrainAdminToolkit` export.

The toolkit is **never registered on the agent's own `ToolManager`** (requirement R9). The agent
HTTP handler mounts it on the session-scoped `ToolManager` only when PBAC allows the user
(TASK-5815). Tool names are therefore `brain_admin_search`, `brain_admin_list_pages`,
`brain_admin_read_page`, `brain_admin_cycle_status`, `brain_admin_run_cycle`.

---

## Scope

- Create `parrot/memory/dream/toolkit.py` with `BrainAdminToolkit`.
- Add `admin_toolkit()` to `BrainService` (returns one cached toolkit instance per service).
- Add `"BrainAdminToolkit": "parrot.memory.dream.toolkit"` to `_EXPORT_MODULES`.
- Write `packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py`.

**NOT in scope**:
- Mounting/unmounting in the HTTP handler and the `policies/tools.yaml` rule (TASK-5815).
- Registering the toolkit anywhere (R9 — never on the agent's own manager).
- Deleting pages from the toolkit — there is no delete tool in the spec; do not add one.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | CREATE | `BrainAdminToolkit` |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | Add `admin_toolkit()` |
| `packages/ai-parrot/src/parrot/memory/dream/__init__.py` | MODIFY | Lazy `BrainAdminToolkit` export |
| `packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py` | CREATE | M6 toolkit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01).

### Verified Imports
```python
from parrot.tools.toolkit import AbstractToolkit               # tools/toolkit.py:225
from parrot.tools.decorators import requires_permission        # tools/decorators.py:9
from parrot.observability.context import current_tenant        # observability/context.py:85 (ContextVar[Optional[str]], default None)
from parrot.memory.dream.service import BrainService           # created by TASK-5813
from parrot.memory.dream.models import DreamCycleReport        # models.py:103
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/toolkit.py
class AbstractToolkit(ServerManagedToolkit, ABC):   # :225 — every PUBLIC ASYNC method becomes a tool
    exclude_tools: tuple[str, ...] = ()             # :262
    tool_prefix: str | None = None                  # :276 — names become f"{tool_prefix}_{method}" (idempotent)
    read_tools: ClassVar[frozenset[str]] = frozenset()  # :355 — FEAT-622 "read" access; only HOST toolkits treat unlisted methods as writes
    tenant_bound: ClassVar[bool] = False            # :352 — True would require a studio_scope; keep False (cross-tenant superuser tool)
    def __init__(self, **kwargs)                    # :357
    def get_tools_sync(self) -> list[...]           # (used by ToolManager.register_toolkit, manager.py:1283)
    # tool generation copies the decorator's attribute: tool._required_permissions = bound_method._required_permissions  # :713-714

# packages/ai-parrot/src/parrot/tools/decorators.py
def requires_permission(*permissions: str):         # :9 — sets obj._required_permissions = frozenset(permissions) (:32)

# TASK-5813 (service.py)
class BrainService:
    agent_id: str; brain_root: Path
    registry: BrainRegistry        # property -> .get(t) (BrainStore), .known_tenants(), .brain_root, .agent_id
    scheduler: DreamScheduler      # property -> .lease_held, .read_state(t) -> DreamState, .state_path(t)
    async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str
    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]

# TASK-5808 (brain.py)
class BrainStore:
    async def list_pages(self, category: str | None = None, limit: int = 100) -> list[dict[str, Any]]
    async def get_page(self, page_id: str) -> dict[str, Any] | None
```

### Does NOT Exist
- ~~`AbstractToolkit.get_tools_filtered` being called on the request path~~ — nothing calls it;
  Layer 1 is the handler (TASK-5815), so this toolkit does not filter itself.
- ~~`tool.required_permissions` (no underscore) set by `@requires_permission`~~ — the decorator sets
  `_required_permissions`; that is what this task's test asserts. (`ToolManager`'s manager-level check
  reads `required_permissions` at `tools/manager.py:2041`; under PBAC the declared permission is
  ignored anyway — `auth/resolver.py:305`. The policy rule in TASK-5815 is the real gate.)
- ~~a delete / forget tool~~ — not in the spec.
- ~~`BrainService.admin_toolkit()`~~ before this task — added here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/toolkit.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/memory/dream/service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/dream/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/decorators.py#requires_permission",
    "sym:packages/ai-parrot/src/parrot/observability/context.py#current_tenant"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Exactly five public async methods** on the toolkit — every public async method becomes an
  LLM-callable tool. Helpers must be private (`_tenant()`), and sync.
- `tenant_id=None` resolves to `current_tenant.get()` (spec §3 M6). For `search`, `list_pages` and
  `read_page`, when that is also `None`, raise `ValueError("tenant_id is required when the request
  has no tenant")` — the tool framework reports the error to the model. For `run_cycle`, `None`
  after resolution means "all known scopes" (pass `None` to `run_now`).
- Return JSON-friendly values: `DreamCycleReport.model_dump(mode="json")`,
  `DreamState.model_dump(mode="json")`.
- `read_tools = frozenset({"search", "list_pages", "read_page", "cycle_status"})` — documents that
  `run_cycle` is the only operation with side effects (FEAT-622 access class). Keep
  `tenant_bound = False`.
- The toolkit module imports `BrainService` at module level (real import, not `TYPE_CHECKING`) —
  *why*: FEAT-593 `config_schema()` introspects the constructor's type hints, and a
  `TYPE_CHECKING`-only name would fail there. `service.py` imports the toolkit lazily inside
  `admin_toolkit()`, so there is no import cycle.

---

## Implementation Blueprint

### Steps (in order)
1. Create `toolkit.py`; complete the FILL INs — *why*: TASK-5815 mounts exactly these tools.
2. Add `admin_toolkit()` to `BrainService`.
3. Add the export entry.
4. Write `test_admin_toolkit.py`; run the Validation Commands.

### `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (CREATE)
```python
"""BrainAdminToolkit — administrator-only inspection of an agent's brain (FEAT-889 M6).

Never registered on the agent's own ToolManager. The agent HTTP handler mounts it on the
session-scoped ToolManager only when PBAC allows the user (``tool:brain_admin_*`` is denied to
everyone outside ``superuser`` by ``policies/tools.yaml``).
"""
from __future__ import annotations

from typing import Any, ClassVar

from parrot.observability.context import current_tenant  # verified: observability/context.py:85
from parrot.tools.decorators import requires_permission  # verified: tools/decorators.py:9
from parrot.tools.toolkit import AbstractToolkit  # verified: tools/toolkit.py:225

from .service import BrainService


class BrainAdminToolkit(AbstractToolkit):
    """Administrator-only inspection of an agent's brain."""

    tool_prefix = "brain_admin"
    read_tools: ClassVar[frozenset[str]] = frozenset({"search", "list_pages", "read_page", "cycle_status"})

    def __init__(self, service: BrainService, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._service = service

    def _tenant(self, tenant_id: str | None) -> str | None:
        """Explicit tenant, else the request tenant (may be None)."""
        return tenant_id or current_tenant.get()

    @requires_permission("brain.admin")
    async def search(self, query: str, tenant_id: str | None = None) -> str:
        """Search the brain of a tenant. Defaults to the tenant of the request."""
        # FILL IN — bounded by Implementation Notes (None tenant -> ValueError); use self._service.search.
        raise NotImplementedError

    @requires_permission("brain.admin")
    async def list_pages(self, tenant_id: str | None = None, category: str | None = None) -> list[dict[str, Any]]:
        """List the pages of a tenant's brain."""
        # FILL IN: self._service.registry.get(tenant).list_pages(category=category)
        raise NotImplementedError

    @requires_permission("brain.admin")
    async def read_page(self, page_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        """Read one brain page in full."""
        # FILL IN: self._service.registry.get(tenant).get_page(page_id)
        raise NotImplementedError

    @requires_permission("brain.admin")
    async def cycle_status(self) -> dict[str, Any]:
        """Lease holder flag, known tenants and each tenant's cycle state."""
        # FILL IN: {"agent_id", "lease_held": scheduler.lease_held, "tenants": {t:
        #   scheduler.read_state(t).model_dump(mode="json") for t in registry.known_tenants()}}
        raise NotImplementedError

    @requires_permission("brain.admin")
    async def run_cycle(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        """Trigger a dream cycle now and return its reports."""
        # FILL IN: reports = await self._service.run_now(self._tenant(tenant_id));
        #   return [r.model_dump(mode="json") for r in reports]
        raise NotImplementedError
```
**Why this shape**: tool names, the prefix and the permission are fixed by spec §3 M6. The
docstrings are the LLM-facing descriptions — keep them.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (MODIFY)
```python
# Anchor: the `async def forget_derived(` method TASK-5813 created — verify it with
#   grep -c '    async def forget_derived(' packages/ai-parrot/src/parrot/memory/dream/service.py  (expect 1)
# AFTER — append this method at the END of class BrainService (after forget_derived's last line):

    def admin_toolkit(self) -> "BrainAdminToolkit":
        """The administrator toolkit for this brain (one cached instance). Never self-registered."""
        if self._admin_toolkit is None:
            from .toolkit import BrainAdminToolkit  # lazy: toolkit.py imports this module

            self._admin_toolkit = BrainAdminToolkit(self)
        return self._admin_toolkit
```
Also add `self._admin_toolkit: Any = None` as the last line of `BrainService.__init__`, and add
`from typing import TYPE_CHECKING` handling so the `"BrainAdminToolkit"` string annotation resolves
for type checkers (`if TYPE_CHECKING: from .toolkit import BrainAdminToolkit`).
**Why**: one instance per service so `ToolManager.register_toolkit`'s keep-first check sees the
same owner across requests.

### `packages/ai-parrot/src/parrot/memory/dream/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-5813: grep -cxF '    "is_eligible": "parrot.memory.dream.eligibility",' __init__.py)
# AFTER — insert below `    "is_eligible": "parrot.memory.dream.eligibility",`
    "BrainAdminToolkit": "parrot.memory.dream.toolkit",
```

### `packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py` (CREATE)
```python
"""FEAT-889 M6 — BrainAdminToolkit."""
from pathlib import Path

import pytest

from parrot.memory.dream import BrainAdminToolkit, BrainService
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.observability.context import current_tenant

EXPECTED = {
    "brain_admin_search",
    "brain_admin_list_pages",
    "brain_admin_read_page",
    "brain_admin_cycle_status",
    "brain_admin_run_cycle",
}

# FILL IN: fixture service (BrainService("agent-a", EpisodicMemoryStore(backend=FAISSBackend(dimension=4)),
#   brain_root=tmp_path / "brains")).


def test_admin_tools_require_permission(service) -> None:
    """Every generated tool carries brain.admin and the brain_admin_ prefix."""
    # FILL IN: names == EXPECTED; each tool._required_permissions == frozenset({"brain.admin"})


def test_admin_toolkit_cached(service) -> None:
    """admin_toolkit() returns the same instance twice."""
    # FILL IN


async def test_search_and_pages_default_to_request_tenant(service) -> None:
    """tenant_id=None uses current_tenant; explicit tenant_id overrides it."""
    # FILL IN: remember a page in registry.get("acme"); token = current_tenant.set("acme");
    #   search/list_pages/read_page see it; reset token in finally; with no tenant -> ValueError.


async def test_cycle_status_and_run_cycle(service) -> None:
    """cycle_status lists known tenants and lease flag; run_cycle returns JSON reports."""
    # FILL IN: stop the service's scheduler in a finally if run_cycle acquired the lease.
```

### FILL IN checklist
- [ ] `toolkit.py` — five tool bodies
- [ ] `service.py` — `admin_toolkit()` + `_admin_toolkit` attribute + TYPE_CHECKING import
- [ ] `__init__.py` — export entry
- [ ] `test_admin_toolkit.py` — fixture + four tests

---

## Acceptance Criteria

- [ ] The toolkit exposes exactly the five `brain_admin_*` tools, each with `brain.admin` in `_required_permissions` (spec §4 `test_admin_tools_require_permission`).
- [ ] `tenant_id=None` resolves to the request tenant; no tenant → clear error (search/list/read).
- [ ] Nothing in this task registers the toolkit on any `ToolManager` (R9).
- [ ] `from parrot.memory.dream import BrainAdminToolkit` works and stays lazy.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py -q`

---

## Test Specification

See the `test_admin_toolkit.py` block. Offline; real `BrainService` over `tmp_path`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 Exposure, §3 Module 6)
3. **Check dependencies** — TASK-5813 must be `done`
4. **Verify the Codebase Contract** — including TASK-5813's `registry` / `scheduler` properties
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5814 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: BrainAdminToolkit and BrainService.admin_toolkit() added; five brain_admin_ tools require brain.admin; no review fixes; merge-tier validation green.

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 242s · Tokens: n/a

**Deviations from spec**: none
