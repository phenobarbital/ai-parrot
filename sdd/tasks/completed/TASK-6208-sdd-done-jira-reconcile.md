# TASK-6208: `/sdd-done` — finish the Jira Tasks of the issues it closes

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6203
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5. `/sdd-done` closes the ledger issues a feature resolved by running
`parrot.sdd.scripts.close_resolved_issues`. After that close step, when `sdd/config.json` has a `jira` block,
the script must run the close-only Jira reconciliation for the issues it just closed — best-effort, never
failing `/sdd-done` (spec §8 U4).

The script reaches the ledger only through its injectable runner (`wikitoolkit ledger <args>`), so this task
depends on the *command line* `ledger jira push --close-only --json --actor <actor> --issue <id>…` — a contract
fixed by the spec — and not on the code of TASK-6204…6207. Its tests use the fake runner.

---

## Scope

**Ladder**: R7 · reuses the `close_resolved_issues` runner + report (`sdd/scripts/close_resolved_issues.py:155`) and `load_sdd_config` (`sdd/config.py:305`) · est. 35 LOC

- Add `CloseReport.jira` and `CloseReport.jira_detail`.
- Add `_reconcile_jira` and call it at the end of `close_resolved_issues`.
- Add tests to `tests/sdd_scripts/test_close_resolved_issues.py`.

**NOT in scope**: the `/sdd-done` command text and its twins (unchanged — spec §1 Non-Goals), importing
the exporter module, any change to the close rules or to `IssueOutcome`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | report fields, `_reconcile_jira`, call site |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | `FakeLedger` jira branch + four tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.config import SddConfigError, load_sdd_config
#   verified: packages/ai-parrot/src/parrot/sdd/config.py:21, :305  (NOT yet imported by the script — add it)
# already imported by the script — verified: close_resolved_issues.py:42-49
import argparse, json, re, subprocess
from pathlib import Path
from typing import Callable, Literal
from pydantic import BaseModel, Field
# test file — verified: tests/sdd_scripts/test_close_resolved_issues.py:11
from scripts.sdd.close_resolved_issues import _task_file, close_resolved_issues, collect_links
#   (`scripts/sdd/close_resolved_issues.py` is a shim that aliases the module to parrot.sdd.scripts.close_resolved_issues)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
LedgerRunner = Callable[[list[str]], subprocess.CompletedProcess]     # line 63 — receives the args AFTER `wikitoolkit ledger`
class IssueOutcome(BaseModel):                                        # line 66
    issue_id: str
    outcome: Literal["closed", "would-close", "skipped", "read-only", "error"]
class CloseReport(BaseModel):                                         # line 76
    feature_id: str | None
    base: str
    issues: list[IssueOutcome] = Field(default_factory=list)          # line 81 (last field)
def _parse_json(stdout: str) -> dict:                                 # line 143 — tolerates a banner before the JSON; raises ValueError
def _default_runner(args: list[str]) -> subprocess.CompletedProcess:  # line 151
def close_resolved_issues(*, worktree: Path, index_path: Path, base: str, feature_id: str | None = None,
                          actor: str = "agent:sdd-done", dry_run: bool = False,
                          changed_files: set[str] | None = None,
                          ledger: LedgerRunner = _default_runner) -> CloseReport:   # line 155
    # two `    return report`: line 188 (early exit, nothing linked) and line 251 (end of the function).
    # the loop's last statements: `outcome.outcome = "read-only" if ... else "error"` (249), `outcome.detail = err[:200]` (250)

# packages/ai-parrot/src/parrot/sdd/config.py
def load_sdd_config(root: Path | None = None) -> SddConfig   # reads <root>/sdd/config.json; defaults when the file is absent;
                                                             #   raises SddConfigError when it is invalid
SddConfig.jira: JiraSyncSettings | None                      # TASK-6203; None = sync not configured

# tests/sdd_scripts/test_close_resolved_issues.py
INDEX = "sdd/tasks/index/demo.json"; ISSUE_A = "issue:aaaaaaaaaaaa"   # lines 13-17
def _write(path: Path, text: str) -> None:                            # line 20
@pytest.fixture
def worktree(tmp_path: Path) -> Path:                                 # line 26 — has NO sdd/config.json
class FakeLedger:                                                     # line 51
    def __init__(self, issues: dict[str, dict], close_rc: int = 0, close_err: str = "") -> None:
    def __call__(self, args: list[str]) -> subprocess.CompletedProcess:
        # args[0] == "show" answers from self.issues; ANYTHING ELSE is recorded as a close:
        #   `self.closed.append(args)` (line 67) and returns close_rc / close_err
def _issue(status: str, *paths: str) -> dict:                         # line 71
def test_closes_only_when_both_keys_hold(worktree: Path) -> None:     # line 83 — the call shape to copy
def test_feature_without_links_is_a_no_op(tmp_path: Path) -> None:    # line 139
```

### Does NOT Exist
- ~~`CloseReport.jira`~~, ~~`_reconcile_jira`~~ — created here.
- ~~importing the exporter module (TASK-6204…6206) in this script~~ — forbidden; the push goes through the runner.
- ~~a `--feature` filter for the reconciliation~~ — it is scoped by `--issue`, because a closed issue may belong to
  another feature than the one being finished.
- ~~`wikitoolkit ledger jira reconcile`~~ — the command is `ledger jira push --close-only`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_close_resolved_issues.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#close_resolved_issues",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#CloseReport",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_parse_json",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_reconcile_jira` never raises. Catch `Exception` around the config load and the runner call.
- It runs only when `dry_run` is false and at least one outcome is `closed`.
- It never changes an `IssueOutcome`.
- `ledger jira push` exits 1 when a Task could not be finished but still prints its report: keep that report.

---

## Implementation Blueprint

### Steps (in order)
1. Add the import and the two report fields — *why*: `/sdd-done` prints the report as JSON, so the result must be in it.
2. Add `_reconcile_jira` — *why*: one helper holds the whole "never raises" contract.
3. Call it before the final `return report` — *why*: only issues closed in this run are reconciled.
4. Extend `FakeLedger` and add the tests.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# 1) occurrences: 1 (verified: grep -c 'from pydantic import BaseModel, Field' close_resolved_issues.py)
# AFTER — insert below `from pydantic import BaseModel, Field` (verified: close_resolved_issues.py:49), after one blank line
from parrot.sdd.config import load_sdd_config

# 2) occurrences: 1 (verified: grep -c '    issues: list\[IssueOutcome\] = Field(default_factory=list)' close_resolved_issues.py)
# AFTER — insert below `    issues: list[IssueOutcome] = Field(default_factory=list)` (verified: close_resolved_issues.py:81)
    #: FEAT-986 — parsed report of the close-only Jira reconciliation; ``None`` when it did not run.
    jira: dict | None = None
    #: Why the reconciliation did not run or failed (``""`` when it ran or is not configured).
    jira_detail: str = ""

# 3) occurrences: 1 (verified: grep -c '^def close_resolved_issues(' close_resolved_issues.py)
# BEFORE — insert above `def close_resolved_issues(` (verified: close_resolved_issues.py:155), two blank lines around
def _reconcile_jira(worktree: Path, closed: list[str], actor: str, ledger: LedgerRunner) -> tuple[dict | None, str]:
    """Finish the Jira Tasks of ``closed`` through ``ledger jira push --close-only`` (FEAT-986). Never raises.

    Args:
        worktree: Feature worktree root; its ``sdd/config.json`` decides whether the sync is configured.
        closed: Issue ids closed in this run.
        actor: Ledger actor passed to the push.
        ledger: Runs ``wikitoolkit ledger <args>``.

    Returns:
        ``(report, "")`` when the push printed a report; ``(None, "")`` when no ``jira`` block is configured;
        ``(None, detail)`` when the config is invalid or the push produced no parseable report.
    """
    try:
        if load_sdd_config(worktree).jira is None:
            return None, ""
        args = ["jira", "push", "--close-only", "--json", "--actor", actor]
        for issue_id in closed:
            args += ["--issue", issue_id]
        done = ledger(args)
        # FILL IN: try `_parse_json(done.stdout)` -> return (parsed, "");
        #   ValueError -> return (None, (done.stderr or done.stdout or "no output").strip()[:200]).
    except Exception as exc:  # noqa: BLE001 — /sdd-done must never fail on the Jira step
        return None, str(exc)[:200]

# 4) `    return report` occurs 2 times (lines 188 and 251). The one to change is the LAST, at the end of the
#    function, right after these two lines (verified: close_resolved_issues.py:249-251):
#        outcome.outcome = "read-only" if any(m in err.lower() for m in _READ_ONLY_MARKERS) else "error"
#        outcome.detail = err[:200]
#    Insert between them and `    return report` (4-space indent — outside the `for` loop):
    closed_ids = [o.issue_id for o in report.issues if o.outcome == "closed"]
    if closed_ids and not dry_run:
        report.jira, report.jira_detail = _reconcile_jira(worktree, closed_ids, actor, ledger)
```
**Why**: the early `return report` at line 188 is the "nothing linked" exit and must stay untouched. `--actor`
keeps the link events attributed to `/sdd-done`.

### `tests/sdd_scripts/test_close_resolved_issues.py` (MODIFY)
```python
# 1) occurrences: 1 (verified: grep -c '        self.closed.append(args)' test_close_resolved_issues.py)
# BEFORE — insert above `        self.closed.append(args)` (verified: test_close_resolved_issues.py:67)
        if args[0] == "jira":
            self.jira_calls.append(args)
            return subprocess.CompletedProcess(args, self.jira_rc, self.jira_out, "jira boom" if self.jira_rc else "")
#    and in FakeLedger.__init__ add, after `self.closed: list[list[str]] = []`:
        self.jira_calls: list[list[str]] = []
        self.jira_rc = 0
        self.jira_out = 'banner\n{"project": "NAV", "dry_run": false, "epics": {}, "outcomes": []}'

# 2) occurrences: 1 (verified: grep -c 'def test_feature_without_links_is_a_no_op(tmp_path: Path) -> None:' test_close_resolved_issues.py)
# BEFORE — insert above `def test_feature_without_links_is_a_no_op(tmp_path: Path) -> None:` (verified: :139), two blank lines around
def _with_jira_block(worktree: Path) -> None:
    _write(worktree / "sdd/config.json", json.dumps({"jira": {"project": "NAV"}}))


def test_close_runs_jira_reconcile(worktree: Path) -> None:
    """FEAT-986: closed issues are handed to `ledger jira push --close-only`."""
    _with_jira_block(worktree)
    ledger = FakeLedger({ISSUE_A: _issue("claimed", "pkg/a.py")})
    report = close_resolved_issues(
        worktree=worktree, index_path=Path(INDEX), base="origin/dev", changed_files={"pkg/a.py"}, ledger=ledger
    )
    assert ledger.jira_calls == [
        ["jira", "push", "--close-only", "--json", "--actor", "agent:sdd-done", "--issue", ISSUE_A]
    ]
    assert report.jira == {"project": "NAV", "dry_run": False, "epics": {}, "outcomes": []} and report.jira_detail == ""


def test_close_skips_jira_without_block(worktree: Path) -> None: ...             # FILL IN: no config file -> jira_calls == [], report.jira is None
def test_close_skips_jira_on_dry_run_or_no_close(worktree: Path) -> None: ...    # FILL IN: dry_run=True; and a run where nothing closes
def test_close_jira_failure_never_raises(worktree: Path) -> None: ...            # FILL IN: jira_rc=1 + jira_out="" -> jira None, "jira boom" in jira_detail,
                                                                                 #   the issue outcome is still "closed"; also invalid config JSON -> detail set
```
**Why**: without the new `jira` branch, `FakeLedger` would record the push as a close and break the existing
`ledger.closed` assertions.

### FILL IN checklist
- [ ] `close_resolved_issues.py::_reconcile_jira` — output parsing; bounded by AC14, AC15
- [ ] `test_close_resolved_issues.py` — three test bodies

---

## Acceptance Criteria

- [ ] With a `jira` block and at least one closed issue, the runner is called once with `jira push --close-only --json --actor <actor> --issue …` for exactly the closed ids (AC14)
- [ ] The parsed report lands in `CloseReport.jira` (AC14)
- [ ] No block, a dry run, or nothing closed → the runner is not called for `jira`
- [ ] A failing or unparseable push, or an invalid config, never raises and never changes an issue outcome (AC15)
- [ ] The existing tests of the file still pass unchanged
- [ ] `ruff check` clean; validation command passes

---

## Validation Commands

- `pytest tests/sdd_scripts/test_close_resolved_issues.py -q`

---

## Test Specification

The scaffold is the test block in the blueprint above. In a worktree run it with
`PYTHONPATH=packages/ai-parrot/src` from the worktree root (the test imports the `scripts/sdd` shim).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug wikitoolkit-ledger-sync-jira --feature-id FEAT-986`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix them with `PYTHONPATH=packages/ai-parrot/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6208 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6208
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 090686de0471bb7d0bdad78b7959bbf1c87a5986
- Closed at (UTC): 2026-12-08T01:55:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 329.7s · Tokens: n/a |
