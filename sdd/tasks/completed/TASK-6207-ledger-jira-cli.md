# TASK-6207: `wikitoolkit ledger jira push|status` commands

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6206
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. The user-facing entry point: a `jira` subgroup under `wikitoolkit ledger` with `push` (create
Epics/Tasks, finish Tasks of closed issues) and `status` (a local report, no Jira call). `ledger export` and
`ledger sync` already mean other things and are not touched (spec §8 U1).

---

## Scope

**Ladder**: R7 · reuses the `ledger` group + `outbox` subgroup pattern (`wiki/cli.py:3363`, `:3827`) and the lazy-import pattern of `ingest-jira` (`wiki/cli.py:6660`) · est. 110 LOC

- Add `ledger_jira` group, `ledger_jira_push`, `ledger_jira_status` and one text renderer to `cli.py`.
- Create `test_cli_ledger_jira.py`.

**NOT in scope**: an MCP tool, a `parrot sdd` wrapper, remote-ledger support, changes to any existing command.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `ledger jira` group and two commands |
| `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py` | CREATE | CLI tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported at module level in cli.py:
import click, json
from parrot.knowledge.wiki.ledger.service import LedgerService, normalize_issue_id   # verified: wiki/cli.py:128
# LAZY, inside the command functions:
from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, build_writer, plan_sync, push  # TASK-6204..6206
from parrot.sdd.config import SddConfigError, load_sdd_config    # verified: packages/ai-parrot/src/parrot/sdd/config.py:21, :305
# tests — verified: packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py:15-26
from click.testing import CliRunner
from parrot.knowledge.wiki.cli import wiki
```
(`wiki/cli.py` = `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`.)

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
def _run(coro: Any) -> Any:                                   # line 592 — runs a coroutine from a click command
@wiki.group(name="ledger")
def ledger() -> None:                                         # lines 3363-3364
def ledger_close(issue_id, reason, actor, resolved_by, force) -> None:   # line 3610
    # remote = click.get_current_context().obj.get("remote")   -> not None when a remote ledger is selected
    # service = LedgerService.from_root()
@ledger.group("outbox")
def ledger_outbox() -> None:                                  # lines 3827-3828 — subgroup pattern
def ingest_jira(...):                                         # line 6618; lazy imports + ClickException mapping at 6660-6663

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py  (TASK-6204..6206)
def plan_sync(rows, *, features=(), issue_ids=(), close_only=False) -> list[SyncAction]   # SyncAction.action: create|finish|none
async def push(service, writer, settings, *, features=(), issue_ids=(), close_only=False, dry_run=False,
               actor="agent:ledger-jira") -> PushReport      # writer may be None only with dry_run=True
def build_writer(settings) -> JiraWriter                      # raises JiraSyncUnavailable
class PushReport(BaseModel): project: str; dry_run: bool; epics: dict[str, str]; outcomes: list[PushOutcome]
class PushOutcome(BaseModel): issue_id; group; outcome; jira_key; detail

# packages/ai-parrot/src/parrot/sdd/config.py
def load_sdd_config(root: Path | None = None) -> SddConfig    # line 305; raises SddConfigError; `.jira` is JiraSyncSettings | None (TASK-6203)

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
class LedgerService:
    @classmethod
    def from_root(cls, root: Path | None = None) -> "LedgerService"   # line 175
    async def list_issues(self, statuses=("open", "claimed"), ...) -> list[dict]   # line 381

# tests — packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py:62-65
def _local_cli(monkeypatch, service) -> None:
    monkeypatch.setattr("parrot.knowledge.wiki.remote_cli.remote_or_none", lambda path_=None: (None, None, None))
    monkeypatch.setattr(LedgerService, "from_root", classmethod(lambda cls, root=None: service))
```

### Does NOT Exist
- ~~`wikitoolkit ledger jira`~~ — created here. ~~`ledger export --jira`~~ — not added (spec §8 U1).
- ~~a module-level import of `jira_export` or `parrot.sdd.config` in `cli.py`~~ — both stay inside the functions (AC13).
- ~~`remote_cli.call_remote(..., "ledger_jira_push")`~~ — there is no remote tool; a remote ledger is refused.
- ~~`LedgerService.jira_status`~~ — status is computed in the command from `list_issues` + `plan_sync`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger_outbox",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger_close",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#_run",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.from_root",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Output goes through `click.echo` (no `print`). `--json` prints `report.model_dump_json(indent=2)` and nothing else on stdout.
- Exit code: 1 when any outcome is `error` (`raise SystemExit(1)` after printing), 0 otherwise.
- `--dry-run` builds no writer, so it works without credentials and without ai-parrot-tools.
- `status` needs neither the `jira` block nor credentials.
- Error messages (exact wording is asserted by tests): remote → `ledger jira is not supported with a remote ledger`;
  no block → `sdd/config.json has no "jira" block (FEAT-986); add {"jira": {"project": "<KEY>"}}`.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the block below above the `outbox` subgroup — *why*: it keeps the `ledger` subgroups together and the anchor is unique.
2. Fill in the two command bodies and the renderer.
3. Create the test file.

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '@ledger.group("outbox")' cli.py)
# BEFORE — insert above `@ledger.group("outbox")` (verified: cli.py:3827), two blank lines around
@ledger.group("jira")
def ledger_jira() -> None:
    """Sync ledger issue groups to Jira: one Epic per feature, one Task per issue (FEAT-986)."""


def _ledger_jira_local_service() -> LedgerService:
    """Return the local ledger, refusing a remote one."""
    if click.get_current_context().obj.get("remote") is not None:
        raise click.ClickException("ledger jira is not supported with a remote ledger")
    return LedgerService.from_root()


def _render_jira_push(report: Any) -> str:
    """Render a PushReport as one line per outcome plus a totals line."""
    # FILL IN: "<outcome>  <issue_id>  <group>  <jira_key or ->  <detail>" per outcome, then
    #   "Totals: created N, linked-existing N, finished N, ... (project <P>[, dry run])"; "Nothing to do." when empty.


@ledger_jira.command("push")
@click.option("--feature", "features", multiple=True, help="FEAT-<NNN> or 'unassigned'; repeatable.")
@click.option("--issue", "issue_ids", multiple=True, help="Ledger issue id; repeatable.")
@click.option("--close-only", is_flag=True, help="Only finish Tasks of closed issues; create nothing.")
@click.option("--dry-run", is_flag=True, help="Show the plan; call neither Jira nor the ledger.")
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
@click.option("--actor", default="agent:ledger-jira", show_default=True)
def ledger_jira_push(
    features: tuple[str, ...], issue_ids: tuple[str, ...], close_only: bool, dry_run: bool, as_json: bool, actor: str
) -> None:
    """Create missing Epics/Tasks and finish the Tasks of closed issues."""
    # Lazy imports: `wikitoolkit --help` must never pay for the exporter or the SDD config.
    from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, build_writer, push
    from parrot.sdd.config import SddConfigError, load_sdd_config

    service = _ledger_jira_local_service()
    # FILL IN: settings = load_sdd_config().jira  (SddConfigError -> ClickException(str(exc)));
    #   None -> ClickException with the "no jira block" message from Key Constraints;
    #   writer = None if dry_run else build_writer(settings)  (JiraSyncUnavailable -> ClickException(str(exc)));
    #   report = _run(push(service, writer, settings, features=features,
    #                      issue_ids=[normalize_issue_id(i) for i in issue_ids],
    #                      close_only=close_only, dry_run=dry_run, actor=actor));
    #   echo JSON or _render_jira_push(report); SystemExit(1) when any outcome is "error". Bounded by AC9-AC10, AC13.


@ledger_jira.command("status")
@click.option("--feature", "features", multiple=True, help="FEAT-<NNN> or 'unassigned'; repeatable.")
@click.option("--json", "as_json", is_flag=True, help="Print the counts as JSON.")
def ledger_jira_status(features: tuple[str, ...], as_json: bool) -> None:
    """Per group: linked, unlinked and pending-finish issue counts. Makes no Jira call."""
    from parrot.knowledge.wiki.ledger.jira_export import plan_sync

    service = _ledger_jira_local_service()
    rows = _run(service.list_issues(("open", "claimed", "closed", "superseded")))
    # FILL IN: actions = plan_sync(rows, features=features); per group count
    #   linked = actions whose jira_key is set, unlinked = action "create", pending_finish = action "finish".
    #   JSON shape: {"groups": {"<group>": {"linked": n, "unlinked": n, "pending_finish": n}}} (groups sorted);
    #   text: one line per group plus a totals line. Groups with all three counts at 0 are omitted. Bounded by AC11.
```
**Why this shape**: the refusal of a remote ledger is shared by both commands; `status` reuses the planner so it
can never disagree with what `push --dry-run` reports.

### `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py` (CREATE)
See `## Test Specification`.

### FILL IN checklist
- [ ] `cli.py::_render_jira_push` — text layout
- [ ] `cli.py::ledger_jira_push` — body; bounded by AC9, AC10, AC13
- [ ] `cli.py::ledger_jira_status` — body; bounded by AC11
- [ ] `test_cli_ledger_jira.py` — the marked test bodies

---

## Acceptance Criteria

- [ ] `wikitoolkit ledger jira push` and `status` exist and appear in `wikitoolkit ledger --help` (AC1, AC11)
- [ ] `--dry-run` builds no writer and lists every planned action (AC9); `--feature` / `--issue` / `--close-only` are passed through (AC10)
- [ ] No `jira` block, missing tools or rejected credentials → non-zero exit with a message naming the cause (AC13)
- [ ] Exit code 1 when any outcome is `error`
- [ ] `status` works with no `jira` block and makes no Jira call (AC11)
- [ ] `python -c "import parrot.knowledge.wiki.cli, sys; assert 'parrot.knowledge.wiki.ledger.jira_export' not in sys.modules"` passes (AC13)
- [ ] `ruff check` clean; validation commands pass

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_jira.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py -q`

---

## Test Specification

```python
"""FEAT-986: `wikitoolkit ledger jira push|status`."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy
from parrot.sdd.config import JiraSyncSettings, SddConfig


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


def _local_cli(monkeypatch: pytest.MonkeyPatch, service: LedgerService, jira: JiraSyncSettings | None) -> None:
    """Isolated ledger, no remote, and a config whose ``jira`` block is ``jira``."""
    monkeypatch.setattr("parrot.knowledge.wiki.remote_cli.remote_or_none", lambda path_=None: (None, None, None))
    monkeypatch.setattr(LedgerService, "from_root", classmethod(lambda cls, root=None: service))
    monkeypatch.setattr("parrot.sdd.config.load_sdd_config", lambda root=None: SddConfig(jira=jira))


def _seed(service: LedgerService) -> dict[str, str]:
    async def run() -> dict[str, str]:
        ids = {
            "a": await service.open_issue("A", "body", "bug", "minor", "spec:FEAT-900", ["sym:a.py#a"]),
            "b": await service.open_issue("B", "body", "bug", "minor", "unknown:source", ["sym:b.py#b"]),
        }
        return ids
    return asyncio.run(run())


def test_cli_push_requires_jira_block(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    _local_cli(monkeypatch, service, None)
    result = CliRunner().invoke(wiki, ["ledger", "jira", "push"])
    assert result.exit_code != 0 and 'no "jira" block' in result.output


def test_cli_push_dry_run_text_and_json(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(service)
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))
    def _no_writer(settings: Any) -> Any:
        raise AssertionError("dry run must not build a writer")
    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", _no_writer)
    result = CliRunner().invoke(wiki, ["ledger", "jira", "push", "--dry-run", "--json"])
    assert result.exit_code == 0, result.output
    # FILL IN: parse the JSON from the first "{" (a banner may precede it); two "would-create" outcomes, dry_run true.
    # FILL IN: same call without --json prints one line per outcome and a totals line.


def test_cli_push_exit_code_on_error(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None: ...
    # FILL IN: build_writer patched to return a writer whose create raises RuntimeError -> exit code 1.
def test_cli_push_unavailable(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None: ...
    # FILL IN: build_writer raises JiraSyncUnavailable("ai-parrot-tools ...") -> non-zero exit, message shown.
def test_cli_push_refuses_remote(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None: ...
    # FILL IN: remote_or_none returns a non-None remote the way test_cli_ledger_groups.py does for its remote tests.
def test_cli_status_counts(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None: ...
    # FILL IN: link issue "a" via service.link_issue(IssueLinkedPayload(key="PROJ-2", parent_key="PROJ-1", group="FEAT-900")),
    #   jira block None -> status --json gives FEAT-900 linked 1 and unassigned unlinked 1.
```
If a test in the same session imports `load_sdd_config` at module level before the patch, patch the name where the
command looks it up — the command imports it inside the function from `parrot.sdd.config`, so the patch above holds.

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
9. **Close the task** with `parrot sdd task close TASK-6207 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6207
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 9d88e6b8f68f07d5f7f81ee6b89cdef8715fa036
- Closed at (UTC): 2026-12-08T02:14:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (1 = kimi-k3, nova 404 model not found) · Duration: 459.7s · Tokens: n/a |
