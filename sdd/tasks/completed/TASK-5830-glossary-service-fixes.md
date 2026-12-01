# TASK-5830: Fast, serialized glossary writes; repository-plane writes from the main checkout only

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Discovered-from**: `issue:2c84cdc1fd63`, `issue:93cc373810a4`, `issue:59cf4e2e9cc5`, `issue:828ab6a0be83`, `issue:bf0e13458cea`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5783, TASK-5785, TASK-5786, TASK-5791, TASK-5793, TASK-5828, TASK-5829
**Assigned-to**: claude

---

## Context

Five ledger findings that `wikitoolkit ledger plan-fix` groups on `glossary/service.py` and `wiki/cli.py`
(`fixgroup:f4a40f6982a3`):

- `issue:2c84cdc1fd63` (major, `review:FEAT-917`): an initial glossary sync took 348 s for 200 terms inside
  `wikitoolkit build`, and one more add took 3.3 s. `add_term` called `list_terms()` twice. Each `list_terms()`
  opened one connection per `get_page` and one per `get_attrs`, so N terms cost O(N²) connections.
- `issue:93cc373810a4` (minor, `review:TASK-5783`): the same quadratic cost. Also, the version stamp, bank
  compile and `bank.json` replace ran outside any lock, so concurrent writers could publish a bank that
  misses a term.
- `issue:59cf4e2e9cc5` (minor, `spec:FEAT-917`): `purge_gaps` ran only from `wikitoolkit glossary gaps purge`.
- `issue:828ab6a0be83` (major, `review:FEAT-917`): from a linked worktree, `build` synced the worktree's term
  files into the shared plane, while write-through used the main checkout's files. Owner decision
  (2026-12-01): **main checkout only**, like the schema plane. Repository-plane write verbs (CLI and MCP)
  refuse in a linked worktree, `build` there skips the glossary sync with a one-line note, and reads work
  everywhere.
- `issue:bf0e13458cea` (low, `spec:FEAT-814`): the `ledger outbox` CLI labels every `report.skipped` id as
  `redundant close(s)`, but the list also holds redundant unclaims.

---

## Scope

- `GlossaryStore.read_terms()` / `read_terms_conn()`: term pages plus attrs in one connection.
  `write_term_conn()` writes on an open transaction.
- `GlossaryService`: `list_terms`, `list_term_sources`, `get_term`, `_term_by_id` use bulk reads. `add_term`
  runs its collision checks and its upsert in one write transaction.
- Per-plane cross-process lock (`flock` on `<plane>/.glossary.lock`, polled without blocking the loop,
  re-entrant within one task context). It covers every mutation from the checks through the `bank.json`
  replace.
- `GlossaryService.batch()`: holds the lock and publishes the version and bank once at exit, also when
  the body raised. `sync_from_source` and `import_terms` run as one batch.
- `record_gaps` purges open gaps past `GAP_RETENTION_DAYS`, at most once per `GAP_PURGE_INTERVAL` (one
  day), in the same transaction. The last purge time is in meta key `glossary_gaps_purged_at`.
- `GlossaryService.from_root()` from a linked worktree sets `write_refusal`: `add_term`/`remove_term` raise
  `GlossaryWriteRefused` (a `ValueError`). Glossary CLI write verbs without `--dir` exit 2 there. `build`
  in a linked worktree prints `Glossary sync skipped: <source> syncs from the main checkout only.`
- `ledger outbox` prints `skipped redundant event(s)`.

**NOT in scope**: secret filtering in the gap queue (`issue:49bf39f15331`), changing where deployment planes
live, and any change to `--dir` planes (they stay writable from anywhere).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/store.py` | MODIFY | `read_terms[_conn]`, `write_term_conn` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` | MODIFY | bulk reads, plane lock, `batch()`, gap auto-purge, worktree refusal, `in_linked_worktree` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py` | MODIFY | `sync_from_source` / `import_terms` run as one batch |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/cli.py` | MODIFY | write verbs refused in a linked worktree |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | build skips the glossary sync in a linked worktree; outbox label |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py` | MODIFY | cost, batch, concurrency and worktree tests |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py` | MODIFY | automatic purge test |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py` | MODIFY | worktree refusal of write verbs |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py` | MODIFY | worktree build skips the sync |
| `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_outbox.py` | MODIFY | outbox label test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.store import GlossaryStore
from parrot.knowledge.wiki.project import find_shared_root, is_linked_worktree
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiStoreBusy
```

### Existing Signatures to Use
```python
# store.py (SQLiteWikiStore)
async def _read_attrs_conn(self, conn, concept_ids: list[str]) -> dict[str, dict[str, str]]
async def _upsert_pages_conn(self, conn, pages: list[WikiPageRecord]) -> ...
async def set_meta(self, key: str, value: str) -> None   # table: meta(key, value)
# project.py
def is_linked_worktree(git_dir: Path) -> bool
# wiki/cli.py
def _refuse_in_linked_worktree(root: Path) -> None       # the schema plane's guard, the model to follow
```

### Does NOT Exist
- No bulk term reader existed before this task; `list_pages` returns stubs without bodies or attrs.
- No file lock existed for glossary planes; `wiki_write_lock` guards the wiki plane only.

---

## Implementation Notes

The lock is an `flock` per open file description, so two service instances in one process exclude each
other too. Re-entrancy is tracked in a `ContextVar`, so `deprecate_term` → `add_term` and a batch's inner
writes never wait on their own lock. Acquisition polls `LOCK_NB` with backoff (timeout 120 s →
`TimeoutError`), so cancellation never strands a lock held by a worker thread.

---

## Acceptance Criteria

- [ ] Syncing or importing 40 terms rewrites `bank.json` once and opens at most 50 connections.
- [ ] Eight concurrent writers on one plane, with the first bank compile stalled, leave a bank holding all eight terms.
- [ ] A batch that raises after a write still publishes a bank holding that term.
- [ ] `record_gaps` purges a stale open gap; a stale row that appears within a day of a purge waits for the next one.
- [ ] From a linked worktree: `add_term`/`remove_term` raise `GlossaryWriteRefused`; CLI `add`/`edit`/`remove`/`gaps purge`
      exit 2 and create nothing; `list` and `--dir` planes still work; `build` prints the skip note and leaves the plane alone.
- [ ] `ledger outbox` prints `skipped redundant event(s)`.
- [ ] Every glossary test and the feature test contract pass; ruff and black are clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py -q`

---

## Test Specification

- `test_glossary_plane.py::test_bulk_load_cost_is_linear_with_one_bank_rebuild[sync|import]`
- `test_glossary_plane.py::test_batch_publishes_the_bank_even_when_the_block_fails`
- `test_glossary_plane.py::test_concurrent_writers_never_publish_a_stale_bank`
- `test_glossary_plane.py::test_repo_plane_refuses_term_writes_from_a_linked_worktree`
- `test_glossary_gaps.py::test_record_gaps_purges_stale_gaps_at_most_once_a_day`
- `test_glossary_cli.py::test_repo_write_verbs_run_from_the_main_checkout_only`
- `test_glossary_query_build.py::test_build_in_a_linked_worktree_leaves_the_glossary_plane_alone`
- `test_cli_ledger_outbox.py::test_delivery_report_labels_skipped_ids_as_events` (outside the feature's test contract)

---

## Completion Note

**Completed by**: claude (/sdd-fix, `agent:sdd-fix:d72d5a60`)
**Date**: 2026-12-01
**Notes**: Implemented in 617a9f4a5f on top of 0973a7e577 (written against 0b7421f32b, rebased past TASK-5829
and TASK-5828). The rebase kept TASK-5828's accent-sensitive `_spelling_key`, its missing-directory and duplicate-id
sync, and its build condition (`source dir or plane exists`), and added the worktree skip on top of that condition.
Each of the nine new tests failed against the pre-change source and passes after it. The concurrency test needs its
stalled first compile: with a uniform delay it also passed unserialized. The whole feature test contract plus
`test_cli_ledger_outbox.py` pass: 387 tests, with `PYTHONPATH` = the tree's `ai-parrot` and `ai-parrot-tools`
sources. ruff and black (120) are clean on the changed files. `test_cli_ledger_outbox.py` already had black drift
in an existing test, which was left alone. Measured (200 term files, `from_dir` plane): initial sync 2.9 s with
DEBUG logging (348 s in the issue) and 1.9 s without it, no-op resync 0.11 s, one further add 0.03–0.05 s (3.3 s
before).

**Deviations from spec**: none from the issues' suggested fixes. The owner decision for `issue:828ab6a0be83`
(main checkout only) was given in a parallel `/sdd-fix` session that lost the claim race. The guard sits in the
service as well as in the CLI, so MCP `glossary_add` from a worktree returns the refusal as an error result.
`rebuild-bank`, `gaps dismiss` and `gaps purge` are refused there too, because the CLI refuses every
repository-plane write verb.
