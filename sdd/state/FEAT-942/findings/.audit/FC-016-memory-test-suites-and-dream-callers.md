---
id: FC-016
query_id: Q052
type: glob
intent: "List the memory test suites to map test conventions (golden files, property tests)."
executed_at: 2026-12-03T02:15:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-016 — Memory tests: 61 files across 6 suites; dream wiring has exactly one production caller

## Summary

`packages/ai-parrot/tests/memory/` holds 61 `test_*.py` files: agent_memory 11, dream 6, dynamics 21,
episodic 7, unified 10, user 5, plus `test_lexical.py`. User and dream tests are plain `pytest-asyncio`
functions over a real SQLite file under `tmp_path` (no mocks of the store, no golden files, no
property-based tests were seen in the names read) — the source's "golden files del gate" and "tests de
propiedades de la cascada" would introduce new conventions. Outside `memory/dream/`, the only production
construction of the dream stack is `BrainService(...)` in `AgentMemoryMixin._configure_brain`;
`DreamCycleRunner` / `DreamScheduler` are otherwise only re-exported from `parrot/memory/__init__.py`.
So replacing `_cluster` with a gate has a small blast radius: runner + service + their tests.

## Citations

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

Test directories: `tests/memory/{agent_memory,dream,dynamics,episodic,unified,user}`. Dream test files:
`test_admin_toolkit.py`, `test_eligibility.py`, `test_lease.py`, `test_runner_privacy.py`, `test_scope.py`,
`test_service.py`. User test files: `test_extraction.py`, `test_forget.py`, `test_profile.py`,
`test_provenance_cap.py`, `test_store.py`. A stale `packages/ai-parrot/build/lib.linux-x86_64-cpython-312/`
tree contains an older `parrot/memory/unified/mixin.py` that also built the dream stack — a build artifact,
not source; ignore it in greps. The symbol at `memory/__init__.py:87-88` is a lazy-export block whose
enclosing name was not read.
