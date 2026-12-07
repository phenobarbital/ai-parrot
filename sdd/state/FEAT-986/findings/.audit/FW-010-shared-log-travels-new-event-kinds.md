---
id: FW-010
query_id: Q008
type: wiki_query
intent: "Shared ledger event log: event kinds, shareable events, how new event types are added."
executed_at: 2026-12-07T20:33:00Z
duration_ms: 4000
parent_id: null
depth: 0
---

# FW-010 — The committed `sdd/ledger/events.jsonl` is append-only and union-merged; any non-insight event kind is shareable, so an `issue.linked` Jira event would reach every clone

## Summary

`ledger/shared_log.py` (FEAT-694) moves events between the machine-local `.parrot/ledger/events.jsonl` and the committed
`sdd/ledger/events.jsonl` (+ `sdd/ledger/archive/`). `export_events` appends unknown local events verbatim and skips only
`is_shareable() == False` (local-only `insight.*` categories); `import_events` appends committed-unknown lines locally and
re-syncs the index. Rotation runs only in /sdd-done. Consequence: persisting the issue→Jira-key mapping as a ledger event
makes it travel to every checkout with no extra plumbing, so two machines running `export --jira` would see each other's
links instead of creating duplicate Jira tasks — provided the shared log was exported/committed between runs (a race
window remains; JQL search by a stable label is the second idempotency key).
Wiki: `file:sdd/state/FEAT-841/findings/F007-shared-log-export-import.md` (score 0.95), `sym:...ledger/service.py#LedgerService.export_shared_log`,
`sym:...ledger/service.py#LedgerService.import_shared_log`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py`
  lines: 73-75
  symbol: `is_shareable`
  excerpt: |
    def is_shareable(event: LedgerEvent) -> bool:
        return not (event.kind.startswith("insight.") and event.payload.get("category") in LOCAL_ONLY_INSIGHT_CATEGORIES)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py`
  lines: 144-177
  symbol: `export_events`
  excerpt: |
    def export_events(local: LedgerLog, repo_root: Path) -> SharedLogExportReport:
        """Append unknown, shareable local events to the committed log in local order."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  symbol: `LedgerService.import_shared_log`
  excerpt: |
    async def import_shared_log(self, repo_root=None, *, force=False) -> "SharedLogImportReport":
        """Append unknown committed events, incrementally sync, and report claim conflicts."""

## Notes

- FEAT-758 (ledger outbox, `ledger_branch` in SddConfig) delivers ledger events to the integration branch independently — the Jira link events would ride the same outbox.
