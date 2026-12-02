# TASK-5833: Injective episode cache keys

**Feature**: FEAT-930 — Episodic Cache and Redacted-Review Fixes
**Spec**: `sdd/specs/episodic-cache-fixes.spec.md`
**Discovered-from**: `issue:8daa67f90657`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 item 1 / Module 1. `EpisodeRedisCache._scope_prefix` builds keys from `MemoryNamespace.redis_prefix` plus
`user:`/`session:`/`crew:` segments, all joined with `:` and unescaped. Namespace `(user="alice", session="s1")` and
namespace `(user="alice:session:s1")` therefore share a prefix, and the second reads the first's cached failures and
recent episodes (`issue:8daa67f90657`). `_episode_key` also appends the raw episode id.

---

## Scope

- Replace `_scope_prefix` with an encoding of every set dimension as `<tag>=<percent-encoded value>` (tags `t a m u r s c`,
  fixed order), preceded by the schema segment `v2`.
- Percent-encode the episode id in `_episode_key`.
- Add regression tests for key injectivity and for the forged-identifier read.

**NOT in scope**: `MemoryNamespace.redis_prefix` (left unchanged, no longer read by the cache); `get_failure_warnings`
(TASK-5834); any key migration (old keys expire by TTL).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/episodic/cache.py` | MODIFY | Injective `_scope_prefix` and escaped episode id in `_episode_key` |
| `packages/ai-parrot/tests/memory/dynamics/test_recall.py` | MODIFY | Append key-injectivity and forged-read tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from urllib.parse import quote  # stdlib
from parrot.memory.episodic.cache import EpisodeRedisCache  # verified: episodic/cache.py:27
from parrot.memory.episodic.models import MemoryNamespace  # verified: test_recall.py:13-19 already imports it
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/memory/episodic/cache.py
_EPISODE_VERSION = "v1"  # line 24
def _key(self, namespace: MemoryNamespace, suffix: str = "") -> str:  # line 53
def _episode_key(self, namespace: MemoryNamespace, episode_id: str) -> str:  # line 57
@staticmethod
def _scope_prefix(namespace: MemoryNamespace) -> str:  # line 62
async def cache_episode(self, namespace: MemoryNamespace, episode: EpisodicMemory) -> None:  # line 73
async def get_recent(self, namespace: MemoryNamespace, limit: int = 10) -> list[EpisodicMemory] | None:  # line 111
async def get_failures(self, namespace: MemoryNamespace, limit: int = 5) -> list[EpisodicMemory] | None:  # line 133

# packages/ai-parrot/src/parrot/memory/episodic/models.py:214 — MemoryNamespace fields:
#   tenant_id: str, agent_id: str, model_id: str | None, user_id: str | None,
#   session_id: str | None, room_id: str | None, crew_id: str | None

# packages/ai-parrot/tests/memory/dynamics/test_recall.py
class _Redis:  # line 74 — set/get/zadd/zrevrange/zrange/lpush/ltrim/lrange/delete/pipeline
def _namespace(*, session_id: str = "session-a", user_id: str = "user-a") -> MemoryNamespace:  # line 143 (room, crew, model set)
def _episode(episode_id, namespace, *, category=..., importance=5, outcome=EpisodeOutcome.SUCCESS, created_at=...) -> EpisodicMemory:  # line 156
async def test_cache_full_scope_and_invalidation(tmp_path: Path) -> None:  # line 202
```

### Does NOT Exist

- No key-schema constant in `cache.py` today (`_KEY_SCHEMA` is created here).
- No `fakeredis` in the venv — use the in-file `_Redis` fake.
- `MemoryNamespace` has no escaping helper.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/cache.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dynamics/test_recall.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/cache.py#EpisodeRedisCache._scope_prefix",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/cache.py#EpisodeRedisCache._episode_key",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/cache.py#EpisodeRedisCache.get_failures"
  ]
}
```

---

## Implementation Notes

- `quote(value, safe="")` encodes `:`, `=`, `/` and `%`, so a value can contain neither delimiter.
- An unset dimension contributes no segment; an empty-string value still contributes `<tag>=` (distinct from unset).
- Keep `_key` unchanged: it already composes `f"{self._key_prefix}:{self._scope_prefix(namespace)}{suffix}"`.

---

## Implementation Blueprint

### Steps (in order)

1. Add `from urllib.parse import quote` and `_KEY_SCHEMA = "v2"` — *why*: the schema segment makes pre-fix keys unreadable.
2. Rewrite `_scope_prefix` — *why*: tagged, escaped segments make the prefix injective.
3. Escape the episode id in `_episode_key` — *why*: an id like `s=x:e` must not mimic a scope segment.
4. Append the two tests to `test_recall.py`.

### `packages/ai-parrot/src/parrot/memory/episodic/cache.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '    def _scope_prefix(namespace: MemoryNamespace) -> str:' cache.py)
# REPLACE the body of _scope_prefix (cache.py:62-71)
    @staticmethod
    def _scope_prefix(namespace: MemoryNamespace) -> str:
        """Encode every set namespace dimension as an escaped, tagged key segment.

        Each value is percent-encoded with no safe characters, so it holds neither ``:`` nor ``=``, and every
        segment reads ``<tag>=<value>``. Two namespaces share a prefix only when every dimension is equal
        (issue:8daa67f90657).
        """
        dimensions = (
            ("t", namespace.tenant_id),
            ("a", namespace.agent_id),
            ("m", namespace.model_id),
            ("u", namespace.user_id),
            ("r", namespace.room_id),
            ("s", namespace.session_id),
            ("c", namespace.crew_id),
        )
        segments = [_KEY_SCHEMA]
        segments.extend(f"{tag}={quote(value, safe='')}" for tag, value in dimensions if value is not None)
        return ":".join(segments)
```

```python
# occurrences: 1 (verified: grep -c '    def _episode_key(self, namespace: MemoryNamespace, episode_id: str) -> str:' cache.py)
    def _episode_key(self, namespace: MemoryNamespace, episode_id: str) -> str:
        """Build a version-aware Redis key for a single episode, escaping the episode id."""
        return f"{self._key_prefix}:{self._scope_prefix(namespace)}:{quote(episode_id, safe='')}:{_EPISODE_VERSION}"
```

**Why this shape**: spec §2 item 1. `_key`, the suffixes and every caller stay unchanged.

### `packages/ai-parrot/tests/memory/dynamics/test_recall.py` (MODIFY — append at end of file)

```python
def test_cache_keys_are_injective_across_delimiters() -> None:
    """issue:8daa67f90657: identifiers containing delimiters never share another scope's key."""
    cache = EpisodeRedisCache(_Redis())
    owner = MemoryNamespace(tenant_id="t", agent_id="a", user_id="alice", session_id="s1")
    forged = MemoryNamespace(tenant_id="t", agent_id="a", user_id="alice:session:s1")
    assert cache._key(owner, ":failures") != cache._key(forged, ":failures")
    # FILL IN: also assert a room/user split and an episode-id split differ — bounded by spec §4 row 1


@pytest.mark.asyncio
async def test_forged_identifier_cannot_read_cached_failures() -> None:
    """A failure cached for one namespace is invisible to a namespace forged from its delimiters."""
    # FILL IN: cache a FAILURE episode for owner; assert get_failures(forged) and get_recent(forged) are None
    #          while get_failures(owner) returns it — bounded by AC-1
```

### FILL IN checklist

- [ ] Room/user and episode-id splits asserted.
- [ ] Forged read returns `None` for `get_failures` and `get_recent`; owner read still hits.

---

## Acceptance Criteria

- [ ] `(user="alice", session="s1")` and `(user="alice:session:s1")` produce different keys; so do an episode id that imitates
      a scope segment and the scope it imitates.
- [ ] The forged namespace reads `None` from `get_failures` and `get_recent`; the owner still reads its episode.
- [ ] `test_cache_full_scope_and_invalidation` still passes.
- [ ] `ruff check` and `black --check` are clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dynamics/test_recall.py -q`

---

## Test Specification

See the blueprint tests above; spec §4 rows `test_cache_keys_are_injective_across_delimiters`,
`test_forged_identifier_cannot_read_cached_failures`, `test_cache_full_scope_and_invalidation`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug episodic-cache-fixes --feature-id FEAT-930`).
2. Read the spec; verify the Codebase Contract; set `in-progress` in `sdd/tasks/index/episodic-cache-fixes.json`.
3. Implement from the blueprint; run the Validation Commands with `PYTHONPATH=<worktree>/packages/ai-parrot/src`.
4. Commit only the listed files; close with `scripts/sdd/close_task.sh TASK-5833 episodic-cache-fixes verified`; fill the
   Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: agent:sdd-fix:5d2639dd (/sdd-fix fixgroup:abd2108c03f3)
**Date**: 2026-12-01
**Notes**: Implementation commit `5a97647bdb`. `_scope_prefix` now emits `v2` plus one `<tag>=<quote(value, safe="")>`
segment per set dimension (t, a, m, u, r, s, c); `_episode_key` percent-encodes the episode id. Two tests appended to
`test_recall.py`: key injectivity (user/session split, room/user split, episode-id imitating a scope segment) and a forged
namespace reading `None` from `get_failures` / `get_recent`. Both fail on the pre-fix `cache.py` (checked by reverting only
that file) and pass after it. `test_recall.py` + `test_episodic_memory.py`: 72 passed; ruff and black clean.
Resolves `issue:8daa67f90657`.

**Deviations from spec**: none
