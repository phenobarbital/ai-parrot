# TASK-5813: BrainService — the single facade the memory integration layer builds

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5808, TASK-5809, TASK-5810, TASK-5811, TASK-5812
**Assigned-to**: unassigned

---

## Context

The cut between this spec and the unification spec (FEAT-892, merged) is one class:
`BrainService` (spec §2 Overview). FEAT-892's `AgentMemoryMixin._configure_brain` already imports
`parrot.memory.dream.service.BrainService` lazily, constructs it as
`BrainService(agent_id=..., episodic_store=manager.episodic)`, requires `start`, `stop`, `search`
and `forget_derived`, and calls `search(query, tenant_id, max_tokens)` positionally from
`UnifiedMemoryManager`. **Until this task lands, any agent with `enable_brain=True` and no injected
service fails `configure()` with `ValueError("invalid_configuration: brain service is unavailable")`.**

This task implements spec **Module 5**: compose the registry (TASK-5808), the runner (TASK-5811),
the lease (TASK-5810) and the scheduler (TASK-5812) behind `start / stop / search / run_now /
forget_derived`, warn once about a legacy FEAT-390 brain, and export the new names lazily.

`admin_toolkit()` is the one facade method NOT added here: it constructs `BrainAdminToolkit`, which
TASK-5814 creates, so TASK-5814 adds the method together with the class (no commit references a
module that does not exist yet).

---

## Scope

- Create `parrot/memory/dream/service.py` with `BrainService` (constructor, `start`, `stop`,
  `search`, `run_now`, `forget_derived`, read-only `registry` and `scheduler` properties).
- Add `BrainScope`, `BrainRegistry`, `SchedulerLease`, `BrainService`, `is_eligible` to
  `_EXPORT_MODULES` in `parrot/memory/dream/__init__.py`, keeping resolution lazy.
- Write `packages/ai-parrot/tests/memory/dream/test_service.py` (spec §4 M5 tests, the two-tenant
  integration test, the legacy-brain WARNING and the import-light check).

**NOT in scope**:
- `admin_toolkit()` and the `BrainAdminToolkit` export (TASK-5814).
- Mixin wiring, `ask()` hooks, request-tenant resolution, calling `forget_derived` from user-memory
  forget — all owned by FEAT-892 (requirements R1–R10; R7 is not yet wired there — out of scope here).
- Promotion / org brain — Phase 1 never passes an `org_brain` (spec §8 Q5).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | CREATE | `BrainService` facade |
| `packages/ai-parrot/src/parrot/memory/dream/__init__.py` | MODIFY | Lazy exports for the new names |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | CREATE | M5 + integration tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01).

### Verified Imports
```python
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace   # memory/episodic/models.py:54, :214
from parrot.memory.episodic.store import EpisodicMemoryStore                # memory/episodic/store.py (EpisodicMemoryStore(backend=...))
from parrot.memory.episodic.backends.faiss import FAISSBackend              # tests: FAISSBackend(dimension=4)
from parrot.utils.paths import secure_path                                  # utils/paths.py:52
from parrot.memory.dream.models import DreamConfig, DreamCycleReport        # models.py:58, :103
from parrot.memory.dream.runner import DreamCycleRunner                     # runner.py:71
from parrot.memory.dream.scope import LOCK_FILENAME, BrainRegistry, has_legacy_brain  # TASK-5808
from parrot.memory.dream.lease import SchedulerLease                        # TASK-5810
from parrot.memory.dream.scheduler import DreamScheduler                    # TASK-5812 (new constructor)
```

### Existing Signatures to Use
```python
# FEAT-892 consumer — packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py
    brain_service: BrainService | None = None                                         # :28
    async def _configure_brain(self, config, manager) -> None                         # :292
        from parrot.memory.dream.service import BrainService                          # :300 (lazy)
        service = BrainService(agent_id=str(getattr(self, "name", None) or self.__class__.__name__),
                               episodic_store=manager.episodic)                       # :306-309
        required_methods = ("start", "stop", "search", "forget_derived")              # :312
        await service.start()   # once; stop() on cleanup                             # :319, :167
# packages/ai-parrot/src/parrot/memory/unified/manager.py
            result = await self.brain_service.search(query, self.namespace.tenant_id, self.config.max_context_tokens)  # :584-588 (positional)
            text = await self.brain_service.search(query, scope.tenant_id, self.config.max_context_tokens)             # :781

# packages/ai-parrot/src/parrot/memory/dream/runner.py
class DreamCycleRunner:  # :71
    def __init__(self, episodic_store, brain, namespace, llm_client=None, org_brain=None, config=None)  # :88

# packages/ai-parrot/src/parrot/memory/episodic/models.py
class MemoryNamespace(BaseModel):  # :214  tenant_id: str = "default"; agent_id: str (required)
class EpisodicMemory(BaseModel):   # :54   metadata: dict[str, Any] (:136) — "consolidated_into" written by
                                   #       EpisodicMemoryStore.mark_consolidated (memory/episodic/store.py:1252)

# packages/ai-parrot/src/parrot/memory/dream/__init__.py
_EXPORT_MODULES: dict[str, str] = {                       # :16
    "DreamScheduler": "parrot.memory.dream.scheduler",    # :25  <- last entry (anchor)
}
def __getattr__(name: str): ...                            # :31 (PEP 562 lazy resolution)

# TASK-5808..5812 symbols used: BrainRegistry(brain_root, agent_id).get(t) / .known_tenants();
#   BrainStore.search(query, max_tokens=...) (never raises) / .delete_pages(ids) -> list[str];
#   has_legacy_brain(root); SchedulerLease(path); DreamScheduler(factory, registry, lease, interval_hours, config)
#   .start() / .stop() / .run_now(tenant_id) / .lease_held / .read_state(t) / .state_path(t)
```

### Does NOT Exist
- ~~`BrainService.admin_toolkit()`~~ — added by TASK-5814, not here.
- ~~a get-episode-by-id method on `AbstractEpisodeBackend`~~ — `forget_derived` takes episode
  OBJECTS, not ids (spec §6).
- ~~`bot.brain_service` set by this task~~ — the FEAT-892 mixin sets it; this task only provides the class.
- ~~a configured brains directory setting in `parrot.conf`~~ — the default root is
  `~/.parrot/brains/<agent dir>` (spec §2); no setting exists, do not add one.
- ~~an `org_brain` argument on `BrainService`~~ — Phase 1 has no organisation brain.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/service.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/memory/dream/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_service.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/models.py#MemoryNamespace",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/models.py#EpisodicMemory",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin._configure_brain",
    "sym:packages/ai-parrot/src/parrot/utils/paths.py#secure_path"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Default brain root** = `~/.parrot/brains/<agent dir>`. The mixin passes the agent's display
  name (e.g. `"Sales Bot"`), which is not a safe path segment. Derive `<agent dir>` by replacing
  every run of characters outside `[A-Za-z0-9._-]` with `-` and stripping leading `-._`; if
  nothing is left, raise `ValueError("invalid_configuration: agent id ... cannot name a brain
  directory")`; then build the path with `secure_path(Path("~/.parrot/brains").expanduser(), dirname)`.
  *Why*: raising for every agent with a space in its name would make `enable_brain` unusable through
  the mixin (it passes no `brain_root`). An explicit `brain_root` is used as given.
- **Read path never raises** (spec §7 "Memory never breaks ask()"): `search` returns `""` with a
  WARNING for an invalid tenant (no directory is created — `BrainRegistry.get` validates first) and
  for any other exception.
- **Write paths raise on an invalid tenant**: `forget_derived` and `run_now(tenant_id)` let the
  `ValueError` propagate (AC: "raises on write and yields '' on read").
- **`start()` / `stop()` are idempotent** (one scheduler loop, one lease release). `start()` logs
  exactly ONE WARNING naming `<brain_root>/wiki.db` when `has_legacy_brain(brain_root)`; it never
  reads or moves it.
- The runner factory builds `DreamCycleRunner(episodic_store, registry.get(tenant),
  MemoryNamespace(tenant_id=tenant, agent_id=agent_id), llm_client=..., config=...)` — never an
  `org_brain`.
- Keep `parrot.memory.dream` lazy: only add string entries to `_EXPORT_MODULES`; do not import the
  new modules at package import time. `import parrot.memory` must not load `parrot.knowledge.wiki`
  (verified true on `dev` today — keep it so).

---

## Implementation Blueprint

### Steps (in order)
1. Create `service.py` from the block below; complete the FILL INs — *why*: this is the contract
   class FEAT-892 already calls.
2. Add the five export entries to `__init__.py` — *why*: spec §3 M5; `BrainAdminToolkit` is added by TASK-5814.
3. Write `test_service.py`; run the Validation Commands.

### `packages/ai-parrot/src/parrot/memory/dream/service.py` (CREATE)
```python
"""BrainService — the single object the memory integration layer builds (FEAT-889 M5).

Composes the per-tenant ``BrainRegistry``, the ``SchedulerLease`` and the ``DreamScheduler``. The
FEAT-892 ``AgentMemoryMixin`` constructs one per agent, calls ``start()`` / ``stop()``, and calls
``search(query, tenant_id)`` on the read path with the server-resolved tenant.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from parrot.utils.paths import secure_path  # verified: parrot/utils/paths.py:52

from ..episodic.models import EpisodicMemory, MemoryNamespace
from ..episodic.store import EpisodicMemoryStore
from .lease import SchedulerLease
from .models import DreamConfig, DreamCycleReport
from .runner import DreamCycleRunner
from .scheduler import DreamScheduler
from .scope import LOCK_FILENAME, BrainRegistry, has_legacy_brain

_DEFAULT_BRAINS_DIR = Path("~/.parrot/brains")
_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9._-]+")


def _agent_dirname(agent_id: str) -> str:
    """Safe single path segment derived from an agent id (display names allowed)."""
    # FILL IN — bounded by Implementation Notes "Default brain root".
    raise NotImplementedError


class BrainService:
    """Tenant-scoped brain for one agent: search, dream cycles, derived-page forgetting."""

    def __init__(
        self,
        agent_id: str,
        episodic_store: EpisodicMemoryStore,
        brain_root: Path | None = None,
        llm_client: Any = None,
        interval_hours: float = 24.0,
        config: DreamConfig | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self.agent_id = agent_id
        self.brain_root = (
            Path(brain_root)
            if brain_root is not None
            else secure_path(_DEFAULT_BRAINS_DIR.expanduser(), _agent_dirname(agent_id), name="agent id")
        )
        self._episodic_store = episodic_store
        self._llm_client = llm_client
        self._config = config or DreamConfig()
        self._registry = BrainRegistry(self.brain_root, agent_id)
        self._scheduler = DreamScheduler(
            self._make_runner,
            self._registry,
            SchedulerLease(self.brain_root / LOCK_FILENAME),
            interval_hours=interval_hours,
            config=self._config,
        )
        self._started = False

    @property
    def registry(self) -> BrainRegistry:
        """The per-tenant store registry (read-only use by the admin toolkit)."""
        return self._registry

    @property
    def scheduler(self) -> DreamScheduler:
        """The lease-guarded scheduler (read-only use by the admin toolkit)."""
        return self._scheduler

    def _make_runner(self, tenant_id: str) -> DreamCycleRunner:
        """Runner for one scope: that tenant's store and namespace, never an org brain."""
        return DreamCycleRunner(
            self._episodic_store,
            self._registry.get(tenant_id),
            MemoryNamespace(tenant_id=tenant_id, agent_id=self.agent_id),
            llm_client=self._llm_client,
            config=self._config,
        )

    async def start(self) -> None:
        """Idempotent. Logs one WARNING when a legacy un-scoped brain is present."""
        # FILL IN: return if started; if has_legacy_brain(self.brain_root): ONE WARNING naming
        #   self.brain_root / "wiki.db" ("legacy FEAT-390 brain ignored; move it under tenants/<tenant>/
        #   by hand"); await self._scheduler.start(); self._started = True.
        raise NotImplementedError

    async def stop(self) -> None:
        """Idempotent."""
        # FILL IN: return if not started; await self._scheduler.stop(); self._started = False.
        raise NotImplementedError

    async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str:
        """Packed pages of the scope. "" on error or invalid tenant."""
        # FILL IN: store = self._registry.get(tenant_id) and return await store.search(query,
        #   max_tokens=max_tokens); ValueError -> WARNING (tenant repr) + ""; any other Exception ->
        #   WARNING + "". — bounded by spec §5 ("yields '' on read; no directory is created").
        raise NotImplementedError

    async def run_now(self, tenant_id: str | None = None) -> list[DreamCycleReport]:
        """Run a cycle now for one scope or all known scopes (raises ValueError for an invalid tenant)."""
        return await self._scheduler.run_now(tenant_id)

    async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]:
        """Delete pages named by the episodes' "consolidated_into"; return deleted ids."""
        # FILL IN: ids = distinct non-empty str metadata["consolidated_into"] values in input order;
        #   [] when none (do not resolve the store then); else store = self._registry.get(tenant_id)
        #   (ValueError propagates — write path); return await store.delete_pages(ids); INFO log count.
        #   The page is deleted whole (spec §2 "Forgetting derived pages").
        raise NotImplementedError
```
**Why this shape**: constructor and method signatures are fixed by spec §3 M5 and by FEAT-892's
call sites (keyword `agent_id`/`episodic_store`, positional `search` args). `registry` /
`scheduler` exist for TASK-5814's read-only status tools.

### `packages/ai-parrot/src/parrot/memory/dream/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '    "DreamScheduler": "parrot.memory.dream.scheduler",' packages/ai-parrot/src/parrot/memory/dream/__init__.py)
# AFTER — insert below `    "DreamScheduler": "parrot.memory.dream.scheduler",` (verified: __init__.py:25)
    "BrainScope": "parrot.memory.dream.scope",
    "BrainRegistry": "parrot.memory.dream.scope",
    "SchedulerLease": "parrot.memory.dream.lease",
    "BrainService": "parrot.memory.dream.service",
    "is_eligible": "parrot.memory.dream.eligibility",
```
**Why**: spec §3 M5 — lazy (PEP 562) like the existing entries; `__all__` derives from the dict.
Update the module docstring's first line to mention FEAT-889's scoped brain.

### `packages/ai-parrot/tests/memory/dream/test_service.py` (CREATE)
```python
"""FEAT-889 M5 — BrainService facade (+ the two-tenant integration test)."""
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from parrot.memory.dream import BrainService
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.models import EpisodeOutcome, EpisodicMemory
from parrot.memory.episodic.store import EpisodicMemoryStore

# FILL IN: fixtures brain_root (tmp_path / "brains" / "agent-a"), fake_episodic_store
#   (EpisodicMemoryStore(backend=FAISSBackend(dimension=4)) — its backend implements get_recent and
#   update_metadata), service (BrainService("agent-a", store, brain_root=brain_root,
#   config=DreamConfig(startup_jitter_seconds=0))); helper _episode(tenant, lesson, **kw) building a
#   verified tool success with importance 8.


async def test_service_search_scoped(service) -> None:
    """Returns only the tenant's pages; "" for an invalid tenant (and no directory created)."""
    # FILL IN


async def test_service_start_stop_idempotent(service) -> None:
    """Repeated calls start one loop and release once."""
    # FILL IN: start() twice -> one scheduler task, lease held; stop() twice -> lease released once
    #   (a new SchedulerLease on the same path can acquire afterwards).


async def test_forget_derived_deletes_pages(service, fake_episodic_store) -> None:
    """Pages named by the episodes are gone from search; ids returned."""
    # FILL IN: run a real cycle for tenant "acme" (run_now("acme")) after storing an episode, reload
    #   the episode (its metadata now has consolidated_into), forget_derived("acme", [episode]) returns
    #   [page_id]; search("acme") no longer returns it; forget_derived("../x", [episode]) raises ValueError.


async def test_two_tenants_one_agent_end_to_end(service, fake_episodic_store) -> None:
    """Episodes of two tenants, one cycle each, searches never cross."""
    # FILL IN: store distinct-lesson episodes for "acme" and "globex"; run_now("acme"), run_now("globex");
    #   each report.tenant_id matches; search(<acme lesson>, "globex") == "" and vice versa; pages
    #   live only under brain_root/tenants/<t>/ (no page outside tenants/, AC).


async def test_legacy_brain_warning_once(brain_root, fake_episodic_store, caplog) -> None:
    """A root-level wiki.db is neither read nor modified, and one WARNING names it."""
    # FILL IN


def test_import_parrot_memory_stays_light() -> None:
    """Importing parrot.memory does not import the wiki plane."""
    # FILL IN: subprocess.run([sys.executable, "-c", "import sys, parrot.memory; "
    #   "assert 'parrot.knowledge.wiki' not in sys.modules"], check=True, env with PYTHONPATH inherited)


def test_default_root_for_display_name(fake_episodic_store, monkeypatch, tmp_path) -> None:
    """An agent named 'Sales Bot' gets ~/.parrot/brains/Sales-Bot (HOME patched to tmp_path)."""
    # FILL IN


async def test_mixin_constructs_real_service(monkeypatch, tmp_path) -> None:
    """FEAT-892 contract: enable_brain=True with no injected service builds and starts a real BrainService."""
    # FILL IN: monkeypatch.setenv("HOME", str(tmp_path)) FIRST (the default root is under ~/.parrot/brains);
    #   copy the MemoryHost + MockBrainAgent host pattern from tests/memory/dream/test_integration.py:122-145
    #   (AgentMemoryMixin, enable_episodic_memory=True, enable_brain=True, agent_memory_config
    #   {"storage_path": str(tmp_path / "memory.sqlite3")}); await agent.configure();
    #   isinstance(agent.brain_service, BrainService) and agent.brain_service.scheduler.lease_held;
    #   await agent.cleanup() -> lease released.
```
`from parrot.memory.agent_memory import AgentMemoryMixin` is the verified import for that test
(as `tests/memory/dream/test_integration.py:12`).

### FILL IN checklist
- [ ] `service.py::_agent_dirname`, `start`, `stop`, `search`, `forget_derived`
- [ ] `__init__.py` — five export entries + docstring line
- [ ] `test_service.py` — fixtures + eight tests (incl. the real-mixin construction test)

---

## Acceptance Criteria

- [ ] A page written for one tenant is never returned by `BrainService.search` for another tenant of the same agent (spec §5).
- [ ] An unsafe/reserved/escaping tenant yields `""` from `search` with no directory created, and raises from `forget_derived` / `run_now` (spec §5).
- [ ] `BrainService.start()` and `stop()` are idempotent (spec §5).
- [ ] `forget_derived` removes every page named by the given episodes' `consolidated_into` (spec §5).
- [ ] Phase 1 writes no page outside `tenants/<tenant_id>/`; there is no organisation brain (spec §5).
- [ ] A FEAT-390 brain at the root is neither read nor modified, and one WARNING names it (spec §5).
- [ ] Importing `parrot.memory` still does not import the wiki plane (spec §5).
- [ ] `BrainService(agent_id=..., episodic_store=...)` satisfies the FEAT-892 mixin contract
      (`start`, `stop`, `search`, `forget_derived` callable).
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

---

## Test Specification

See the `test_service.py` block. Offline: FAISS episodic backend, SQLite brain stores in `tmp_path`,
no LLM client (heuristic distill, lessons only).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 Overview + Forgetting, §3 Module 5, §5)
3. **Check dependencies** — TASK-5808, 5809, 5810, 5811 and 5812 must be `done`
4. **Verify the Codebase Contract** — including the FEAT-892 call sites in `mixin.py` / `manager.py`
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5813 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: BrainService facade and lazy exports added; no review fixes; merge-tier validation green. Attempt 1 (gpt-5.6-terra) stopped with no delivery because the blueprint cites packages/ai-parrot/tests/memory/dream/test_integration.py:122-145; the file is at tests/memory/dream/test_integration.py. Attempt 2 (gpt-5.6-sol) merged.

Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 · Duration: 563s · Tokens: n/a

**Deviations from spec**: none
