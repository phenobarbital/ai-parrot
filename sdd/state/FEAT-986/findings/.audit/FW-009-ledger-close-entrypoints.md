---
id: FW-009
query_id: Q007
type: wiki_query
intent: "Ledger close path that a Jira hook would ride on (ledger close, close_resolved_issues, /sdd-done)."
executed_at: 2026-12-07T20:32:00Z
duration_ms: 5000
parent_id: null
depth: 0
---

# FW-009 — Issues close through several doors (CLI local/remote, MCP tool, /sdd-done script, other clones' events via shared-log import); only the index transaction is common

## Summary

`wikitoolkit ledger close` (cli.py `ledger_close`) either forwards to a **remote** ledger (`remote_cli.call_remote_text(...,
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

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  symbol: `ledger_close`
  excerpt: |
    def ledger_close(issue_id: str, reason: str, actor: str, resolved_by: str | None, force: bool) -> None:
        remote = click.get_current_context().obj.get("remote")
        if remote is not None:
            ...
            click.echo(remote_cli.call_remote_text(remote, "ledger_close", arguments, by=actor))
            return
        service = LedgerService.from_root()
        success = _run(service.close_issue(issue_id, reason, actor, resolved_by=resolved_by, force=force))

- path: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
  lines: 155-251
  symbol: `close_resolved_issues`
  excerpt: |
    """Close every linked issue that passes both keys; report the rest."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 513-517
  symbol: `LedgerService.close_issue`

- path: `packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py`
  symbol: `LedgerCloseTool`
  excerpt: |
    LedgerCloseTool.__init__ — method L406-408

## Notes

- A reconciliation design also covers `issue.superseded` (should the Jira task close as "Won't Do"?) and re-open-like flows (`issue.unclaimed` does not reopen a closed issue).
