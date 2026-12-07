---
id: FC-003
query_id: Q014
type: read
intent: "LedgerService.close() and export snapshot internals (where a post-close hook fits)."
executed_at: 2026-12-07T20:24:00Z
duration_ms: 1500
parent_id: null
depth: 0
---

# FC-003 — Close path: service → index transaction → `issue.closed` event; no hook/callback; unknown kinds ignored

## Summary

`LedgerService.close_issue()` is a one-line delegate to `LedgerIndex.close_issue()`, which syncs, checks state +
claim owner, appends an `issue.closed` event durably and re-applies — all inside `ledger_transaction("ledger.close")`.
There is **no hook, callback or subscriber** anywhere in `service.py` (grep for hook/callback/on_close is empty),
so a "close the Jira task when the ledger issue closes" behaviour has no existing extension point; it must be either
(a) a post-close call added in `LedgerService.close_issue()` (covers CLI, MCP tool and remote paths that all go
through the service), or (b) a reconciling push that diffs ledger status vs Jira later. The index reducer
`apply_event()` dispatches only the six `issue.*` lifecycle kinds and **silently ignores unknown kinds**
("so replay never breaks on a future event kind") — so a new `issue.linked` (Jira key) event is replay-safe on
older binaries but needs a reducer (`_apply_issue_linked`) and a state key for the index to surface it. Issue
state is a JSON body in `pages` (`_write_issue`) with fixed keys; `_issue_dict()` projects them for callers and
has no external-key field.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 513-517
  symbol: `LedgerService.close_issue`
  excerpt: |
    async def close_issue(self, issue_id, reason, actor, resolved_by=None, force=False) -> bool:
        """Delegate to :meth:`LedgerIndex.close_issue` (atomic transaction; claimant-only unless ``force``)."""
        return await self.index.close_issue(issue_id, actor, reason, resolved_by, force=force)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 566-616
  symbol: `LedgerIndex.close_issue`
  excerpt: |
    async with self.store.ledger_transaction("ledger.close") as conn:
        _applied, offset, last_event_id = await self._sync_locked(conn)
        state = await self._read_issue(conn, issue_id)
        if state is None or state.get("status") not in ("open", "claimed"): return False
        _check_claim_owner(issue_id, state, actor, force)
        event = LedgerEvent(kind="issue.closed", subject=issue_id, actor=actor, payload=payload)
        await self._append_durably(event)
        await self._apply_from(conn, offset, last_event_id)
        return True

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 155-176
  symbol: `LedgerIndex.apply_event`
  excerpt: |
    if event.kind == "issue.opened": ...
    elif event.kind == "issue.unclaimed": ...
    # task.*, spec.*, insight.* reduction is out of this task's scope ...
    # unknown kinds are ignored rather than raising so replay never breaks on a future event kind

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 211-242
  symbol: `LedgerIndex._apply_issue_opened`
  excerpt: |
    state = {"title", "body", "kind", "severity", "status": "open", "acknowledged": False,
             "discovered_from", "about", "claimed_by": None, "closed_by": None, "closed_reason": None, "resolved_by": None}
    await self._write_issue(conn, issue_id, state, event.actor, event.ts)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 139-154
  symbol: `_issue_dict`
  excerpt: |
    return {"issue_id", "title", "status", "kind", "severity", "acknowledged", "discovered_from",
            "about", "claimed_by", "closed_by", "closed_reason", "resolved_by"}

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 625
  symbol: `LedgerService.export_snapshot`
  excerpt: |
    async def export_snapshot(self, dest: Path, *, reconcile: bool = True) -> bool:

## Notes

- Closing a ledger issue happens from many actors (CLI, MCP `ledger_close`, `/sdd-done` via close_resolved_issues,
  `/sdd-fix`); a network call inside the `ledger_transaction` would hold the writer lock during an HTTP round-trip —
  any Jira close must run AFTER the transaction commits and must never fail the ledger close.
- [cross-lane: type=wiki_query, intent=FEAT-694 shared event log: are unknown event kinds (issue.linked) shareable/exported to sdd/ledger/events.jsonl, or filtered?]
