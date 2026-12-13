---
type: feature
base_branch: dev
feature_id: FEAT-921
projects: [ai-parrot]
tags: [bots, memory, redis, ledger-fix]
discovered_from: issue:8c0bd89928bc
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: bots-base fixes — PandasAgent early-return persistence, Redis unset dimensions, FEAT-892 minor findings

**Feature ID**: FEAT-921
**Date**: 2026-12-01
**Author**: Jesus Lara (via /sdd-fix, Claude Code)
**Status**: approved
**Target version**: next ai-parrot patch

---

## 1. Motivation & Business Requirements

### Problem Statement

`/sdd-fix` group `fixgroup:9e05eea07395` (`bots-base-fixes`). Two of its six issues already shipped in FEAT-910
(`issue:3123716b379b` in `ba75132f58`, `issue:710be8fd7cda` in `5b7d1120a0`) and are closed by evidence outside this
spec. The four left, each re-verified on `origin/dev` `ddc42a6841` (2026-12-01):

1. `issue:8c0bd89928bc` (minor bug) — `PandasAgent.ask` (`bots/data.py`) has five early returns that bypass the
   formatter: infographic A2UI (`:2190`), infographic HTML (`:2213`), interactive A2UI (`:2226`), interactive HTML
   (`:2238`) and inline A2UI emit (`:2253`). Each returns `await self._guard_answer(response, data_response)` and skips
   the finalization tail at `:2396-2467` (`answer_memory.store_interaction`, `_persist_finalized_turn`,
   `_complete_agent_memory`, `_on_post_ask`). Those turns are never written to conversation memory, never published to
   the turn bus, never recorded in AnswerMemory. FEAT-892 TASK-5673 (agent-memory lifecycle, done) did not absorb it:
   its single finalization covers only the formatter path.
2. `issue:d55f57be4ae6` (minor bug) — `test_single_writer_only_save_conversation_turn_persists`
   (`tests/tools/working_memory/task_memory/test_bot_task_context.py:330`) AST-scans `bots/base.py` for a direct
   `save_conversation_turn` call. Since FEAT-886 `base.py` persists through `AbstractBot._persist_finalized_turn` /
   `_persist_turn_unit` (`abstract.py:2853`, `:2907`), which reach `save_conversation_turn` via
   `_save_or_snapshot_turn` (`abstract.py:2844`). The invariant holds; the test fails on dev (reproduced 2026-12-01).
3. `issue:ccf7419d7d6c` (minor tech debt) — `RedisVectorBackend` stores an unset dimension as an empty TAG; the index
   created in `configure()` (`memory/episodic/backends/redis_vector.py:249-302`) has no `INDEXEMPTY`, so
   `_matches_unset_dimension` (`:66`) makes `search_similar`, `get_recent` and `count` return nothing for a filter with
   a `None` value. Agent-level recall (user and session unset) and anonymous-session recall are empty on Redis only.
   Verified live against Redis 8.12 (RediSearch 8.12.01): on the legacy schema `@user_id:{""}` fails with
   `SEARCH_SYNTAX Use INDEXEMPTY ...`; after `FT.DROPINDEX` (documents kept) and `FT.CREATE ... user_id TAG INDEXEMPTY`,
   the same query returns the empty-valued document and `FT.INFO` lists the `INDEXEMPTY` flag on the attribute.
4. `issue:f36630fccd91` (minor tech debt) — five FEAT-892 review findings, all still present on dev:
   - (d) `RedisVectorBackend.store` (`redis_vector.py:359-365`) is `HSETNX episode_id` then `HSET` of the rest. A
     failure in between leaves a stub hash that every later write skips: the episode is lost for good.
   - (f) `import_feedback` (`memory/dynamics/feedback.py:101`) uses `datetime.fromisoformat(recorded_at)` as is; the
     SQLite backend orders `created_at` as ISO text (`backends/sqlite.py:363`, `:821`), so naive or mixed-offset
     timestamps mis-order.
   - (h) `CoderFeedbackStore.context()` (`knowledge/wiki/ledger/coder_feedback.py:184`) warns on every call, because the
     engine always passes `policy.max_age_days` (`flows/dev_loop/sdd_coder/engine.py:2774-2776`); the
     `FeedbackConfig.model_post_init` warning (`flows/dev_loop/sdd_coder/models.py:243-249`, `stacklevel=2`) points into
     pydantic internals.
   - (i) `BaseBot._complete_agent_memory` (`bots/base.py:209`) awaits `flush_tool_events()` and `complete_memory()`
     unshielded after the shielded turn save: a cancel between them leaves a persisted turn without its episode.
   - (j) `memory/dynamics/feedback.py` reads private members: `CoderFeedbackStore._read` (`:69`),
     `EpisodicMemoryStore._backend` (`:71`) and `EpisodicMemoryStore._invalidate_scope_cache` (`:143`).

### Goals
- Every `PandasAgent.ask` return path persists the turn exactly once, with the same guarded text the caller gets.
- The single-writer test checks the invariant as it is today: `base.py` never writes history itself and reaches it
  only through `save_conversation_turn` or the `_persist_*` helpers, which reach `save_conversation_turn`.
- On RediSearch ≥ 2.10, a `None` namespace value matches unset dimensions before KNN/LIMIT. Existing legacy indexes
  are migrated once. Older servers keep today's fail-closed behaviour.
- `RedisVectorBackend.store` is atomic and repairs a stub hash.
- Feedback timestamps import as UTC; the deprecation warnings fire only on explicit use and point at the caller;
  `import_feedback` uses public accessors; agent-memory completion survives a cancelled caller.

### Non-Goals (explicitly out of scope)
- `issue:3123716b379b` and `issue:710be8fd7cda` (shipped in FEAT-910, closed separately).
- `memory/dream/runner.py:252` (also reads `_backend`; not part of finding (j)).
- The `MODULE LIST` parsing in `RedisVectorBackend.configure()` beyond reading the search module version.
- Any change to the PgVector, FAISS or SQLite episodic backends.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:edcc908bfbd38c15647aef739d1e83202cc84f191103bef10da11181b832d7c8 evaluation_digest=sha256:1761d8ca98e3789e487bb4d27085f4e8231d24066c556793d06d38ce5cc739c3 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — PandasAgent finalization (data.py, base.py).** Extract the tail of `PandasAgent.ask` (`:2396-2465`) into one
private coroutine `PandasAgent._finalize_answered_turn(...) -> AIMessage`. It runs `_guard_answer`, then
`answer_memory.store_interaction`, `_stored_turn_text` + `_persist_finalized_turn` + `_complete_agent_memory` (same
try/except and ERROR log as today), and schedules `_on_post_ask`. It returns the guarded response. The main path calls it
after its markdown repair. The five early returns call it instead of `self._guard_answer(...)`. The persisted text is
`response.response or response.content` after the guard: the explanation for infographic/interactive HTML (the HTML
stays in `output`), the A2UI placeholder or explanation for A2UI lanes, never the HTML.
`BaseBot._complete_agent_memory` moves its body into `_complete_agent_memory_unit` and awaits it through
`asyncio.shield(asyncio.ensure_future(...))` with a done-callback that logs a failure (ids only), the same pattern as
`AbstractBot._persist_turn_unit`.

**M2 — single-writer test.** The test scans `base.py` and `abstract.py`. In `base.py`: no `add_turn` / `_store_turn`
call, and at least one of `save_conversation_turn`, `_persist_finalized_turn`, `_persist_turn_unit`. In `abstract.py`:
every `add_turn` / `_store_turn` call is inside `save_conversation_turn`, and `_save_or_snapshot_turn` calls
`save_conversation_turn`. The observer-seam purity check is unchanged.

**M3 — RedisVectorBackend.** `configure()` creates the index with `INDEXEMPTY` on the optional dimensions
(`model_id`, `user_id`, `session_id`, `room_id`, `crew_id`). On "index already exists" it reads `FT.INFO`; when an
optional dimension lacks `INDEXEMPTY` and the search module version is ≥ 21000 (2.10.0), it runs `FT.DROPINDEX`
(no `DD`: hashes are kept) and re-creates the index. RediSearch re-indexes the existing `ep:` hashes in the background.
A server that rejects `INDEXEMPTY` gets the legacy schema. The instance flag `_indexes_empty` records the outcome, and
defaults to `False` before `configure()`. Query building moves into one helper: a `None` value becomes `@field:{""}`
when `_indexes_empty`, otherwise the method fails closed as today. `store()` becomes one `EVAL` of a Lua script: when
the hash already has `created_at`, return 0 (write-once). Otherwise `HSET` every field (a stub missing `created_at` is
overwritten) and return 1.

**M4 — feedback hygiene.** `import_feedback` normalizes `recorded_at` to aware UTC (a naive value is taken as UTC) before
building the episode. The raw string stays in `metadata["recorded_at"]`. `CoderFeedbackStore.context(...,
max_age_days: int | None = None)` warns only when `max_age_days` is not `None` and filters with 90 days when it is. The
engine passes `policy.max_age_days` only when `"max_age_days" in policy.model_fields_set`, otherwise `None`.
`FeedbackConfig.model_post_init` computes its `stacklevel` by skipping pydantic frames, so the warning names the caller
(Python 3.11-compatible; no `skip_file_prefixes`). Public accessors: `CoderFeedbackStore.read_records()`,
`EpisodicMemoryStore.backend` (read-only property) and `EpisodicMemoryStore.invalidate_scope_cache()`. The private
names stay, delegating, for other callers.

### Component Diagram
```
PandasAgent.ask ─ early returns (5) ─┐
                └ formatter path ────┴─> _finalize_answered_turn ─> _guard_answer ─> answer_memory
                                                                   └> _persist_finalized_turn ─> save_conversation_turn
                                                                   └> _complete_agent_memory ─shield─> _complete_agent_memory_unit
RedisVectorBackend.configure ─> FT.CREATE (INDEXEMPTY) | FT.INFO → FT.DROPINDEX + FT.CREATE | legacy
RedisVectorBackend.{search_similar,get_recent,count} ─> _namespace_clauses (None → @f:{""} | fail closed)
import_feedback ─> read_records / backend / invalidate_scope_cache (public)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `PandasAgent.ask` (`bots/data.py:1481`) | modifies | five early returns + tail call one helper |
| `BaseBot._complete_agent_memory` (`bots/base.py:209`) | modifies | shielded unit; callers unchanged (`:1010`, `:1950`, `:2519`, `data.py:2438`) |
| `RedisVectorBackend` (`memory/episodic/backends/redis_vector.py:171`) | modifies | schema, migration, query clauses, atomic store |
| `import_feedback` (`memory/dynamics/feedback.py:43`) | modifies | UTC timestamps, public accessors |
| `CoderFeedbackStore.context` (`knowledge/wiki/ledger/coder_feedback.py:175`) | modifies | optional `max_age_days` |
| `FeedbackConfig` (`flows/dev_loop/sdd_coder/models.py:225`) | modifies | warning stacklevel |
| `SddCoderEngine` feedback retrieval (`flows/dev_loop/sdd_coder/engine.py:2774`) | modifies | passes `None` unless explicit |
| `EpisodicMemoryStore` (`memory/episodic/store.py:138`) | extends | `backend` property, `invalidate_scope_cache()` |

### Data Models
None new. The Redis index schema gains `INDEXEMPTY` on five TAG fields.

### New Public Interfaces
```python
class CoderFeedbackStore:
    def read_records(self) -> list[tuple[str, CoderFeedback]]: ...
    async def context(self, backend: str, model: str, files: list[str], max_tokens: int = 1800,
                      max_age_days: int | None = None) -> str: ...

class EpisodicMemoryStore:
    @property
    def backend(self) -> AbstractEpisodeBackend: ...
    async def invalidate_scope_cache(self, namespace: MemoryNamespace) -> None: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1+M2: PandasAgent finalization + single-writer test | no | — | touches the persistence order of a full `ask()` override |
| M3: RedisVectorBackend | no | — | schema migration needs a live RediSearch check |
| M4: feedback hygiene | yes | signatures fixed in §2 | — |

### Module 1: PandasAgent finalization (TASK 1)
- **Path**: `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot/src/parrot/bots/base.py`
- **Responsibility**: one finalization for every `ask()` return; shielded agent-memory completion.

### Module 2: single-writer test (TASK 1)
- **Path**: `packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py`

### Module 3: RedisVectorBackend (TASK 2)
- **Path**: `packages/ai-parrot/src/parrot/memory/episodic/backends/redis_vector.py`

### Module 4: feedback hygiene (TASK 3)
- **Path**: `memory/dynamics/feedback.py`, `knowledge/wiki/ledger/coder_feedback.py`,
  `flows/dev_loop/sdd_coder/models.py`, `flows/dev_loop/sdd_coder/engine.py`, `memory/episodic/store.py`

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_pandasagent_early_return_persist.py` (new) | M1 | each of the five early returns stores one turn (memory + bus + AnswerMemory) with the guarded explanation, not the HTML |
| `test_lifecycle.py` (extended) | M1 | a caller cancelled during `complete_memory` still completes the episode |
| `test_finalize_persist_turn.py`, `test_pandasagent_output_guardrails.py` | M1 | regression: formatter path unchanged |
| `test_bot_task_context.py::test_single_writer_only_save_conversation_turn_persists` | M2 | passes on the FEAT-886 layout |
| `test_redis_vector.py` (extended) | M3 | atomic `EVAL` store; configure → create / migrate / legacy fallback; `@f:{""}` clause when `_indexes_empty` |
| `test_backend_scope.py` (updated) | M3 | fail-closed without `INDEXEMPTY`; write-once through `EVAL`; skipped live placeholder removed |
| `test_redis_vector_live.py` (new) | M3 | against `PARROT_TEST_REDIS_STACK_URL` (skips without it): legacy index migrated, unset-dimension recall, stub repair |
| `tests/memory/dynamics/test_feedback.py` (extended) | M4 | UTC import order; no warning by default; warning names the caller; public accessors |
| `tests/flows/dev_loop/sdd_coder/test_feedback.py` (extended) | M4 | the engine passes `max_age_days=None` unless explicitly configured |

### Integration Tests
| Test | Description |
|---|---|
| `test_redis_vector_live.py` | live Redis 8 (RediSearch ≥ 2.10) evidence for M3 |

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/bots/test_pandasagent_early_return_persist.py
- packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py
- packages/ai-parrot/tests/unit/bots/test_pandasagent_output_guardrails.py
- packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py
- packages/ai-parrot/tests/tools/working_memory/task_memory/test_bot_task_context.py
- packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector.py
- packages/ai-parrot/tests/memory/episodic/backends/test_redis_vector_live.py
- packages/ai-parrot/tests/memory/dynamics/test_backend_scope.py
- packages/ai-parrot/tests/memory/dynamics/test_feedback.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py
markers: none

### Test Data / Fixtures
`test_finalize_persist_turn._pandas` / `_PandasClient` (stub client, in-memory conversation, recording publisher).
Live Redis: a throwaway `redis:8` container, URL in `PARROT_TEST_REDIS_STACK_URL`.

---

## 5. Acceptance Criteria

- [ ] All Validation Contract files pass from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `test_redis_vector_live.py` passes against Redis 8 with `PARROT_TEST_REDIS_STACK_URL` set (recorded in the
      Completion Note), and skips cleanly without it.
- [ ] No early return of `PandasAgent.ask` returns before the turn is persisted; the persisted text is the guarded
      explanation/placeholder, never the infographic/interactive HTML.
- [ ] `ruff check` passes on every changed file.

---

## 6. Codebase Contract

Verified against: `ddc42a6841` (origin/dev, 2026-12-01).

### Verified Imports
```python
from parrot.bots.data import PandasAgent, PandasAgentResponse          # tests/unit/bots/test_pandasagent_output_guardrails.py:14
from parrot.memory.episodic.backends.redis_vector import RedisVectorBackend, _episode_to_hash, _hash_to_episode  # test_backend_scope.py:16
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore   # memory/dynamics/feedback.py:11
from parrot.memory.episodic.store import EpisodicMemoryStore                 # memory/dynamics/feedback.py:19
from parrot.memory.agent_memory.attribution import flush_tool_events         # bots/base.py:33 (imported there)
```

### Existing Class Signatures
```python
# bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):                     # :417
    async def ask(self, question, session_id=None, user_id=None, use_conversation_history=True, memory=None,
                  ctx=None, structured_output=None, output_mode=None, format_kwargs=None,
                  return_structured=True, use_tools=True, **kwargs) -> AIMessage:   # :1481
# bots/base.py
class BaseBot(AbstractBot):
    async def _complete_agent_memory(self, *, scope: MemoryRequestScope, question: str,
                                     response_text: Optional[str]) -> None:   # :209
# bots/abstract.py
    async def _persist_finalized_turn(self, response, *, question, user_id, session_id, turn_id, use_history,
                                      context_used=None, compaction=None, output_mode=None, started=None,
                                      assistant_text=None)               # :2853
    async def _persist_turn_unit(self, user_id, session_id, turn, *, use_history, compaction=None,
                                 presentation=None)                      # :2907
    async def _stored_turn_text(self, response, plain, method="persist") -> Optional[str]   # :3543
# memory/episodic/backends/redis_vector.py
def _matches_unset_dimension(namespace_filter: dict[str, Any]) -> bool   # :66
class RedisVectorBackend:                                                 # :171
    async def configure(self) -> None                                     # :213
    async def _ensure_model_index_field(self) -> None                     # :312
    async def store(self, episode: EpisodicMemory) -> str                 # :343
    async def count(self, namespace_filter: dict[str, Any]) -> int        # :691
# knowledge/wiki/ledger/coder_feedback.py
class CoderFeedbackStore:
    def _read(self) -> list[tuple[str, CoderFeedback]]                    # :143
    async def context(self, backend, model, files, max_tokens=1800, max_age_days=90) -> str   # :175
# memory/episodic/store.py
class EpisodicMemoryStore:                                                # :138
    async def _invalidate_scope_cache(self, namespace: MemoryNamespace) -> None   # :338
```

### Does NOT Exist (Anti-Hallucination)
- ~~`PandasAgent._finalize_answered_turn`~~, ~~`BaseBot._complete_agent_memory_unit`~~ — created by TASK 1.
- ~~`RedisVectorBackend._indexes_empty`~~, ~~`_namespace_clauses`~~ — created by TASK 2.
- ~~`CoderFeedbackStore.read_records`~~, ~~`EpisodicMemoryStore.backend`~~, ~~`EpisodicMemoryStore.invalidate_scope_cache`~~ — created by TASK 3.
- ~~a fakeredis dependency~~ — not installed; fakes are hand-written in the tests.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Shielded unit + done-callback logging: `AbstractBot._persist_turn_unit` (`abstract.py:2907-2941`).
- Logs carry ids and exception type names only, never payloads.

### Known Risks / Gotchas
- Migration drops and re-creates the index on the first `configure()` of a new process. Until RediSearch finishes the
  background re-index, queries may return partial results. Concurrent `configure()` calls: ignore an "Unknown index"
  error from the drop, and treat "already exists" from the re-create as success (then read `FT.INFO` again).
- Redis 8 returns `MODULE LIST` rows as dicts, Redis Stack 7 as flat lists; the version reader accepts both.
- In a worktree run pytest with `PYTHONPATH=packages/ai-parrot/src`.

### External Dependencies
None new. Live check only: Docker image `redis:8`.

---

## Consequences

<!-- decision-audit: input_digest=sha256:edcc908bfbd38c15647aef739d1e83202cc84f191103bef10da11181b832d7c8 evaluation_digest=sha256:1761d8ca98e3789e487bb4d27085f4e8231d24066c556793d06d38ce5cc739c3 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/432c5dff-096a-481c-b277-79dd00c875a9/scratchpad/clone-bots-base-fixes/sdd/specs/bots-base-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: ledger-fix, redis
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
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "ledger-fix",
      "redis"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/432c5dff-096a-481c-b277-79dd00c875a9/scratchpad/clone-bots-base-fixes/sdd/specs/bots-base-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:1761d8ca98e3789e487bb4d27085f4e8231d24066c556793d06d38ce5cc739c3",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:edcc908bfbd38c15647aef739d1e83202cc84f191103bef10da11181b832d7c8",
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
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Reuse a parent spec? — *Resolved (/sdd-fix)*: no. FEAT-892, FEAT-893, FEAT-895 and FEAT-910 are completed;
  a new feature is minted.
- [x] Q2. Old RediSearch (< 2.10) servers? — *Resolved*: keep the legacy schema and the fail-closed behaviour; never
  drop an index the server cannot re-create with `INDEXEMPTY`.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from ledger issues)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none`. TASK 2 corrects the one stale sentence in `wiki/memory/agent-memory.md:258`, which says the
  Redis backend returns no agent-level episodes.

---

## Worktree Strategy

One feature worktree `feat-FEAT-921-bots-base-fixes` off `origin/dev`, three sequential tasks.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara | Created by /sdd-fix from `fixgroup:9e05eea07395` (issues 8c0bd89928bc, d55f57be4ae6, ccf7419d7d6c, f36630fccd91) |
