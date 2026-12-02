---
type: feature
base_branch: dev
projects: [core]
tags: [memory, episodic-memory, memory-dynamics]
docs:
  policy: none
---

# Feature Specification: Episodic Cache and Redacted-Review Fixes

**Feature ID**: FEAT-930
**Date**: 2026-12-01
**Author**: Claude (`/sdd-fix fixgroup:abd2108c03f3`)
**Status**: approved

---

## 1. Motivation & Business Requirements

### Problem Statement

Resolve the three ledger issues of planner group `fixgroup:abd2108c03f3` (slug `episodic-cache-fixes`). Two came from the
review of brief HOTFIX-80222ad2ca22 (PR #2200, merged), the third from the external review of TASK-5708:

1. **`issue:48cced521c2d`** (bug, major) — `EpisodicMemoryStore.get_failure_warnings` treats any non-`None`
   `EpisodeRedisCache.get_failures` answer as complete. The cache stores an episode only under the exact namespace it was
   recorded with (`EpisodeRedisCache._scope_prefix` encodes the session), while the backend filter of a session-unset
   namespace also matches every session-scoped episode. A user-level namespace therefore reads only the sessionless key:
   one sessionless failure hides all of the user's session-scoped failures and the backend is never read.
   HOTFIX-80222ad2ca22-2 routes `UnifiedMemoryManager.get_context_for_query` warnings onto exactly that user-level,
   session-unset namespace, so "the requesting user's failures across sessions" does not hold for hosts that wire a cache.
2. **`issue:c7ba5f8de8ab`** (bug, major) — since HOTFIX-80222ad2ca22-1 the manager records tool episodes with
   `redact_text=True`, so their `error_message` is a label such as `"tool error (validation)"`. `EpisodicMemoryStore.review`
   grades with `select_grade(..., memory_error_signature=episode.error_message or episode.error_type)`, which returns AGAIN
   only when that equals `signal.error_signature`, and `build_tool_signal` still derives the signature from the raw
   `result.error` / `exception_message`. A repeated failure of a cited redacted episode now earns no AGAIN review
   (returned errors and message-less raises used to match).
3. **`issue:8daa67f90657`** (vulnerability, minor) — `EpisodeRedisCache._scope_prefix` (via `MemoryNamespace.redis_prefix`)
   joins identifiers with `:` without escaping: namespace `(user="alice", session="s1")` and namespace
   `(user="alice:session:s1")` share one key prefix, so the second can read the first's cached failures and recent episodes
   through `get_failure_warnings` / `get_recent`, which trust the cache. Reachable only with a Redis cache wired (the
   `AgentMemoryMixin` factory builds none) and identifiers containing `:`.

### Goals

- A session-unset namespace never answers failure warnings from the exact-key cache; it reads the backend, so a user-level
  read returns the user's failures from every session (`issue:48cced521c2d`).
- A cited, text-redacted tool episode earns AGAIN when the same failure recurs, with no raw tool text stored on the episode
  or in the persisted review record (`issue:c7ba5f8de8ab`).
- Every Redis cache key is injective over the namespace dimensions and the episode id, so no chosen identifier can make two
  scopes share a key (`issue:8daa67f90657`).

### Non-Goals (explicitly out of scope)

- Changing `MemoryNamespace.redis_prefix`: after this feature the cache no longer reads it and nothing else in the
  repository builds keys from it; it stays as a public model property.
- Making the cache complete for other read shapes. `_get_scoped_recent` is already sound (both callers pass
  `limit=count`, and an exact-key answer is accepted only when it is as large as the whole broad scope).
- Changing `select_grade`, `ReviewSignal`, the review payload, or the AGAIN rule for non-redacted episodes.
- Back-filling digests onto redacted episodes recorded before this feature (they keep earning no AGAIN; hours of data).
- Migrating old-format cache keys: they expire by TTL (default one hour) and are never read again.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:53f49d112a491ceb0bc41a99cfa18c9135f94e6428202e32a2f4a310b09be918 evaluation_digest=sha256:fe06974edc41220486af67e167f87c14d86f0ef57b89aed0daeb95289cdd6897 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Three independent defects in `parrot.memory.episodic` and its runtime caller, fixed at the narrowest point each:

1. **Injective cache keys** (`episodic/cache.py`). `_scope_prefix` stops reading `MemoryNamespace.redis_prefix` and encodes
   every *set* dimension as a tagged segment `<tag>=<value>` with the value percent-encoded by
   `urllib.parse.quote(value, safe="")` — so a value contains neither `:` nor `=`. Tags in fixed order: `t` tenant,
   `a` agent, `m` model, `u` user, `r` room, `s` session, `c` crew; an unset dimension contributes no segment. The prefix
   starts with a schema segment `v2` so pre-fix keys are never read. `_episode_key` percent-encodes the episode id the same
   way. With every scope segment containing `=` and the escaped episode id containing neither `=` nor `:`, the key parses
   back uniquely, so distinct `(namespace, episode_id)` pairs never share a key.
2. **Cache trust for failure warnings** (`episodic/store.py`). `get_failure_warnings` consults
   `self._cache.get_failures(...)` only when `namespace.session_id is not None`. A session-unset namespace (user-level,
   agent-level) goes straight to `_read_matching(..., failures_only=True)` / the full-scope backend read. A session-bound
   namespace keeps the cache, because its backend filter only matches episodes of that session, which the manager records
   under the full request namespace (`_namespace_for_scope`). Write paths are unchanged.
3. **Redacted-episode review signature** (`agent_memory/attribution.py`, `episodic/store.py`, `unified/manager.py`).
   - `attribution.py` gains `tool_error_signature(attempt) -> str | None`: the normalized failure signature
     `build_tool_signal` puts on the signal (raised → exception message, else class, else `"exception"`; cancelled → `None`;
     explicit `ToolResult` failure → error, else status, else `"failed"`; anything else → `None`). `build_tool_signal`
     delegates to it, so both sides share one derivation and behavior is unchanged.
   - `EpisodicMemoryStore.record_tool_episode` gains keyword-only `error_signature: str | None = None`. When `redact_text`
     is true and a signature is given, it stores `metadata["error_signature_digest"] = _error_signature_digest(signature)`:
     SHA-256 hex of a domain tag plus the signature normalized exactly as `ReviewSignal` normalizes it. Raw text is never
     stored.
   - `UnifiedMemoryManager._record_tool_episode` passes `error_signature=tool_error_signature(attempt)`.
   - `EpisodicMemoryStore.review` selects the grade against `_grading_signature(episode, signal)`: for an episode whose
     `metadata["text_redacted"]` is true, `signal.error_signature` when its digest equals the stored digest
     (`hmac.compare_digest`), else `None` (the redacted label is never compared, so a coincidental label match cannot earn
     AGAIN); for any other episode, `episode.error_message or episode.error_type`, as today. The persisted
     `memory_error_signature` stays `episode.error_message or episode.error_type`, so a redacted episode's review record
     holds the redacted label, never the raw signature.

**Decision — digest, not a coarse label.** The reviewer offered deriving both sides from exception class + error type. That
would make any two `ValueError`s "the same failure" and needs the class on the signal, which raised-with-message signals do
not carry. A digest keeps the existing exact-signature AGAIN semantics for redacted episodes and stores no readable text.
It is unkeyed: a reader of the episode's metadata could confirm a guessed error string, but the digest is never rendered
into prompts or warnings.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `EpisodeRedisCache._key` / `_episode_key` / `_scope_prefix` | modifies | key format `v2`; old keys expire by TTL |
| `EpisodicMemoryStore.get_failure_warnings` | modifies | cache only for session-bound namespaces |
| `EpisodicMemoryStore.record_tool_episode` | extends | new keyword-only `error_signature` |
| `EpisodicMemoryStore.review` | modifies | grading signature for redacted episodes |
| `build_tool_signal` | refactors | delegates to new `tool_error_signature` |
| `UnifiedMemoryManager._record_tool_episode` | modifies | passes `error_signature` |
| `wiki/memory/memory-dynamics.md` | docs | Review Protocol + persisted record notes for redacted episodes |

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Injective cache keys | no | — | Implemented directly in the `/sdd-fix` SDD lane |
| M2: Failure-warning cache trust | no | — | Implemented directly in the `/sdd-fix` SDD lane |
| M3: Redacted review signature | no | — | Implemented directly in the `/sdd-fix` SDD lane |

### Module 1: Injective cache keys (`issue:8daa67f90657`)

- **Path**: `packages/ai-parrot/src/parrot/memory/episodic/cache.py`
- **Responsibility**: build Redis keys that are injective over namespace dimensions and episode id.
- **Depends on**: `MemoryNamespace` fields only.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/episodic/cache.py
  from urllib.parse import quote

  _KEY_SCHEMA = "v2"

  class EpisodeRedisCache:
      def _episode_key(self, namespace: MemoryNamespace, episode_id: str) -> str:
          """Build a version-aware Redis key for a single episode, escaping the episode id."""

      @staticmethod
      def _scope_prefix(namespace: MemoryNamespace) -> str:
          """Encode every set namespace dimension as an escaped, tagged key segment."""
  ```

### Module 2: Failure-warning cache trust (`issue:48cced521c2d`)

- **Path**: `packages/ai-parrot/src/parrot/memory/episodic/store.py`
- **Responsibility**: `get_failure_warnings` reads the cache only for a session-bound namespace.
- **Depends on**: nothing new.
- **Interface Skeleton**: no signature change; the cache branch condition becomes
  `self._cache is not None and namespace.session_id is not None`.

### Module 3: Redacted review signature (`issue:c7ba5f8de8ab`)

- **Paths**: `packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py`,
  `packages/ai-parrot/src/parrot/memory/episodic/store.py`, `packages/ai-parrot/src/parrot/memory/unified/manager.py`,
  `wiki/memory/memory-dynamics.md`
- **Responsibility**: let a cited redacted tool episode earn AGAIN on a recurring failure without storing raw text.
- **Depends on**: Module 2 (same file `store.py`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py
  def tool_error_signature(attempt: ToolAttempt) -> str | None:
      """Return the normalized failure signature a runtime review signal carries for this attempt."""

  # packages/ai-parrot/src/parrot/memory/episodic/store.py
  def _error_signature_digest(signature: str) -> str:
      """Return the domain-tagged SHA-256 hex digest of a normalized error signature."""

  class EpisodicMemoryStore:
      async def record_tool_episode(
          self,
          namespace: MemoryNamespace,
          tool_name: str,
          tool_args: dict[str, Any],
          tool_result: Any,
          user_query: str | None = None,
          episode_id: str | None = None,
          *,
          redact_text: bool = False,
          error_class: str | None = None,
          error_signature: str | None = None,
      ) -> EpisodicMemory: ...

      @staticmethod
      def _grading_signature(episode: EpisodicMemory, signal: ReviewSignal) -> str | None:
          """Return the memory signature a review grades against; never raw text of a redacted episode."""
  ```

---

## 4. Test Specification

### Unit & Integration Tests

| Test | Module | Description |
|---|---|---|
| `test_cache_keys_are_injective_across_delimiters` | M1 | `(user="alice", session="s1")` vs `(user="alice:session:s1")`, room/user and episode-id splits produce distinct keys |
| `test_forged_identifier_cannot_read_cached_failures` | M1 | a failure cached for the owner is invisible to `get_failures` / `get_recent` of the forged namespace |
| `test_cache_full_scope_and_invalidation` (existing) | M1 | still passes with the new key format |
| `test_user_level_warnings_include_session_failures_with_cache` | M2 | with a cache, a user-level read returns a session-scoped failure next to a sessionless one |
| `test_session_bound_warnings_still_read_the_cache` | M2 | a session-bound read is served from the cache (backend not consulted) |
| `test_store_tool_episode_redaction_stores_signature_digest` | M3 | redacted episode stores `error_signature_digest`, no raw text; non-redacted stores none |
| `test_redacted_tool_episode_earns_again_on_repeat_failure` | M3 | manager-recorded redacted episode, cited, same failure again → one AGAIN review whose record holds the redacted label |
| `test_redacted_tool_episode_different_failure_selects_no_grade` | M3 | a different failure text earns no review |
| `test_structural_recovery_and_citation_channel` (existing) | M3 | `build_tool_signal` behavior unchanged |

### Validation Contract

tests:
  - packages/ai-parrot/tests/memory/dynamics/test_recall.py
  - packages/ai-parrot/tests/test_episodic_memory.py
  - packages/ai-parrot/tests/memory/dynamics/test_attribution.py
  - packages/ai-parrot/tests/memory/dynamics/test_store_reviews.py
  - packages/ai-parrot/tests/memory/unified/test_manager_real_store.py
markers:

### Test Data / Fixtures

- `test_recall.py`: the in-file `_Redis` fake and `_namespace()` / `_episode()` helpers.
- `test_episodic_memory.py`: `episodic_store_with_cache`, `redis_cache`, `mock_redis` fixtures (FAISS + `MockRedis`).
- `test_attribution.py`: `_scope()`, `_namespace()`, `_candidate()` helpers and the `ToolManager._observed` capture flow.

---

## 5. Acceptance Criteria

- [ ] No two distinct `(namespace, episode_id)` pairs produce the same `EpisodeRedisCache` key; the forged namespace of
      `issue:8daa67f90657` reads `None` from `get_failures` and `get_recent`.
- [ ] With a Redis cache, `get_failure_warnings` on a session-unset namespace includes the user's session-scoped failures;
      a session-bound namespace is still answered from the cache.
- [ ] A manager-recorded, cited, text-redacted tool episode earns exactly one AGAIN review when the same failure recurs; a
      different failure earns none; neither the episode nor the review record contains the raw error text.
- [ ] `build_tool_signal` output is unchanged for every existing test case.
- [ ] `wiki/memory/memory-dynamics.md` describes the redacted-episode AGAIN rule and what its review record persists.
- [ ] Every Validation Contract test file passes; `ruff check` and `black --check` are clean on the modified files.

---

## 6. Codebase Contract

Verified against `69f2107b65` (code identical to `da0deb86aa`).

### Verified Imports

```python
from parrot.memory.episodic.cache import EpisodeRedisCache  # verified: packages/ai-parrot/src/parrot/memory/episodic/cache.py:27
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace  # verified: episodic/models.py:214
from parrot.memory.episodic.store import EpisodicMemoryStore  # verified: episodic/store.py
from parrot.memory.agent_memory.attribution import ToolAttempt, build_tool_signal  # verified: agent_memory/attribution.py:24,198
from parrot.memory.dynamics.grade import select_grade  # verified: dynamics/grade.py:28 (imported by store.py:19)
from parrot.memory.dynamics.models import ReviewSignal  # verified: dynamics/models.py:324
from parrot.tools.abstract import ToolResult  # verified: imported by attribution.py:15
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/memory/episodic/cache.py
_EPISODE_VERSION = "v1"  # line 24
class EpisodeRedisCache:  # line 27
    def _key(self, namespace: MemoryNamespace, suffix: str = "") -> str:  # line 53
    def _episode_key(self, namespace: MemoryNamespace, episode_id: str) -> str:  # line 57
    @staticmethod
    def _scope_prefix(namespace: MemoryNamespace) -> str:  # line 62 — reads namespace.redis_prefix
    async def get_failures(self, namespace: MemoryNamespace, limit: int = 5) -> list[EpisodicMemory] | None:  # line 133

# packages/ai-parrot/src/parrot/memory/episodic/models.py
class MemoryNamespace(BaseModel):  # line 214 — tenant_id, agent_id, model_id, user_id, session_id, room_id, crew_id
    def build_filter(self, *, null_dimensions: Collection[str] = ()) -> dict[str, Any]:  # line 239
    @property
    def redis_prefix(self) -> str:  # line 292 — only consumer: cache.py:64

# packages/ai-parrot/src/parrot/memory/episodic/store.py
_KNOWN_ERROR_TYPES = {...}  # line 60
async def review(self, memory_ids, signal, *, namespace, exposure_id) -> list[ReviewReceipt]:  # line 610
    # select_grade(... memory_error_signature=episode.error_message or episode.error_type ...)  line 671
    # _apply_review_with_current_revision(... memory_error_signature=episode.error_message or episode.error_type ...)  line 708
async def record_tool_episode(self, namespace, tool_name, tool_args, tool_result, user_query=None, episode_id=None,
                              *, redact_text: bool = False, error_class: str | None = None) -> EpisodicMemory:  # line 881
async def get_failure_warnings(self, namespace, current_query=None, max_warnings=5) -> str:  # line 1148

# packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py
class ToolAttempt:  # line 24 — terminal: Literal["returned", "raised", "cancelled"]
def build_tool_signal(attempt: ToolAttempt, *, scope: MemoryRequestScope, evidence_ref: str) -> ReviewSignal | None:  # line 198
def _returned_explicit_failure(value: Any) -> bool:  # line 239
def _normalize_signature(value: str | None) -> str | None:  # line 256

# packages/ai-parrot/src/parrot/memory/unified/manager.py
async def _record_tool_episode(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]:  # line 381
```

### Does NOT Exist (Anti-Hallucination)

- No `tool_error_signature` in `attribution.py` (created by M3).
- No `error_signature` parameter on `record_tool_episode` and no `error_signature_digest` metadata key (created by M3).
- No public signature normalizer: `_normalize_signature` exists privately in both `attribution.py` and `dynamics/grade.py`.
- No failure count API on the backend (`count()` counts every episode in a filter).
- No `fakeredis` in the venv: tests use the in-file `_Redis` / `MockRedis` fakes.

### Edit Sites (Blueprint Anchors)

Verified against: `69f2107b65`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/memory/episodic/cache.py` | MODIFY | `import json` | `cache.py:13` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/cache.py` | MODIFY | `_EPISODE_VERSION = "v1"` | `cache.py:24` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/cache.py` | MODIFY | `    def _episode_key(self, namespace: MemoryNamespace, episode_id: str) -> str:` | `cache.py:57` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/cache.py` | MODIFY | `    def _scope_prefix(namespace: MemoryNamespace) -> str:` | `cache.py:62` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `                recent_failures = await self._cache.get_failures(namespace, limit=max_warnings)` | `store.py:1188` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `import json` | `store.py:9` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `            grade = select_grade(` | `store.py:668` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `        error_class: str \| None = None,` | `store.py:891` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `            metadata["text_redacted"] = True` | `store.py:951` | 1 |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `    def _signal_matches_namespace(` | `store.py:849` | 1 |
| `packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py` | MODIFY | `def build_tool_signal(` | `attribution.py:198` | 1 |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | `from parrot.memory.agent_memory.attribution import ToolAttempt, build_tool_signal, validate_citation` | `manager.py:20` | 1 |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | `                redact_text=True,` | `manager.py:421` | 1 |

---

## 7. Implementation Notes & Constraints

- Work only inside the feature worktree provisioned by `parrot sdd worktree ensure --slug episodic-cache-fixes --feature-id FEAT-930`.
- Run tests with `PYTHONPATH=<worktree>/packages/ai-parrot/src` so the shared venv imports the worktree's sources.
- Redis I/O stays async and degrades to `None` on errors, as today. No new dependency (`urllib.parse`, `hashlib`, `hmac`
  are stdlib).
- Fail closed: a redacted episode without a digest, or a signal without a signature, grades `None` (no review).

---

## Consequences

<!-- decision-audit: input_digest=sha256:53f49d112a491ceb0bc41a99cfa18c9135f94e6428202e32a2f4a310b09be918 evaluation_digest=sha256:fe06974edc41220486af67e167f87c14d86f0ef57b89aed0daeb95289cdd6897 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/2edb3a4f-e801-4c3e-bb2f-9101436c219d/scratchpad/dev-clone/sdd/specs/episodic-cache-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: memory
- Unmapped tags: episodic-memory, memory-dynamics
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
      "memory"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "episodic-memory",
      "memory-dynamics"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/2edb3a4f-e801-4c3e-bb2f-9101436c219d/scratchpad/dev-clone/sdd/specs/episodic-cache-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:fe06974edc41220486af67e167f87c14d86f0ef57b89aed0daeb95289cdd6897",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:53f49d112a491ceb0bc41a99cfa18c9135f94e6428202e32a2f4a310b09be918",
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

None. The three decisions (session-bound cache trust, digest-based grading signature, tagged percent-encoded keys) are
recorded in §2 with their alternatives.

---

## 9. Design Research Cross-Check

Skipped optional design research: three localized defect fixes whose fixes the originating reviews already scoped.

---

## 10. Documentation

- **Policy**: `none`. The one behavior-describing page, `wiki/memory/memory-dynamics.md`, is updated inside M3's task.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Claude (`agent:sdd-fix:5d2639dd`) | Initial spec for FEAT-930 resolving `issue:48cced521c2d`, `issue:c7ba5f8de8ab`, `issue:8daa67f90657` |
