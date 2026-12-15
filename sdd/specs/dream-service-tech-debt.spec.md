---
type: feature
base_branch: dev
projects:
  - ai-parrot
tags:
  - memory
  - dream-cycle
  - brain
  - privacy
docs:
  policy: required
  pages:
    - wiki/memory/agent-brain.md
  api_modules:
    - parrot.memory.dream
---

# Feature Specification: brain reads honour a pending forget

**Feature ID**: FEAT-1026
**Date**: 2026-12-14
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.0
**Discovered-from**: `issue:a6897dea613c`, `issue:aae9d5b764b2`, `issue:dbf2d9a793f3`

---

## 1. Motivation & Business Requirements

### Problem Statement

The agent brain (FEAT-889) is shared by every user of a tenant. Three gaps remain around reading it:

1. **A forgotten page stays readable** (`issue:a6897dea613c`). A user's forget marks the source episodes
   `forgotten`; the page distilled from them is deleted later, by `BrainService.drain_forgotten`. Until
   then `BrainService.search` and the administrator tools still return it. That is a few minutes when all
   is well, and without end when the deletion keeps failing or no process runs the scheduler. Nothing
   reports either case. Two existing tests assert that the page is still returned.
2. **An administrator read creates a tenant** (`issue:aae9d5b764b2`). `BrainAdminToolkit` reads through
   `BrainRegistry.get`, which creates the scope directory. A directory is what makes a tenant known, so
   the scheduler then visits every mistyped tenant id for good.
3. **`forget_derived` now raises** (`issue:dbf2d9a793f3`). FEAT-1024 made it raise `RuntimeError` for a
   page it could not delete. Its callers outside the repository had not been checked.

### Goals

- G1. Once an episode is marked `forgotten`, no brain read returns a page derived from it.
- G2. A read that cannot tell which pages are forgotten returns no page.
- G3. An administrator can see that a deletion is stuck.
- G4. An administrator read never creates a scope.
- G5. What a caller of `forget_derived` must do is written down.

### Non-Goals (explicitly out of scope)

- Deleting pages sooner, or changing the drain, its schedule or its lease.
- The window before the episodes are marked: the forget queue and its retries are unchanged.
- Episode backends other than SQLite. They cannot list forgotten episodes, so their pages are neither
  hidden nor removed, as today.
- `brain_admin_run_cycle` with an explicit tenant: it starts a cycle, so it may create the scope.
- A forgotten episode that expires while its page is still pending. `cleanup_expired()` deletes the
  episode and with it the only record of the page. Nothing in the repository calls it; filed as a
  separate ledger issue.
- An index for the new lookup (see §7).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:e0c597936812521771004f6b547c926098b606c99c60087513871da0d928419e evaluation_digest=sha256:28b9d0ed9de5b8b4dcf519f87a2bb941669245a7f1b340d6709559a35069d069 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Hiding.** The episodes already record which pages are waiting: `get_forgotten_derivations` is what the
drain reads. `BrainService.pending_forgotten_pages(tenant_id)` returns those page ids, and every read
passes them to the store as `exclude`. Both finished (`consolidated_into`) and interrupted
(`consolidation_pending`) publications count, because `_derived_page_ids` covers both.

The lookup runs before the page read. A forget committed before the read started is therefore always
honoured, and a drain that finishes in between cannot bring the page back, because it clears the mark only
after deleting the page.

Only the named pages are hidden. The unmerged amendment in PR #2379 proposed returning nothing for the
whole tenant while a forget is pending; one stuck deletion would then switch the brain off for every user.

The store asks for `limit + len(exclude)` rows and then cuts, so hidden pages never push a readable one
out of the results.

**Failing closed.** If the lookup raises, `search` returns an empty string through its existing `except`
branches. The administrator reads raise, so an operator sees the fault instead of an empty brain.

**Visibility.** `cycle_status` gains `pending_forgotten_pages`: a count per tenant, or `None` when it
cannot be read. A count that stays above zero is the sign of a stuck deletion.

**Administrator reads.** `BrainRegistry.find` returns the store of an existing scope, or `None`, and
creates nothing. `BrainService.list_pages` and `read_page` use it, and the toolkit calls those. The
toolkit's `search` checks `find` first.

`BrainService.search` must keep using `get`: it is the only call that makes a new tenant known to the
scheduler. Without it no brain would ever be consolidated. A test pins this.

**`forget_derived`.** The audit found no caller: not in this repository (the memory mixin only checks that
the method exists), not in any of the 21 sibling projects on the development machine, and not in the
installed packages. No code changes; the wiki states what a caller must do.

### Component Diagram
```
agent search ───→ registry.get  (creates the scope) ─┐
admin reads ────→ registry.find (None: empty result) ─┤
                                                      ├─→ pending_forgotten_pages ─→ store read(exclude=…)
                                                      │        └─ raises → search: ""   admin: error
cycle_status ───→ pending_forgotten_pages ─→ count per tenant
drain_forgotten ─→ remove_pages ─→ mark removed          (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `EpisodicMemoryStore.get_forgotten_derivations` | uses | unchanged; called with no effective limit |
| `BrainStore.search`, `BrainStore.list_pages` | modified | new optional `exclude` |
| `BrainService.search` | modified | excludes pending pages; still creates the scope |
| `BrainAdminToolkit` | modified | reads through the service; one new key in `cycle_status` |
| `UnifiedMemoryManager` | none | calls `search` with the same signature |

### Data Models

None.

### New Public Interfaces

`BrainRegistry.find`, `BrainService.pending_forgotten_pages`, `BrainService.list_pages`,
`BrainService.read_page`. No new tool: the administrator tools keep their names and arguments.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Administrator reads | R7 | `BrainRegistry.get` — verified: `packages/ai-parrot/src/parrot/memory/dream/scope.py:69`. No read that leaves the disk alone: Does NOT Exist `BrainRegistry.find` (query: `grep -n 'def ' packages/ai-parrot/src/parrot/memory/dream/scope.py`) | G4 | three short methods | ~18 |
| M2: Hide forgotten pages | R7 | `get_forgotten_derivations` — verified: `packages/ai-parrot/src/parrot/memory/episodic/store.py:1504`; `_derived_page_ids` — verified: `packages/ai-parrot/src/parrot/memory/dream/service.py:175`. No read filter: Does NOT Exist `BrainService.pending_forgotten_pages` (query: `grep -rn 'forgotten' packages/ai-parrot/src/parrot/memory/dream`) | G1, G2, G3 | one lookup, one parameter on two reads, one count | ~30 |
| M3: Documentation | R6 | `wiki/memory/agent-brain.md:147` — existing sections | G5, AC8 | a few sentences | ~16 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 2 · deferred 0 · est. new LOC ~64

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Administrator reads | no | — | small edits in four files; a packet saves nothing |
| M2: Hide forgotten pages | no | — | same |
| M3: Documentation | no | — | prose |

### Module 1: Administrator reads
- **Path**: `packages/ai-parrot/src/parrot/memory/dream/scope.py`, `packages/ai-parrot/src/parrot/memory/dream/service.py`, `packages/ai-parrot/src/parrot/memory/dream/toolkit.py`
- **Responsibility**: read a tenant's brain without creating it.
- **Depends on**: existing code only
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/memory/dream/scope.py  (modifies; class at line 55)
  def find(self, tenant_id: str) -> BrainStore | None:
      """Return the scope's store, or ``None`` when the scope does not exist. Creates nothing."""

  # packages/ai-parrot/src/parrot/memory/dream/service.py  (modifies; before run_now)
  async def list_pages(self, tenant_id: str, category: str | None = None) -> list[dict[str, Any]]:
      """List the pages of an existing scope."""
  async def read_page(self, tenant_id: str, page_id: str) -> dict[str, Any] | None:
      """Read one page of an existing scope in full."""
  ```

### Module 2: Hide forgotten pages
- **Path**: `packages/ai-parrot/src/parrot/memory/dream/brain.py`, `packages/ai-parrot/src/parrot/memory/dream/service.py`, `packages/ai-parrot/src/parrot/memory/dream/toolkit.py`
- **Responsibility**: leave the pages of forgotten episodes out of every read, and count them.
- **Depends on**: Module 1 (`list_pages`, `read_page`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/dream/brain.py  (modifies; lines 121 and 152)
  async def search(self, query: str, top_k: int = 5, max_tokens: int = 600, exclude: Collection[str] = ()) -> str: ...
  async def list_pages(
      self, category: str | None = None, limit: int = 100, exclude: Collection[str] = ()
  ) -> list[dict[str, Any]]: ...

  # packages/ai-parrot/src/parrot/memory/dream/service.py  (modifies; before search)
  async def pending_forgotten_pages(self, tenant_id: str) -> frozenset[str]:
      """Return the pages derived from forgotten episodes that the drain has not removed yet."""
  ```

### Module 3: Documentation
- **Path**: `wiki/memory/agent-brain.md`
- **Responsibility**: state when a forgotten page stops being readable, and the `forget_derived` contract.
- **Depends on**: Modules 1 and 2

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_an_administrator_read_never_creates_a_scope` | M1 | an unknown tenant gives empty results and no directory; an unsafe one raises `ValueError` |
| `test_the_agents_own_search_still_registers_its_tenant` | M1 | the agent's search still creates the scope |
| `test_hidden_pages_do_not_use_up_the_result_limit` | M2 | six hidden pages that rank first do not push out a readable one |

### Integration Tests
| Test | Description |
|---|---|
| `test_a_forgotten_page_is_hidden_from_every_read` | before any drain, agent search and all three administrator reads leave the page out; another page stays; the count goes from 1 to 0 after the drain; finished and interrupted publications |
| `test_reads_fail_closed_when_forgotten_episodes_cannot_be_listed` | search returns nothing, administrator reads raise, `cycle_status` still answers |
| `test_drain_retries_a_failed_deletion_and_removes_pages_written_after_the_forget` (changed) | the page is hidden while its deletion fails |
| `test_drain_does_not_let_a_failing_tenant_starve_another` (changed) | same, for a tenant whose deletions keep failing |

### Validation Contract

tests:
- packages/ai-parrot/tests/memory/dream/test_brain_reads.py
- packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py
- packages/ai-parrot/tests/memory/dream/test_service.py
- packages/ai-parrot/tests/memory/dream/test_scope.py
- packages/ai-parrot/tests/memory/agent_memory/test_brain_contract.py
- packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py
- tests/memory/dream/test_brain.py
- tests/memory/dream/test_integration.py
- tests/memory/dream/test_unified_brain.py
markers: none

### Test Data / Fixtures
```python
# test_brain_reads.py has its own `service` fixture on SQLiteEpisodeBackend: the FAISS backend the other
# dream tests use cannot list forgotten episodes, so it would hide nothing.
```

---

## 5. Acceptance Criteria

- [ ] AC1. After an episode is marked `forgotten` and before any drain, `BrainService.search` and the
      `search`, `list_pages` and `read_page` administrator tools leave its page out, whether its
      publication finished or was interrupted. Other pages stay readable.
- [ ] AC2. This holds while the page's deletion keeps failing.
- [ ] AC3. When the forgotten episodes cannot be listed, `BrainService.search` returns `""` and the
      administrator `list_pages` and `read_page` raise.
- [ ] AC4. Hidden pages do not reduce the number of readable pages returned.
- [ ] AC5. `cycle_status` reports `pending_forgotten_pages` per tenant, `None` when it cannot be read; its
      other keys are unchanged.
- [ ] AC6. The administrator `search`, `list_pages` and `read_page` create no directory for an unknown
      tenant.
- [ ] AC7. `BrainService.search` still creates the scope of a new tenant.
- [ ] AC8. The wiki page states the new rules (`parrot sdd techwiki check`).
- [ ] Every pre-existing test of the Validation Contract passes; the only ones changed are the two drain
      tests named in §4, whose assertions pinned the gap.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] `ruff check` reports nothing new on the changed files.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.

### Verified Imports
```python
import sys                                             # stdlib; new in service.py
from collections.abc import Collection, Sequence       # brain.py:15 has Sequence
from parrot.memory.dream import BrainAdminToolkit, BrainService
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.store import EpisodicMemoryStore
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/memory/dream/scope.py
def scope_dir(brain_root: Path, tenant_id: str) -> Path: ...                            # line 39; raises ValueError
class BrainRegistry:                                                                    # line 55
    def get(self, tenant_id: str) -> BrainStore: ...                                    # line 69; creates the directory
    def known_tenants(self) -> list[str]: ...                                           # line 87

# packages/ai-parrot/src/parrot/memory/dream/brain.py
async def search(self, query: str, top_k: int = 5, max_tokens: int = 600) -> str: ...   # line 121; never raises
async def list_pages(self, category: str | None = None, limit: int = 100) -> list[dict[str, Any]]: ...  # line 152; never raises
async def get_page(self, page_id: str) -> dict[str, Any] | None: ...                    # line 164; never raises

# packages/ai-parrot/src/parrot/memory/dream/service.py
async def search(self, query: str, tenant_id: str, max_tokens: int = 600) -> str: ...   # line 158
def _derived_page_ids(episode: EpisodicMemory) -> list[str]: ...                        # line 175; staticmethod

# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def get_forgotten_derivations(self, namespace_filter: dict[str, Any], limit: int = 500) -> list[EpisodicMemory]: ...  # line 1504
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `pending_forgotten_pages` | `EpisodicMemoryStore.get_forgotten_derivations` | call | `service.py:257` |
| `BrainStore.search(exclude=…)` | wiki store `search_fts(query, limit=…)`, rows carry `concept_id` | call | `brain.py:141` |
| `BrainAdminToolkit` reads | `BrainService.list_pages`, `read_page` | call | `toolkit.py:55` |

### Does NOT Exist (Anti-Hallucination)
- ~~`BrainRegistry.find`~~, ~~`BrainService.pending_forgotten_pages`~~, ~~`BrainService.list_pages`~~,
  ~~`BrainService.read_page`~~ — this spec creates them
- ~~an `exclude` argument on the wiki store's `search_fts` or `list_pages`~~ — filter in `BrainStore`
- ~~`FAISSBackend.get_forgotten_derivations`~~ — only `SQLiteEpisodeBackend` has it
- ~~a caller of `forget_derived` outside tests~~

### Edit Sites (Blueprint Anchors)

Verified against: `fabca4b0f4`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/scope.py` | MODIFY | `    def known_tenants(self) -> list[str]:` | `scope.py:87` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `    async def run_now(self` | `service.py:170` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | `        return await self._service.search(query, tenant)` | `toolkit.py:46` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | `        return await self._service.registry.get(tenant).list_pages(category=category)` | `toolkit.py:55` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | `        return await self._service.registry.get(tenant).get_page(page_id)` | `toolkit.py:64` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_admin_toolkit.py` | MODIFY | `async def test_cycle_status_and_run_cycle(service: BrainService) -> None:` | `test_admin_toolkit.py:93` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `from collections.abc import Sequence` | `brain.py:15` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `        max_tokens: int = 600,` | `brain.py:125` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `            max_tokens: Token budget for the packed text.` | `brain.py:135` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `            results = await self._store.search_fts(query, limit=top_k)` | `brain.py:141` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `        if not results:` | `brain.py:146` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/brain.py` | MODIFY | `            return await self._store.list_pages(category=category, limit=limit)` | `brain.py:159` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `import re` | `service.py:13` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | `        """Return packed pages for one scope, or an empty string on any read failure."""` | `service.py:159` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | `        """Explicit tenant, else the request tenant (may be None)."""` | `toolkit.py:36` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | `        """Lease holder flag, known tenants and each tenant's cycle state."""` | `toolkit.py:68` | 1 |
| `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` | MODIFY | `                tenant_id: scheduler.read_state(tenant_id).model_dump(mode="json")` | `toolkit.py:75` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | `        assert "Cinder aurora" in await brain.search("cinder aurora", "test-tenant")` | `test_service.py:812` | 2 |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | `            assert await brain.drain_forgotten() == []` | `test_service.py:819` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | `        assert "Ember lattice" in await brain.search("ember lattice", "acme")` | `test_service.py:857` | 1 |
| `packages/ai-parrot/tests/memory/dream/test_brain_reads.py` | CREATE | — | — | — |
| `wiki/memory/agent-brain.md` | MODIFY | `# - brain_admin_cycle_status()  — lease held, known tenants, per-scope state` | `agent-brain.md:143` | 1 |
| `wiki/memory/agent-brain.md` | MODIFY | `### Forget Derived Pages` | `agent-brain.md:147` | 1 |
| `wiki/memory/agent-brain.md` | MODIFY | `` cannot be deleted it raises `RuntimeError` naming the ids left, after trying all the others. Call it `` | `agent-brain.md:158` | 1 |
| `wiki/memory/agent-brain.md` | MODIFY | `- a derived page stays readable until the next drain, a few minutes, and only while the agent runs;` | `agent-brain.md:198` | 1 |
| `wiki/memory/agent-brain.md` | MODIFY | `another backend logs one WARNING and its derived pages are not removed.` | `agent-brain.md:205` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Look the forgotten pages up before reading any page, never after.

### Known Risks / Gotchas
- **Do not switch `BrainService.search` to `find`.** It looks like the same clean-up as the administrator
  reads, but new tenants would never be registered. `test_the_agents_own_search_still_registers_its_tenant`
  pins it.
- **Do not cap the lookup.** With the drain's default limit of 500, page 501 would be readable.
- **Cost.** The lookup scans the tenant's episodes on every brain read: about 2 ms for 1,000 episodes,
  11 ms for 5,000 and 29 ms for 20,000 (measured on the SQLite backend). That is small next to the model
  call that follows. A partial index is the remedy if a tenant ever outgrows it.
- **Tests on `FAISSBackend` hide nothing.** New tests of this behaviour need the SQLite backend.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:e0c597936812521771004f6b547c926098b606c99c60087513871da0d928419e evaluation_digest=sha256:28b9d0ed9de5b8b4dcf519f87a2bb941669245a7f1b340d6709559a35069d069 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/577895274886/scratchpad/dev-clone/sdd/specs/dream-service-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: brain, dream-cycle, privacy
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "brain",
      "dream-cycle",
      "privacy"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/577895274886/scratchpad/dev-clone/sdd/specs/dream-service-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:28b9d0ed9de5b8b4dcf519f87a2bb941669245a7f1b340d6709559a35069d069",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:e0c597936812521771004f6b547c926098b606c99c60087513871da0d928419e",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Hide only the affected pages, or the whole tenant scope? — *Resolved here*: only the pages (§2).

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `—` · Status: skipped (ledger-sourced fix, no exploration doc)
> · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/memory/agent-brain.md` — update: "Administrator Tools", and the paragraphs on the drain, the
    episode backends and `forget_derived` in "Forget Derived Pages".
- **API modules** (informational — docstring completeness expectation):
  - `parrot.memory.dream`

---

## Worktree Strategy

- **Isolation**: one feature worktree (`feat-FEAT-1026-dream-service-tech-debt`).
- **Module graph**: M2 after M1, because it filters the two reads M1 adds. M3 after M1 and M2, because it
  documents their behaviour.
- **Shared files**: `packages/ai-parrot/src/parrot/memory/dream/service.py`, `packages/ai-parrot/src/parrot/memory/dream/toolkit.py` (M1, M2).
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | Jesus Lara | Initial spec from the three ledger issues; design prototyped against `fabca4b0f4` |
