# TASK-6246: `ledger jira push` — build the Jira client only when there is work; reject unknown ids

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6207
**Assigned-to**: unassigned

**Discovered-from**: `issue:6bc24eec4b78`
**Discovered-from**: `issue:4b681e1c210c`
**Discovered-from**: `issue:e5d815e93266`

---

## Context

FEAT-986's review filed these against the `ledger jira push` command (spec Module 4). They are folded in before
PR #2321 merges.

- `issue:4b681e1c210c` (minor), the CLI half: `ledger_jira_push` calls `build_writer(settings)` before anything
  is planned. This repository commits the `jira` block, so on a host without `JIRA_*` credentials EVERY
  `/sdd-done` close runs `ledger jira push --close-only --issue …`. The client cannot be built, and `/sdd-done`
  reports a `jira_detail` error even when none of the closed issues is linked to Jira, i.e. when there is nothing
  to finish. (The `_reconcile_jira` stderr half is TASK-6247.)
- `issue:e5d815e93266` (low), the CLI half: an unknown `--issue` id or a lower-case `--feature feat-986` prints
  `Nothing to do.` and exits 0, which hides the typo. (The `jira_export.py` half is TASK-6245.)

---

## Scope

- In `ledger_jira_push`: load the rows and plan with `plan_sync` FIRST. Build the writer only when at least one
  action is not `"none"` and `--dry-run` is not set. When nothing is pending, skip both `build_writer` and `push`
  and emit an empty `PushReport(project=settings.project, dry_run=dry_run)` through the existing text/JSON
  rendering (text: `Nothing to do.`, exit 0).
- Reject unknown issue ids: after `normalize_issue_id`, any id for which `service.get_issue(id)` returns `None`
  → `click.ClickException("unknown ledger issue id(s): <ids>")` (exit 1), before any Jira call.
- Normalize `--feature` case: a value matching `feat-<digits>` in any case becomes `FEAT-<digits>`; any spelling
  of `unassigned` becomes `unassigned`; other values pass through unchanged.
- Tests for all three behaviours.

**NOT in scope**: `jira_export.py` (TASK-6245); `close_resolved_issues.py` (TASK-6247); an error for an unknown
but well-formed feature group; the `status` subcommand.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `ledger_jira_push`: plan before building the writer, unknown-id error, feature case |
| `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py` | MODIFY | tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# cli.py:128 (module level, already imported)
from parrot.knowledge.wiki.ledger.service import LedgerService, normalize_issue_id
# inside ledger_jira_push (cli.py:3886, the existing lazy import — EXTEND it, keep it lazy):
from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, build_writer, push
#   add: PushReport, plan_sync   (both defined in jira_export.py: PushReport line 64, plan_sync line 83)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
def _ledger_jira_local_service() -> LedgerService:            # line 3841
def _render_jira_push(report: Any) -> str:                     # line 3848 — "Nothing to do." on no outcomes
def ledger_jira_push(features, issue_ids, close_only, dry_run, as_json, actor) -> None:  # line 3882
    #   writer = None if dry_run else build_writer(settings)  # line 3897 (occurrences: 1)
    #   report = _run(push(service, writer, settings, features=features,
    #                      issue_ids=[normalize_issue_id(issue_id) for issue_id in issue_ids], ...))  # line 3901-3911
def ledger_jira_status(features, as_json) -> None:            # line 3921 — reads rows with
    #   _run(service.list_issues(("open", "claimed", "closed", "superseded")))   # pattern to copy

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py
def plan_sync(rows, *, features=(), issue_ids=(), close_only=False) -> list[SyncAction]:  # line 83
class SyncAction(BaseModel): action: Literal["create", "finish", "none"]; ...            # line 43
class PushReport(BaseModel): project: str; dry_run: bool; epics = {}; outcomes = []     # line 64

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
async def get_issue(self, issue_id: str) -> dict[str, Any] | None:   # line 435 — None when unknown
def normalize_issue_id(raw: str) -> str:                               # line 127

# packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py
def service(tmp_path) -> LedgerService                     # fixture, line 52
def _local_cli(monkeypatch, service, jira) -> None         # line 63
def _seed(service) -> dict[str, str]                       # line 70
#   build_writer is patched as "parrot.knowledge.wiki.ledger.jira_export.build_writer" (line 129)
```

### Does NOT Exist
- ~~`plan_sync(..., writer=...)`~~ — `plan_sync` is pure; it takes rows only.
- ~~`LedgerService.issue_exists`~~ — use `get_issue(...) is None`.
- ~~`normalize_feature_id`~~ in `ledger/service.py` — write the small normalization inline (or as a private helper in `cli.py`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger_jira_push",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#plan_sync",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#PushReport",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.get_issue"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep every `jira_export` import lazy inside the command (`test_cli_module_does_not_eagerly_import_jira_export`).
- `push` re-reads the rows itself; reading them once more in the CLI to plan is fine (local SQLite).
- The `--json` output for "nothing pending" must still parse as a `PushReport`: `/sdd-done`'s `_reconcile_jira`
  parses it.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the lazy import with `PushReport, plan_sync`, which the plan-first path needs.
2. Normalize `features` and `issue_ids` once, near the top. Both the unknown-id check and `plan_sync`/`push` use them.
3. Reject unknown ids before building anything, so a typo fails fast with exit 1.
4. Plan, then build the writer only when an action is pending (issue 4b68).

### `cli.py` — `ledger_jira_push` (MODIFY)
```python
# replace the block from `try:\n        writer = None if dry_run else build_writer(settings)` (line 3896-3899)
# through the `report = _run(push(...))` call (line 3901-3911) with:
    wanted_features = tuple(_jira_feature_arg(feature) for feature in features)
    wanted_issues = [normalize_issue_id(issue_id) for issue_id in issue_ids]
    unknown = [issue_id for issue_id in wanted_issues if _run(service.get_issue(issue_id)) is None]
    if unknown:
        raise click.ClickException(f"unknown ledger issue id(s): {', '.join(unknown)}")
    rows = _run(service.list_issues(("open", "claimed", "closed", "superseded")))
    pending = any(
        action.action != "none"
        for action in plan_sync(rows, features=wanted_features, issue_ids=wanted_issues, close_only=close_only)
    )
    if not pending:
        report = PushReport(project=settings.project, dry_run=dry_run)
    else:
        try:
            writer = None if dry_run else build_writer(settings)
        except JiraSyncUnavailable as exc:
            raise click.ClickException(str(exc)) from exc
        report = _run(
            push(
                service,
                writer,
                settings,
                features=wanted_features,
                issue_ids=wanted_issues,
                close_only=close_only,
                dry_run=dry_run,
                actor=actor,
            )
        )

# new private helper, placed right above `@ledger_jira.command("push")`:
def _jira_feature_arg(raw: str) -> str:
    """Return ``FEAT-<n>`` for any-case ``feat-<n>``, ``unassigned`` for any-case ``unassigned``, else ``raw``."""
    # FILL IN: strip, case-fold the two known spellings; bounded by issue e5d8 (lower-case --feature)
```

### FILL IN checklist
- [ ] `_jira_feature_arg` — the normalization; `raw` returned unchanged for anything else

---

## Acceptance Criteria

- [ ] `ledger jira push --close-only --issue <closed issue with no Jira link>` exits 0, prints `Nothing to do.`
      and never calls `build_writer` (a patched `build_writer` that raises proves it).
- [ ] With `--json` in that case the output is a valid `PushReport` with `outcomes == []`.
- [ ] `ledger jira push --issue issue:000000000000` exits 1 naming the unknown id; no `build_writer` call.
- [ ] `--feature feat-986` acts on group `FEAT-986`, same as `--feature FEAT-986`.
- [ ] Existing tests in `test_cli_ledger_jira.py` still pass; `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py — additions (bodies FILL IN)

def test_cli_push_nothing_pending_never_builds_writer(service, monkeypatch) -> None:
    """build_writer patched to raise AssertionError; closed, unlinked issue; --close-only --issue → exit 0."""

def test_cli_push_nothing_pending_json_is_a_report(service, monkeypatch) -> None: ...

def test_cli_push_unknown_issue_fails(service, monkeypatch) -> None: ...

def test_cli_push_feature_is_case_insensitive(service, monkeypatch) -> None:
    """--dry-run --feature feat-<n> lists the same would-create actions as --feature FEAT-<n>."""
```

---

## Agent Instructions

Standard SDD flow (see `sdd/templates/task.md` § Agent Instructions). Feature slug: `wikitoolkit-ledger-sync-jira`.
Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`.

---

## Completion Note


- Task: TASK-6246
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 199b76d9c905665960f312b33b2ec89bb629e6e8
- Closed at (UTC): 2026-12-08T15:55:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 241.9s · Tokens: n/a |
