---
id: FW-002
query_id: Q008
type: wiki_page
intent: "Shared ledger event log: event kinds, shareable events, how new event types are added."
executed_at: 2026-12-07T20:22:00Z
duration_ms: 4000
parent_id: FW-001
depth: 1
---

# FW-002 — `issue.linked` is declared in LedgerEventKind but has no reducer and no producer — a ready-made slot for an issue→Jira link event

## Summary

`LedgerEventKind` is a closed Literal of 12 kinds, including `issue.linked`. `LedgerIndex.apply_event` dispatches
only issue.opened/claimed/acknowledged/closed/superseded/unclaimed; `issue.linked` falls through as a no-op, and
a grep over `packages/ai-parrot/src/parrot/` finds `issue.linked` only at its declaration (events.py:14) — no payload
model, no writer. Events are content-addressed (`event_id` = sha1 of kind|subject|actor|ts|payload). Adding a payload
model (e.g. `IssueLinkedPayload{system:"jira", key, group_key}`) + a reducer that stores the external key on the issue
page would make the Jira mapping travel through the shared log like every other event.
Wiki pages: `file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`, `sym:...ledger/index.py#LedgerIndex.apply_event`;
corroborated by `file:sdd/state/FEAT-841/findings/F006-ledger-event-model-and-kinds.md` (score 1.00).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 14
  symbol: `LedgerEventKind`
  excerpt: |
    LedgerEventKind = Literal["issue.opened", "issue.claimed", "issue.acknowledged", "issue.closed",
        "issue.superseded", "issue.unclaimed", "issue.linked", "task.started", "task.closed",
        "spec.registered", "insight.recorded", "insight.superseded"]

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 155-173
  symbol: `LedgerIndex.apply_event`
  excerpt: |
    if event.kind == "issue.opened": await self._apply_issue_opened(event, conn)
    elif event.kind == "issue.claimed": ...
    elif event.kind == "issue.acknowledged": ...
    elif event.kind == "issue.closed": ...
    elif event.kind == "issue.superseded": ...
    elif event.kind == "issue.unclaimed": ...

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 264-274
  symbol: `LedgerIndex._apply_issue_closed`
  excerpt: |
    payload = IssueClosedPayload(**event.payload)
    state["status"] = "closed"; state["closed_by"] = payload.closed_by
    state["closed_reason"] = payload.reason; state["resolved_by"] = payload.resolved_by

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  symbol: `compute_event_id`
  excerpt: |
    raw_str = f"{kind}|{subject}|{actor}|{ts}|{canonical_payload}"

## Notes

- Reducers must stay pure and replayable (`LedgerIndex.rebuild` replays the whole log from offset 0) — a Jira network call must never live inside a reducer.
- [cross-lane: type=grep, intent=confirm no other producer of "issue.linked" in packages/ai-parrot-tools or scripts/]
