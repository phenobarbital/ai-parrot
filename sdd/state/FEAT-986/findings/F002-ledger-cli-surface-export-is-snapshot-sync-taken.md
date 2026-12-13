---
id: F002
query_id: "Q012, Q023"
type: git_log + read
intent: "The existing `ledger export` command and the ledger click group (flag conventions)."
executed_at: 2026-12-07T20:21:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-002, FG-003]
---

# F002 — `wikitoolkit ledger` CLI: `export` is the issues.jsonl snapshot writer, `sync` is taken; ledger CLI history

## Summary

**[FC-002]** The `ledger` click group (`cli.py:3363`) already has 25+ subcommands. **`ledger export` exists** and means
"write the ledger snapshot to `--dest` (default `sdd/ledger/issues.jsonl`)" with `--no-reconcile`; it is
`remote_aware(proxied=False)` and calls `LedgerService.export_snapshot()`. A `--jira` flag on it would overload a
git-snapshot command with a network side-effect. **`ledger sync` is also taken** ("Sync the ledger index from
the event log", exit 2 on busy), so a Jira verb must not be named `sync` at the group level. `ledger close`
calls `service.close_issue(issue_id, reason, actor, resolved_by=, force=)` and has a remote-proxy path
(`remote_cli.call_remote_text(..., "ledger_close")`) — a Jira hook placed only in the CLI would miss MCP/remote
closes. `plan-fix` builds groups via `plan_fix_batch(rows, ..., parent_index_status=)` from `ready_work()`
(open+unclaimed only), falling back to `_load_ledger_snapshot()` when the index is busy.

**[FG-003]** 15 ledger-related commits to `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` in 60 days, in this order. FEAT-694 ledger-shared-event-log (2026-10-22) added `ledger/shared_log.py` and its CLI wiring. FEAT-758 ledger-outbox-integration (2026-10-28) is a durable outbox plus an integrator into dev, with review fixes in wiki-cli-fixes TASK-4895/4896 (2026-10-30: "redundant ledger closes never block delivery"). FEAT-633 parrot-installer (2026-11-02/03) added the noun-grouped `parrot sdd` CLI that re-mounts the `wikitoolkit ledger` group, and TASK-5120 ("ledger close/unclaim respect the claimant"). featgroup-ledger-issue TASK-5862 (2026-12-02) added the group-aware CLI. Separately, TASK-4296 added `ledger export --no-reconcile`, so `ledger export` is a snapshot exporter (wiki lane). Because `export` already means "snapshot to `sdd/ledger/issues.jsonl`", a `--jira` flag would overload it.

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

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
  symbol: `ledger CLI (git history)`
  excerpt: |
    5a4b9cd20f 2026-12-02 feat(featgroup-ledger-issue): TASK-5862
    2d8c9f942c 2026-12-01 feat(ledger-service-fixes-2): TASK-5799 — LedgerService.audit() reports an invalid cursor instead of raising
    cd54e4b7d7 2026-11-03 feat(parrot-installer): TASK-5120 — ledger close/unclaim respect the claimant
    3850087e56 2026-11-02 Juanfran feat(parrot-installer): FEAT-633 — parrot sdd installer + C30 noun-grouped CLI (TASK-5095..5099) (#1823)
    68d2fcf896 2026-10-30 fix(wiki-cli-fixes): TASK-4896 — outbox integrator cleanup and CLI error mapping
    152c5ad116 2026-10-30 feat(wiki-cli-fixes): TASK-4895 — redundant ledger closes never block delivery
    785b48c3f5 2026-10-28 feat(ledger-outbox-integration): TASK-4860 ; 3593d016d4 review fixes for FEAT-758
    7f25c24547 2026-10-22 feat(ledger-coder-feedback-fixes): TASK-4604 — ledger retract-feedback CLI

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/shared_log.py`
  excerpt: |
    267c66b240 2026-10-22 feat(ledger-shared-event-log): TASK-4416
      wiki/cli.py | 22 ++- ; ledger/service.py | 4 +- ; ledger/shared_log.py | 40 +++- ; tests/knowledge/wiki/test_ledger_shared_log.py | 28 +++

## Notes

**[FC-002]**
- Other subcommands present (naming space): open, ready, list, show, claim, acknowledge, close, plan-fix, unclaim,
  retract-feedback, context, blockers, export, export-log, outbox {prepare,status,integrate}, import-log,
  rotate-log, sync, rebuild, ingest-sdd, compact, audit. A `jira` subgroup (`ledger jira push|status`) would not collide.
- `_run()` (cli.py:592) is the sync→async bridge used by every ledger command.
**[FG-003]**
- Closes reach the ledger along several paths: CLI `ledger close` (claimant-checked, TASK-5120), `/sdd-done` (close_resolved_issues), outbox delivery (FEAT-758), and peer events merged from the shared log (FEAT-694). A "close → Jira transition" hook that sits only in the CLI `close` command would miss closes that arrive by the other three. Either the hook goes in `LedgerService.close` / the event-apply path, or the sync is reconciling (diff ledger state against Jira on each `--jira` run).
- [cross-lane: type=read, intent=read LedgerService.close + shared_log apply path to see where every close converges]
