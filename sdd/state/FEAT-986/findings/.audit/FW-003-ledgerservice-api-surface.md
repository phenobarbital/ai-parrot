---
id: FW-003
query_id: Q002
type: wiki_page
intent: "API outline of LedgerService (open/claim/close/export/plan_fix)."
executed_at: 2026-12-07T20:21:00Z
duration_ms: 3000
parent_id: null
depth: 0
---

# FW-003 — LedgerService (service.py L157-839) exposes list_issues/close_issue/issue_history/export_snapshot/export_shared_log; no extension hook on close

## Summary

`LedgerService` is the application-facing facade over `LedgerIndex` (materialized view), `LedgerStore` (SQLite) and
`LedgerLog` (append-only `events.jsonl`), built via `from_root()` (shared root, works from a worktree) or `from_dir()`.
Relevant methods: `list_issues(statuses, kind, severity, about_prefix)` (rows enriched with `fix_group_id` and
`feature_id`), `get_issue`, `issue_history`, `close_issue` (a thin delegate to `LedgerIndex.close_issue`, claimant-only
unless `force`), `export_snapshot` (the existing `ledger export` backend), `export_shared_log` / `import_shared_log`.
There is no observer/callback/hook mechanism on close — `close_issue` returns a bool only.
Wiki pages: `sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService` (outline), related edges from
`file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` → events.py, index.py, listing.py, log.py, store.py.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 157-839
  symbol: `LedgerService`
  excerpt: |
    def __init__(self, index: LedgerIndex, store: LedgerStore, log: LedgerLog, shared_root: Path) -> None:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 381-425
  symbol: `LedgerService.list_issues`
  excerpt: |
    async def list_issues(self, statuses: Sequence[str] = ("open", "claimed"), *, kind=None, severity=None,
                          about_prefix=None) -> list[dict[str, Any]]:
        """Return filtered issue rows with group and source feature identifiers."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 513-517
  symbol: `LedgerService.close_issue`
  excerpt: |
    async def close_issue(self, issue_id, reason, actor, resolved_by=None, force=False) -> bool:
        return await self.index.close_issue(issue_id, actor, reason, resolved_by, force=force)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 445-469
  symbol: `LedgerService.issue_history`
  excerpt: |
    """Return the events whose ``subject`` is this issue, in log order."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 58-65
  symbol: `_write_snapshot_if_changed`
  excerpt: |
    """Blocking half of :meth:`LedgerService.export_snapshot` — run via ``asyncio.to_thread``."""

## Notes

- `list_issues(statuses=("open","claimed","closed"))` already yields everything a sync needs (status + feature_id) in one call.
