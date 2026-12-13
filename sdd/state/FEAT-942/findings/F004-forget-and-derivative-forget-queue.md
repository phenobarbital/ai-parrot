---
id: F004
query_id: Q041
type: grep
intent: "Locate every forget / derivative-forget code path across memory planes."
executed_at: 2026-12-03T02:03:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-004, FC-016]
---

# F004 — Forget: physical delete + suppression + a principal-keyed derivative queue (episodes → brain pages)

## Summary

[FC-004] Source claim CONFIRMED and richer than stated. `UserMemoryStore.forget` is revision-checked and, in one
transaction: writes a suppression row (claim_key + hashed blocked evidence), physically DELETEs every row of
the claim and its events, and queues `user_derivative_forgets` rows keyed by
`(tenant_id, agent_id, user_id, source_episode_id)` for each `episode:`/`episode/v1/`/`event:` evidence ref.
`UnifiedMemoryManager.forget_user_knowledge` then marks the principal's own episodes `forgotten`, and
`BrainService.drain_forgotten` deletes derived brain pages under the scheduler lease. The existing cascade
is therefore atom → source episode → brain page. A schema/intention cascade (atom → basic → core, or
intention → demoted fact) is NOT covered: it must be added inside the same `forget` transaction (same
SQLite file makes that atomic), using `knowledge_id`s that are about to be deleted.

[FC-016] `packages/ai-parrot/tests/memory/` holds 61 `test_*.py` files: agent_memory 11, dream 6, dynamics 21,
episodic 7, unified 10, user 5, plus `test_lexical.py`. User and dream tests are plain `pytest-asyncio`
functions over a real SQLite file under `tmp_path` (no mocks of the store, no golden files, no
property-based tests were seen in the names read) — the source's "golden files del gate" and "tests de
propiedades de la cascada" would introduce new conventions. Outside `memory/dream/`, the only production
construction of the dream stack is `BrainService(...)` in `AgentMemoryMixin._configure_brain`;
`DreamCycleRunner` / `DreamScheduler` are otherwise only re-exported from `parrot/memory/__init__.py`.
So replacing `_cluster` with a gate has a small blast radius: runner + service + their tests.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 580-672
  symbol: `UserMemoryStore.forget`
  excerpt: |
    claim_key = self._knowledge_claim_key(current)
    related = await self._knowledge_for_claim(database, identity, current)
    "INSERT INTO user_knowledge_suppressions ... ON CONFLICT(...) DO UPDATE SET ..."
    f"DELETE FROM user_knowledge WHERE tenant_id = ? AND agent_id = ? AND user_id = ? "
    for episode_id in self._source_episode_ids(evidence_refs):
        "INSERT INTO user_derivative_forgets ..."

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 44-52
  symbol: `_DERIVATIVE_FORGETS_COLUMNS`
  excerpt: |
    tenant_id TEXT NOT NULL, agent_id TEXT NOT NULL, user_id TEXT NOT NULL,
    source_episode_id TEXT NOT NULL, forget_event_id TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, agent_id, user_id, source_episode_id)

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 1002-1022
  symbol: `UserMemoryStore._source_episode_ids`
  excerpt: |
    if reference.startswith(EVENT_REF_PREFIX):
        event_id = reference[len(EVENT_REF_PREFIX) :]
        if event_id:
            episode_ids.append(response_episode_id(event_id))

- path: `packages/ai-parrot/src/parrot/memory/user/store.py`
  lines: 674-755
  symbol: `UserMemoryStore.derivative_forgets`
  excerpt: |
    async def derivative_forget_principals(self) -> tuple[ForgetPrincipal, ...]:
    async def derivative_forgets(self, principal: ForgetPrincipal, *, after: str | None = None, limit: int = _ID_BATCH)
    async def complete_derivative_forgets(self, principal: ForgetPrincipal, episode_ids: Sequence[str]) -> int:

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 492-609
  symbol: `UnifiedMemoryManager.forget_user_knowledge`
  excerpt: |
    receipt = await self.user_memory_store.forget(command, scope=scope)
    if scope.user_id is not None:
        await self._forget_source_episodes(ForgetPrincipal(scope.tenant_id, scope.agent_id, scope.user_id))
    return receipt

- path: `packages/ai-parrot/src/parrot/memory/dream/service.py`
  lines: 174-216
  symbol: `BrainService.drain_forgotten`
  excerpt: |
    async def forget_derived(self, tenant_id: str, episodes: Sequence[EpisodicMemory]) -> list[str]:
    async def drain_forgotten(self, limit: int = 500) -> list[str]:

- path: `packages/ai-parrot/tests/memory/user/test_forget.py`
  lines: 64-317
  symbol: `test_forget_physically_erases_and_suppresses`
  excerpt: |
    async def test_forget_physically_erases_and_suppresses(tmp_path: Path) -> None:
    async def test_stale_replay_cannot_resurrect(tmp_path: Path) -> None:
    async def test_later_explicit_statement_lifts_marker(tmp_path: Path) -> None:
    async def test_derivative_retry_survives_restart(tmp_path: Path) -> None:
    async def test_derivative_queue_is_keyed_by_the_forgetting_principal(tmp_path: Path) -> None:
    async def test_ignored_events_do_not_retain_forgotten_content(tmp_path: Path) -> None:

- path: `packages/ai-parrot/tests/memory/user/test_forget.py`
  lines: 64-64
  symbol: `test_forget_physically_erases_and_suppresses`
  excerpt: |
    async def test_forget_physically_erases_and_suppresses(tmp_path: Path) -> None:

- path: `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py`
  lines: 106-151
  symbol: `test_privacy_flag_skips_group`
  excerpt: |
    async def test_privacy_flag_skips_group(
    async def test_heuristic_never_copies_situation(
    async def test_watermark_holds_for_rejected_groups(

- path: `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py`
  lines: 372-372
  symbol: `AgentMemoryMixin._configure_brain`
  excerpt: |
    service = BrainService(

- path: `packages/ai-parrot/src/parrot/memory/__init__.py`
  lines: 87-88
  symbol: `__getattr__`
  excerpt: |
    DreamCycleRunner,
    DreamScheduler,

- path: `packages/ai-parrot/src/parrot/memory/dream/service.py`
  lines: 128-128
  symbol: `BrainService._make_runner`
  excerpt: |
    def _make_runner(self, tenant_id: str) -> DreamCycleRunner:

## Notes

[FC-004] Forget erases the whole claim history (all revisions with the same claim key), so a schema that cites a
superseded revision loses that evidence too. Suppression blocks stale replays: a "demoted intention" fact
recreated from a forgotten intention must go through the same suppression check or it would resurrect
forgotten content (`test_stale_replay_cannot_resurrect` is the pattern to mirror).

[FC-016] Test directories: `tests/memory/{agent_memory,dream,dynamics,episodic,unified,user}`. Dream test files:
`test_admin_toolkit.py`, `test_eligibility.py`, `test_lease.py`, `test_runner_privacy.py`, `test_scope.py`,
`test_service.py`. User test files: `test_extraction.py`, `test_forget.py`, `test_profile.py`,
`test_provenance_cap.py`, `test_store.py`. A stale `packages/ai-parrot/build/lib.linux-x86_64-cpython-312/`
tree contains an older `parrot/memory/unified/mixin.py` that also built the dream stack — a build artifact,
not source; ignore it in greps. The symbol at `memory/__init__.py:87-88` is a lazy-export block whose
enclosing name was not read.
