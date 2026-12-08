---
id: F003
query_id: "Q014, Q020, Q002, Q007"
type: grep + read + wiki_page + wiki_query
intent: "LedgerService.close() and export snapshot internals (where a post-close hook fits)."
executed_at: 2026-12-07T20:24:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-003, FC-008, FW-003, FW-009]
---

# F003 — Close path converges on LedgerIndex.close_issue inside a transaction; many close doors; no post-close hook

## Summary

**[FC-003]** `LedgerService.close_issue()` is a one-line delegate to `LedgerIndex.close_issue()`, which syncs, checks state +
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

**[FC-008]** `parrot.sdd.scripts.close_resolved_issues` (277 lines; also wired in `parrot/sdd/cli.py`) is the `/sdd-done` close
step: it links issues to a feature (task `**Discovered-from**: issue:<id>` or spec frontmatter citing `issue:<id>`),
applies the two-key rule (all linked tasks `done`+`verified`, and an `about` file in the feature diff), then runs
`wikitoolkit ledger <args>` via `subprocess.run` (`_default_runner`). Its contract: "a ledger write failure is
reported per issue (`read-only` ...), never raised — closing is bookkeeping and must not fail `/sdd-done`."
Because it goes through the CLI → `LedgerService.close_issue()`, a Jira close attached at the service (or CLI)
level would also fire on /sdd-done closes; it must inherit the same never-raise, report-per-issue contract.

**[FW-003]** `LedgerService` is the application-facing facade over `LedgerIndex` (materialized view), `LedgerStore` (SQLite) and
`LedgerLog` (append-only `events.jsonl`), built via `from_root()` (shared root, works from a worktree) or `from_dir()`.
Relevant methods: `list_issues(statuses, kind, severity, about_prefix)` (rows enriched with `fix_group_id` and
`feature_id`), `get_issue`, `issue_history`, `close_issue` (a thin delegate to `LedgerIndex.close_issue`, claimant-only
unless `force`), `export_snapshot` (the existing `ledger export` backend), `export_shared_log` / `import_shared_log`.
There is no observer/callback/hook mechanism on close — `close_issue` returns a bool only.
Wiki pages: `sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService` (outline), related edges from
`file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` → events.py, index.py, listing.py, log.py, store.py.

**[FW-009]** `wikitoolkit ledger close` (cli.py `ledger_close`) either forwards to a **remote** ledger (`remote_cli.call_remote_text(...,
"ledger_close", ...)`) or calls `LedgerService.close_issue` → `LedgerIndex.close_issue` (atomic, claimant-only unless
`--force`; `WikiStoreBusy` queues it as `index_pending`). `/sdd-done`'s close step
`parrot/sdd/scripts/close_resolved_issues.py` closes linked issues fail-closed with two keys and shells out to the CLI
(`_default_runner`). The MCP `ledger_close` tool (parrot_tools/wiki/tools.py `LedgerCloseTool`) is another door, and an
`issue.closed` event written on another machine arrives through `import_shared_log` and is reduced without any local
close call. Therefore "when an issue is closed in ledger, close the Jira task" cannot be a CLI-only hook: either a
reconciliation pass (closed ledger issue + linked Jira task not done → transition) or a hook at every door.
Wiki: `sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger_close`, `file:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (score 0.80),
`sym:...ledger/service.py#LedgerService.close_issue`.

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
  lines: 211-242
  symbol: `LedgerIndex._apply_issue_opened`
  excerpt: |
    state = {"title", "body", "kind", "severity", "status": "open", "acknowledged": False,
             "discovered_from", "about", "claimed_by": None, "closed_by": None, "closed_reason": None, "resolved_by": None}
    await self._write_issue(conn, issue_id, state, event.actor, event.ts)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 625
  symbol: `LedgerService.export_snapshot`
  excerpt: |
    async def export_snapshot(self, dest: Path, *, reconcile: bool = True) -> bool:

- path: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
  lines: 1-38
  symbol: `module docstring`
  excerpt: |
    This script is the ``/sdd-done`` close step. ... It closes a linked ``open``/``claimed`` issue only with the same
    two keys ``/sdd-fix`` uses, fail-closed ... a ledger write failure is reported per issue (``read-only`` when the
    shared ledger is not writable), never raised — closing is bookkeeping and must not fail ``/sdd-done``.

- path: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
  lines: 151-152
  symbol: `_default_runner`
  excerpt: |
    def _default_runner(args: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["wikitoolkit", "ledger", *args], capture_output=True, text=True, check=False)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
  lines: 155-251
  symbol: `close_resolved_issues`
  excerpt: |
    """Close every linked issue that passes both keys; report the rest."""

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: n/a
  symbol: `close_resolved_issues reference`
  excerpt: |
    (grep hit: parrot/sdd/cli.py references close_resolved_issues — the `parrot sdd` wiring of the same step)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 157-839
  symbol: `LedgerService`
  excerpt: |
    def __init__(self, index: LedgerIndex, store: LedgerStore, log: LedgerLog, shared_root: Path) -> None:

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

- path: `packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py`
  symbol: `LedgerCloseTool`
  excerpt: |
    LedgerCloseTool.__init__ — method L406-408

## Notes

**[FC-003]**
- Closing a ledger issue happens from many actors (CLI, MCP `ledger_close`, `/sdd-done` via close_resolved_issues,
  `/sdd-fix`); a network call inside the `ledger_transaction` would hold the writer lock during an HTTP round-trip —
  any Jira close must run AFTER the transaction commits and must never fail the ledger close.
- [cross-lane: type=wiki_query, intent=FEAT-694 shared event log: are unknown event kinds (issue.linked) shareable/exported to sdd/ledger/events.jsonl, or filtered?]
**[FC-008]**
- Other closers: `/sdd-fix` (Fast lane `ledger close --resolved-by`), MCP `ledger_close` tool
  (`parrot_tools/wiki/tools.py#LedgerCloseTool`), remote-proxied CLI. A reconciling `push` that compares ledger status to
  Jira status catches closes from every path, including ones made while Jira was unreachable.
**[FW-003]**
- `list_issues(statuses=("open","claimed","closed"))` already yields everything a sync needs (status + feature_id) in one call.
**[FW-009]**
- A reconciliation design also covers `issue.superseded` (should the Jira task close as "Won't Do"?) and re-open-like flows (`issue.unclaimed` does not reopen a closed issue).
- [merge] FC-003 citation `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` `LedgerIndex.apply_event` deduplicated; held by F001.
- [merge] FC-003 citation `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` `_issue_dict` deduplicated; held by F001.
- [merge] FW-003 citation `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` `LedgerService.list_issues` deduplicated; held by F004.
- [merge] FW-009 citation `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` `ledger_close` deduplicated; held by F002.
