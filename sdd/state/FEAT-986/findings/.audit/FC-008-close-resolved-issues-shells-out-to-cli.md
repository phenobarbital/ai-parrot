---
id: FC-008
query_id: Q020
type: grep
intent: "close_resolved_issues script location and how /sdd-done closes ledger issues."
executed_at: 2026-12-07T20:32:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-008 — /sdd-done closes ledger issues by shelling out to `wikitoolkit ledger close`; closing must never fail /sdd-done

## Summary

`parrot.sdd.scripts.close_resolved_issues` (277 lines; also wired in `parrot/sdd/cli.py`) is the `/sdd-done` close
step: it links issues to a feature (task `**Discovered-from**: issue:<id>` or spec frontmatter citing `issue:<id>`),
applies the two-key rule (all linked tasks `done`+`verified`, and an `about` file in the feature diff), then runs
`wikitoolkit ledger <args>` via `subprocess.run` (`_default_runner`). Its contract: "a ledger write failure is
reported per issue (`read-only` ...), never raised — closing is bookkeeping and must not fail `/sdd-done`."
Because it goes through the CLI → `LedgerService.close_issue()`, a Jira close attached at the service (or CLI)
level would also fire on /sdd-done closes; it must inherit the same never-raise, report-per-issue contract.

## Citations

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
  lines: 155-176
  symbol: `close_resolved_issues`
  excerpt: |
    def close_resolved_issues(...):
        ledger: Runs ``wikitoolkit ledger <args>``; injectable for tests.

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: n/a
  symbol: `close_resolved_issues reference`
  excerpt: |
    (grep hit: parrot/sdd/cli.py references close_resolved_issues — the `parrot sdd` wiring of the same step)

## Notes

- Other closers: `/sdd-fix` (Fast lane `ledger close --resolved-by`), MCP `ledger_close` tool
  (`parrot_tools/wiki/tools.py#LedgerCloseTool`), remote-proxied CLI. A reconciling `push` that compares ledger status to
  Jira status catches closes from every path, including ones made while Jira was unreachable.
