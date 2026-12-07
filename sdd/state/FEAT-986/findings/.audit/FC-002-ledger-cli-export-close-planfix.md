---
id: FC-002
query_id: Q012
type: read
intent: "The existing `ledger export` command and the ledger click group (flag conventions)."
executed_at: 2026-12-07T20:21:00Z
duration_ms: 1200
parent_id: null
depth: 0
---

# FC-002 — `wikitoolkit ledger` CLI: `export` is the issues.jsonl snapshot writer; `sync` is taken

## Summary

The `ledger` click group (`cli.py:3363`) already has 25+ subcommands. **`ledger export` exists** and means
"write the ledger snapshot to `--dest` (default `sdd/ledger/issues.jsonl`)" with `--no-reconcile`; it is
`remote_aware(proxied=False)` and calls `LedgerService.export_snapshot()`. A `--jira` flag on it would overload a
git-snapshot command with a network side-effect. **`ledger sync` is also taken** ("Sync the ledger index from
the event log", exit 2 on busy), so a Jira verb must not be named `sync` at the group level. `ledger close`
calls `service.close_issue(issue_id, reason, actor, resolved_by=, force=)` and has a remote-proxy path
(`remote_cli.call_remote_text(..., "ledger_close")`) — a Jira hook placed only in the CLI would miss MCP/remote
closes. `plan-fix` builds groups via `plan_fix_batch(rows, ..., parent_index_status=)` from `ready_work()`
(open+unclaimed only), falling back to `_load_ledger_snapshot()` when the index is busy.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 3363-3366
  symbol: `ledger`
  excerpt: |
    @wiki.group(name="ledger")
    def ledger() -> None:
        """Manage the SDD work ledger, discovered work, and spec graph."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 3764-3781
  symbol: `ledger_export`
  excerpt: |
    @ledger.command("export")
    @click.option("--dest", default="sdd/ledger/issues.jsonl", help="Export destination.")
    @click.option("--no-reconcile", is_flag=True, default=False, ...)
    @remote_cli.remote_aware(proxied=False)
    def ledger_export(dest: str, no_reconcile: bool) -> None:
        service = LedgerService.from_root()
        changed = _run(service.export_snapshot(dest_path, reconcile=not no_reconcile))

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 4134-4144
  symbol: `ledger_sync`
  excerpt: |
    @ledger.command("sync")
    def ledger_sync() -> None:
        """Sync the ledger index from the event log."""
        _run(service.index.sync())

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 3599-3632
  symbol: `ledger_close`
  excerpt: |
    @click.option("--resolved-by", default=None, help="Evidence ref: commit:<sha> or task:TASK-<NNN>.")
    @remote_cli.remote_aware(proxied=True, tool="ledger_close")
    def ledger_close(issue_id, reason, actor, resolved_by, force):
        if remote is not None: click.echo(remote_cli.call_remote_text(remote, "ledger_close", arguments, by=actor)); return
        success = _run(service.close_issue(issue_id, reason, actor, resolved_by=resolved_by, force=force))

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 3635-3678
  symbol: `ledger_plan_fix`
  excerpt: |
    rows = _run(service.ready_work(kind=...))
    except WikiStoreBusy: rows = _load_ledger_snapshot(service.shared_root)
    parents = _spec_parent_ids(rows)
    plan = plan_fix_batch(rows, kind=..., severity=..., lane_override=..., parent_index_status=status)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  lines: 3368-3412
  symbol: `ledger_open`
  excerpt: |
    @remote_cli.remote_aware(proxied=True, tool="ledger_open")
    issue_id = _run(service.open_issue(title=..., body=..., kind=..., severity=..., discovered_from=..., about=list(about), actor="agent:cli"))

## Notes

- Other subcommands present (naming space): open, ready, list, show, claim, acknowledge, close, plan-fix, unclaim,
  retract-feedback, context, blockers, export, export-log, outbox {prepare,status,integrate}, import-log,
  rotate-log, sync, rebuild, ingest-sdd, compact, audit. A `jira` subgroup (`ledger jira push|status`) would not collide.
- `_run()` (cli.py:592) is the sync→async bridge used by every ledger command.
