# TASK-5808: Brain scope and registry — one contained brain per (tenant, agent)

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

FEAT-390 keyed the brain by agent only (`~/.parrot/brains/<agent_id>/wiki.db`), so one agent
instance serving several tenants mixed them in a single brain (spec §1, defect 1). This task
implements spec **Module 1**: a scope is `(tenant, agent)`, each scope gets its own directory under
`<brain_root>/tenants/<tenant_id>/`, tenant ids are validated as path segments, and the FEAT-390
root-level brain is detected but never read or written. It also adds the three page operations
(`list_pages`, `get_page`, `delete_pages`) that the service (TASK-5813), the admin toolkit
(TASK-5814) and `forget_derived` need.

Storage layout this task owns (spec §2 "Storage layout"):

```
<brain_root>/                      # default ~/.parrot/brains/<agent_id>
├── dream.lock                     # scheduler lease (TASK-5810 / TASK-5812)
├── tenants/<tenant_id>/wiki.db    # the scope's brain
├── tenants/<tenant_id>/dream_state.json
├── wiki.db                        # LEGACY (FEAT-390): never read or written
└── dream_state.json               # LEGACY
```

---

## Scope

- Create `parrot/memory/dream/scope.py` with the layout constants, `BrainScope`, `scope_dir()`,
  `has_legacy_brain()` and `BrainRegistry`.
- Add `list_pages()`, `get_page()` and `delete_pages()` to `BrainStore` (`brain.py`).
- Write `packages/ai-parrot/tests/memory/dream/test_scope.py` (spec §4 M1 tests) and extend
  `tests/memory/dream/test_brain.py` with the page-operation tests.

**NOT in scope**:
- The scheduler state per scope and the lease (TASK-5810, TASK-5812).
- `BrainService`, `search()` on a scope, `forget_derived` (TASK-5813).
- Exporting the new names from `parrot/memory/dream/__init__.py` (TASK-5813 owns that file).
- Migrating legacy brains — they are orphaned on purpose (spec §7).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/scope.py` | CREATE | Layout constants, `BrainScope`, `scope_dir`, `has_legacy_brain`, `BrainRegistry` |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | Add `list_pages`, `get_page`, `delete_pages` to `BrainStore` |
| `packages/ai-parrot/tests/memory/dream/test_scope.py` | CREATE | M1 scope/registry tests |
| `tests/memory/dream/test_brain.py` | MODIFY | Page-operation tests (`test_brain_delete_pages`, list/get) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01). `memory/dream/*` is unchanged since the
> spec's base commit `58ec71d179`, so the spec §6 line numbers for that package still hold.

### Verified Imports
```python
from parrot.memory.dream.brain import BrainStore                   # memory/dream/brain.py:21
from parrot.utils.paths import secure_path, validate_path_segment  # utils/paths.py:52, :33
from parrot.skills.tenancy import validate_tenant_id               # skills/tenancy.py:46  (import it LAZILY — see Implementation Notes)
from parrot.knowledge.wiki import SQLiteWikiStore                  # used by tests/memory/dream/test_brain.py:5
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/brain.py
class BrainStore:                                                                    # :21
    def __init__(self, storage_dir: Path, wiki_name: str, asserted_by: str = "agent") -> None  # :31 (mkdirs storage_dir)
    self.logger                                                                      # :44
    self.storage_dir: Path                                                           # :45
    self.wiki_name: str                                                              # :47
    self._store = create_wiki_store(self.storage_dir, wiki_name=wiki_name, backend="sqlite")  # :49
    async def remember(self, text, title=None, category="note", related_pages=None) -> dict[str, Any]  # :53 -> {"page_id", ...}
    async def search(self, query: str, top_k: int = 5, max_tokens: int = 600) -> str  # :113 (never raises)
    async def copy_page_to(self, page_id: str, other: BrainStore) -> str             # :146

# packages/ai-parrot/src/parrot/knowledge/wiki/store.py  (what self._store implements)
class BaseWikiStore(ABC):                                                            # :870
    async def delete_page(self, concept_id: str) -> bool                             # :931 (SQLite impl :2547 — removes page, FTS row, attrs, embeddings, edges; True only when a row was deleted)
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]  # :938
    async def list_pages(self, category=None, limit: int = 100, origin=None) -> list[dict[str, Any]]  # :941

# packages/ai-parrot/src/parrot/utils/paths.py
def validate_path_segment(value: str, name: str = "path segment") -> str             # :33  regex ^[A-Za-z0-9][A-Za-z0-9._-]*$
def secure_path(base, *segments: str, name: str = "path segment") -> Path            # :52  resolves base, validates every segment, raises ValueError on escape; does NOT mkdir

# packages/ai-parrot/src/parrot/skills/tenancy.py
RESERVED_TENANT_NAMES: frozenset[str]   # :24  ("skills", "tenants", "kb", ... — "default" is NOT reserved)
TENANTS_DIRNAME: Final[str] = "tenants" # :42  (same value; scope.py defines its own constant, spec §3 M1)
def validate_tenant_id(value: str) -> str                                            # :46  raises ValueError (unsafe or reserved)
def tenant_skills_dir(agent_root: Path, tenant: str) -> Path                         # :58  pattern to copy: secure_path(root, TENANTS_DIRNAME, validate_tenant_id(t), ..., name="tenant id")
```

### Does NOT Exist
- ~~`BrainStore.list_pages` / `get_page` / `delete_page` / `delete_pages`~~ — `BrainStore` has only
  `remember`, `search`, `copy_page_to`; this task adds the three methods. The wiki store underneath
  (`self._store`) has `list_pages` / `get_page` / `delete_page` (singular).
- ~~`BrainStore.close()`~~ — no close or cleanup method exists; do not add one.
- ~~`BrainStore.search_memories`~~ — FEAT-571 M4 name, Phase 2 (M8). Do not add.
- ~~a registry file under `brain_root`~~ — the set of directories under `tenants/` IS the registry
  (spec §2); never write an index/registry JSON.
- ~~`parrot.memory.dream.scope`~~ — does not exist yet; this task creates it.
- ~~`scope_dir()` creating the directory~~ — `secure_path` never creates anything; directory
  creation happens only inside `BrainStore.__init__` (`brain.py:46`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/scope.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/memory/dream/brain.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_scope.py", "action": "CREATE"},
    {"path": "tests/memory/dream/test_brain.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/brain.py#BrainStore",
    "sym:packages/ai-parrot/src/parrot/utils/paths.py#secure_path",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#validate_tenant_id",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#BaseWikiStore"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Import `validate_tenant_id` lazily, inside the function.** `parrot/skills/__init__.py` imports
  the whole skills package, which pulls in `parrot.bots` (measured: ~600 modules). A module-level
  import would make `parrot.memory.dream.scope` heavy and risk a `parrot.bots` ↔ `parrot.memory`
  import cycle. `parrot.memory.dream` exports must stay lazy (spec §7, `__init__.py:31`).
- **Validate before touching the filesystem.** `scope_dir()` must raise `ValueError` for an unsafe,
  reserved or escaping tenant id *before* any directory exists — AC: "no directory is created for
  it". `BrainStore(...)` is what creates the directory, so `BrainRegistry.get()` calls
  `scope_dir()` first.
- **Never read or write `<brain_root>/wiki.db`.** `has_legacy_brain()` only checks `is_file()`.
- Memory never breaks `ask()`: the new read methods on `BrainStore` degrade (`[]` / `None`) with a
  WARNING, like `BrainStore.search` (`brain.py:131-138`).
- No new dependencies. Pydantic v2. `self.logger`.

### References in Codebase
- `packages/ai-parrot/src/parrot/skills/tenancy.py:58` — `tenant_skills_dir`, the exact
  `secure_path(root, TENANTS_DIRNAME, validate_tenant_id(t), ..., name="tenant id")` idiom.
- `packages/ai-parrot/src/parrot/skills/tenancy.py:67` — `discover_tenant_dirs`, the pattern for
  listing tenant directories and skipping invalid names with a warning.

---

## Implementation Blueprint

### Steps (in order)
1. Create `scope.py` from the block below — *why*: it is the single place that turns a tenant id
   into a path, so every later task (scheduler, service, toolkit) reuses the same validation.
2. Complete `BrainRegistry.known_tenants()` — *why*: the scheduler (TASK-5812) visits exactly the
   scopes it returns, so invalid or escaping directory names must be skipped, not returned.
3. Add the three `BrainStore` methods above `copy_page_to` — *why*: the service and toolkit must
   not reach into `BrainStore._store` themselves.
4. Write `test_scope.py` and append the page-operation tests to `tests/memory/dream/test_brain.py`.
   Define fixtures locally in each test file (no new `conftest.py`) — *why*: a shared conftest
   would be a file several concurrent tasks touch.
5. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/memory/dream/scope.py` (CREATE)
```python
"""Brain scope — map a (tenant, agent) pair to a contained brain directory (FEAT-889 M1).

A brain is scoped by the server-resolved tenant of the request and the agent. Each scope lives
under ``<brain_root>/tenants/<tenant_id>/`` (``wiki.db`` + ``dream_state.json``). The set of
directories under ``tenants/`` is the set of known scopes, so it survives a restart with no
registry file. A FEAT-390 ``wiki.db`` directly under ``brain_root`` is legacy: detected, never
read or written.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from parrot.utils.paths import secure_path  # verified: parrot/utils/paths.py:52

from .brain import BrainStore

logger = logging.getLogger(__name__)

TENANTS_DIRNAME: Final[str] = "tenants"
WIKI_FILENAME: Final[str] = "wiki.db"
STATE_FILENAME: Final[str] = "dream_state.json"
LOCK_FILENAME: Final[str] = "dream.lock"


class BrainScope(BaseModel):
    """Identity of one brain: the request tenant and the agent."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str
    agent_id: str


def scope_dir(brain_root: Path, tenant_id: str) -> Path:
    """Return ``brain_root/tenants/<tenant_id>``, contained in ``brain_root``. Creates nothing.

    Raises:
        ValueError: if tenant_id is unsafe or reserved, or the path escapes brain_root.
    """
    # Deferred import: parrot/skills/__init__.py pulls in parrot.bots (~600 modules).
    from parrot.skills.tenancy import validate_tenant_id  # verified: parrot/skills/tenancy.py:46

    return secure_path(brain_root, TENANTS_DIRNAME, validate_tenant_id(tenant_id), name="tenant id")


def has_legacy_brain(brain_root: Path) -> bool:
    """True when a FEAT-390 un-scoped ``wiki.db`` sits directly under ``brain_root``."""
    return (Path(brain_root) / WIKI_FILENAME).is_file()


class BrainRegistry:
    """Resolves and caches one ``BrainStore`` per tenant for a single agent.

    Attributes:
        brain_root: The agent's brain root directory.
        agent_id: The owning agent.
    """

    def __init__(self, brain_root: Path, agent_id: str) -> None:
        self.logger = logging.getLogger(__name__)
        self.brain_root = Path(brain_root)
        self.agent_id = agent_id
        self._stores: dict[str, BrainStore] = {}

    def get(self, tenant_id: str) -> BrainStore:
        """Return the scope's store, creating its directory on first use.

        Raises:
            ValueError: for an unsafe, reserved or escaping tenant id (no directory is created).
        """
        store = self._stores.get(tenant_id)
        if store is not None:
            return store
        directory = scope_dir(self.brain_root, tenant_id)  # validates BEFORE BrainStore mkdirs
        store = BrainStore(
            directory,
            wiki_name=f"brain-{self.agent_id}-{tenant_id}",
            asserted_by=f"agent:{self.agent_id}",
        )
        self._stores[tenant_id] = store
        return store

    def known_tenants(self) -> list[str]:
        """Tenant ids with a directory under ``brain_root/tenants``, sorted."""
        # FILL IN: return [] when brain_root/tenants is not a directory; otherwise every
        #   sub-DIRECTORY whose name passes scope_dir(self.brain_root, name), sorted. Skip (WARNING,
        #   naming the entry) names that raise ValueError — including a symlink that resolves
        #   outside brain_root (secure_path resolves it). Never create anything. — bounded by
        #   spec §2 "Storage layout" and TASK-5812, which runs cycles only for these scopes.
        raise NotImplementedError
```
**Why this shape**: `scope_dir` is copied from `tenant_skills_dir` (FEAT-707) so tenant ids follow
one rule everywhere. `get()` caches stores because a `BrainStore` opens a SQLite wiki store; it
calls `scope_dir` before `BrainStore(...)` so an invalid tenant never leaves a directory behind.
Do not change the public names — TASK-5812/5813/5814 import `scope_dir`, `STATE_FILENAME`,
`LOCK_FILENAME`, `BrainRegistry` and `has_legacy_brain`.

### `packages/ai-parrot/src/parrot/memory/dream/brain.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF 'from typing import Any' packages/ai-parrot/src/parrot/memory/dream/brain.py)
# AFTER — insert below `from typing import Any` (verified: brain.py:15)
from collections.abc import Sequence
```
```python
# occurrences: 1 (verified: grep -cxF '    async def copy_page_to(self, page_id: str, other: BrainStore) -> str:' brain.py)
# BEFORE — insert above `    async def copy_page_to(self, page_id: str, other: BrainStore) -> str:` (verified: brain.py:146)
    async def list_pages(self, category: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """Page stubs without bodies. Never raises; ``[]`` on error."""
        try:
            return await self._store.list_pages(category=category, limit=limit)
        except Exception as exc:  # noqa: BLE001 - memory must never raise
            self.logger.warning("BrainStore.list_pages failed in %s: %s", self.wiki_name, exc)
            return []

    async def get_page(self, page_id: str) -> dict[str, Any] | None:
        """One page with its body, or ``None`` (missing page or error)."""
        # FILL IN: await self._store.get_page(page_id, include_body=True); on any exception log a
        #   WARNING naming page_id and self.wiki_name and return None — bounded by spec §7
        #   "Memory never breaks ask()".
        raise NotImplementedError

    async def delete_pages(self, page_ids: Sequence[str]) -> list[str]:
        """Delete the given pages; return the ids actually deleted, in input order."""
        # FILL IN: for each distinct id in input order, `await self._store.delete_page(pid)`;
        #   append it only when that returns True (unknown ids are ignored). An exception on one id
        #   is logged as a WARNING and that id is NOT returned; the loop continues. — bounded by
        #   spec §4 test_brain_delete_pages ("deletes existing ids, ignores unknown ids, returns
        #   what it deleted").
        raise NotImplementedError

```
**Why**: the service and admin toolkit need page listing, reading and deletion without touching
`self._store`. Deletion returns only what was really deleted so `forget_derived` (TASK-5813) can
report exact ids.

### `packages/ai-parrot/tests/memory/dream/test_scope.py` (CREATE)
```python
"""FEAT-889 M1 — brain scope and registry."""
from pathlib import Path

import pytest

from parrot.memory.dream.scope import (
    TENANTS_DIRNAME,
    WIKI_FILENAME,
    BrainRegistry,
    BrainScope,
    has_legacy_brain,
    scope_dir,
)


@pytest.fixture
def brain_root(tmp_path: Path) -> Path:
    """An empty per-agent brain root."""
    return tmp_path / "brains" / "agent-a"


def test_scope_dir_contained(brain_root: Path) -> None:
    """Unsafe, reserved and traversal tenant ids raise; valid ids resolve under tenants/."""
    # FILL IN: "acme" -> brain_root.resolve()/TENANTS_DIRNAME/"acme"; "../x", "a/b", "", ".hidden",
    #   "tenants", "skills" each raise ValueError; no directory exists afterwards.


async def test_registry_isolates_tenants(brain_root: Path) -> None:
    """A page remembered for tenant A is not returned by a search for tenant B."""
    # FILL IN: registry.get("acme").remember("pgvector JSONB merge rule", title="JSONB");
    #   registry.get("acme").search("JSONB") contains it; registry.get("globex").search("JSONB") == "".


def test_registry_known_tenants_survive_restart(brain_root: Path) -> None:
    """A new registry on the same root lists the same tenants."""
    # FILL IN: get("acme"), get("globex") on one registry; a NEW BrainRegistry(brain_root, ...)
    #   .known_tenants() == ["acme", "globex"]; an invalid dir name under tenants/ is skipped.


async def test_legacy_brain_ignored(brain_root: Path) -> None:
    """A root-level wiki.db is detected, never read or written."""
    # FILL IN: write bytes to brain_root/WIKI_FILENAME; has_legacy_brain is True; after
    #   registry.get("acme").remember(...) the legacy file's bytes and mtime are unchanged.


def test_invalid_tenant_creates_no_directory(brain_root: Path) -> None:
    """get() with an unsafe tenant raises ValueError and creates nothing."""
    # FILL IN: pytest.raises(ValueError) for registry.get("../escape"); brain_root/TENANTS_DIRNAME
    #   does not exist.


def test_brain_scope_frozen() -> None:
    """BrainScope is immutable."""
    # FILL IN: assigning BrainScope(tenant_id="t", agent_id="a").tenant_id raises (pydantic frozen).
```
**Why**: these are the spec §4 M1 tests plus the AC "no directory is created for it".

### `tests/memory/dream/test_brain.py` (MODIFY)
```python
# AFTER — append at end of file (last line verified: tests/memory/dream/test_brain.py:74
#   `        assert page["body"] == "interop text"`); keep the new methods inside `class TestBrainStore:`
    async def test_brain_delete_pages(self, brain):
        """Deletes existing ids, ignores unknown ids, returns what it deleted."""
        # FILL IN: remember two pages; delete_pages([id1, "mem-unknown", id1]) == [id1];
        #   search no longer returns id1's text; id2 still present.

    async def test_list_and_get_page(self, brain):
        """list_pages returns stubs; get_page returns the body; unknown id -> None."""
        # FILL IN: remember one page; its page_id is in [p["concept_id"] for p in list_pages()];
        #   get_page(id)["body"] == text; get_page("mem-unknown") is None.
```
**Why**: `test_brain.py` is in the spec's Validation Contract and is where `BrainStore` tests live.

### FILL IN checklist
- [ ] `scope.py::BrainRegistry.known_tenants` — list valid tenant dirs, skip invalid/escaping with WARNING; bounded by spec §2 and TASK-5812
- [ ] `brain.py::BrainStore.get_page` — `include_body=True`, `None` on error; bounded by spec §7
- [ ] `brain.py::BrainStore.delete_pages` — only truly deleted ids, input order, per-id error isolation; bounded by spec §4 `test_brain_delete_pages`
- [ ] `test_scope.py` — six test bodies
- [ ] `test_brain.py` — two test bodies

---

## Acceptance Criteria

- [ ] A page written for one tenant is never returned by a search on another tenant's store (spec §5).
- [ ] A tenant id that is unsafe, reserved or escapes the brain root raises `ValueError` and no
      directory is created for it (spec §5).
- [ ] A FEAT-390 `wiki.db` at the root of the brain directory is detected and neither read nor
      modified (spec §5).
- [ ] `known_tenants()` survives a restart (new registry, same root) and skips invalid names.
- [ ] `BrainStore.delete_pages` returns exactly the ids it deleted.
- [ ] `import parrot.memory.dream.scope` does not import `parrot.skills` until `scope_dir` is called.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_scope.py -q`
- `pytest tests/memory/dream/test_brain.py -q`

---

## Test Specification

See the `test_scope.py` and `test_brain.py` blocks in the Implementation Blueprint — they are the
scaffold. Use real `BrainStore` instances over `tmp_path` (SQLite, offline); no mocks of the wiki
store are needed.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 Storage layout, §3 Module 1)
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — confirm every import and signature above before coding
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker, never change a signature or path the blueprint fixes
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5808 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: BrainScope, scope_dir, BrainRegistry and the BrainStore page operations added; merge-tier validation green; no review fixes (coder-review:67fe0201 series). Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 320s · Tokens: n/a

**Deviations from spec**: none
