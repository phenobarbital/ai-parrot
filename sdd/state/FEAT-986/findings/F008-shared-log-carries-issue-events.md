---
id: F008
query_id: "Q019, Q008"
type: read + wiki_query
intent: "Event model / event log writer: can a 'jira_linked' event carry the issue->Jira key mapping?"
executed_at: 2026-12-07T20:33:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-009, FW-010]
---

# F008 — Every `issue.*` event is shareable: a link event would travel to every checkout via sdd/ledger/events.jsonl

## Summary

**[FC-009]** `shared_log.is_shareable()` excludes only `insight.*` events of local-only categories; **every `issue.*` event —
including the declared-but-unused `issue.linked` — is exported to the committed cross-machine log** and imported by
the other checkouts (FEAT-694). Log rotation (`rotate-log`) moves an issue's events to the monthly archive only
once the issue is terminal (`closed`/`superseded`) before the cutoff, so a link event travels with its issue. Hence
storing "issue X ↔ Jira KEY-123" as an `issue.linked` event gives a durable, shared, replay-safe mapping (another
machine running the Jira push will see the key and not create a duplicate), at the cost of adding a reducer +
state key (FC-003). The alternative — a local state file like `jira_sync.json` (FC-005) — would not be shared and
would duplicate tickets when two machines push.

**[FW-010]** `ledger/shared_log.py` (FEAT-694) moves events between the machine-local `.parrot/ledger/events.jsonl` and the committed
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
        """Return whether an event belongs in the cross-machine shared log."""
        return not (event.kind.startswith("insight.") and event.payload.get("category") in LOCAL_ONLY_INSIGHT_CATEGORIES)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py`
  lines: 296-330
  symbol: `rotation pass`
  excerpt: |
    if event is None or not event.kind.startswith("issue."): continue
    elif event.kind == "issue.closed" and status: status, terminal_timestamp = "closed", event_timestamp
    if movable and event.kind.startswith("issue."):
        movable = (status in TERMINAL_ISSUE_STATUSES and terminal_timestamp is not None and terminal_timestamp < cutoff)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py`
  lines: 27
  symbol: `SUPERSEDING_CLAIM_KINDS`
  excerpt: |
    SUPERSEDING_CLAIM_KINDS: frozenset[str] = frozenset({"issue.unclaimed", "issue.closed", "issue.superseded"})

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

**[FC-009]**
- Group-level link (FEAT-NNN ↔ Jira parent key) has no natural issue subject; options: `spec.registered`-style
  subject `spec:FEAT-NNN` with an `issue.linked`-like payload, or store the parent key on each child link event.
  Synthesis should flag this as a design choice.
- Jira keys in a committed, git-tracked log are not secrets, but the Jira base URL must never be written there.
**[FW-010]**
- FEAT-758 (ledger outbox, `ledger_branch` in SddConfig) delivers ledger events to the integration branch independently — the Jira link events would ride the same outbox.
- [merge] FC-009 citation `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` `LedgerEventKind` deduplicated; held by F001.
