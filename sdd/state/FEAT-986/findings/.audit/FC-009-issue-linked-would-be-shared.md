---
id: FC-009
query_id: Q019
type: read
intent: "Event model / event log writer: can a 'jira_linked' event carry the issue->Jira key mapping?"
executed_at: 2026-12-07T20:33:00Z
duration_ms: 1000
parent_id: FC-001
depth: 1
---

# FC-009 — Every `issue.*` event is shareable: an `issue.linked` Jira-key event would reach all machines via sdd/ledger/events.jsonl

## Summary

`shared_log.is_shareable()` excludes only `insight.*` events of local-only categories; **every `issue.*` event —
including the declared-but-unused `issue.linked` — is exported to the committed cross-machine log** and imported by
the other checkouts (FEAT-694). Log rotation (`rotate-log`) moves an issue's events to the monthly archive only
once the issue is terminal (`closed`/`superseded`) before the cutoff, so a link event travels with its issue. Hence
storing "issue X ↔ Jira KEY-123" as an `issue.linked` event gives a durable, shared, replay-safe mapping (another
machine running the Jira push will see the key and not create a duplicate), at the cost of adding a reducer +
state key (FC-003). The alternative — a local state file like `jira_sync.json` (FC-005) — would not be shared and
would duplicate tickets when two machines push.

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

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 14
  symbol: `LedgerEventKind`
  excerpt: |
    "issue.linked",

## Notes

- Group-level link (FEAT-NNN ↔ Jira parent key) has no natural issue subject; options: `spec.registered`-style
  subject `spec:FEAT-NNN` with an `issue.linked`-like payload, or store the parent key on each child link event.
  Synthesis should flag this as a design choice.
- Jira keys in a committed, git-tracked log are not secrets, but the Jira base URL must never be written there.
