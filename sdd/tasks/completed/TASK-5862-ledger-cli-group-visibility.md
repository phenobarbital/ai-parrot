# TASK-5862: Expose listing identifiers consistently through CLI and remote operations

**Feature**: FEAT-934 — Ledger Issue Group Visibility
**Spec**: `sdd/specs/featgroup-ledger-issue.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5860, TASK-5861
**Assigned-to**: unassigned

## Context

Implement spec §3 M3. The local CLI has its own row formatter while op_ledger_list currently emits structured data only. Both surfaces must expose the same identifiers without changing their JSON envelopes.

## Scope

- Import `render_issue_listing` into the existing CLI and ledger operation modules.
- Replace only the local successful text-rendering tail of `ledger_list`; retain decorators, filters, service call, JSON branch and busy handling.
- Return both shared human text and `{"issues": issues}` from `op_ledger_list`; preserve its input schema and error path.
- Test local CLI, operation and fake remote transport, including enriched fields and nullable values.

**NOT in scope**: new CLI options, remote fix execution, transport/input schema changes, planner/service modifications or normalizing the raw remote JSON envelope.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | Shared successful-text rendering |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py` | MODIFY | Human text and additive structured issue fields |
| `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py` | CREATE | Local/remote text, JSON and error regressions |

## Codebase Contract (Anti-Hallucination)

Reverified on 2026-12-02 against `b902eb1cf35f4fc93c3051bd958a191b90e8ac4d`. Existing anchors and counts were
checked from source; predecessor-created imports are explicitly labeled below.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import json
from pathlib import Path
from typing import Any, get_args
from unittest.mock import AsyncMock, MagicMock
import click
import pytest
from click.testing import CliRunner
from parrot.knowledge.wiki.cli import ledger, wiki
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3362,3439; existing CliRunner precedent packages/ai-parrot/tests/knowledge/wiki/test_cli_remote.py:4
from parrot.knowledge.wiki.ledger.events import IssueStatus
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:25
from parrot.knowledge.wiki.ledger.operations import LedgerListInput, op_ledger_list
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:69,151
from parrot.knowledge.wiki.operations import OperationResult
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/operations.py:35
from parrot.knowledge.wiki.ledger.service import LedgerService
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:150
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy, WikiStoreBusy
# isolated service fixture precedent: packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:9-25
from parrot.knowledge.wiki.project import WikiProjectConfig, WikiRemoteConfig, save_project_config
# remote config precedent: packages/ai-parrot/tests/knowledge/wiki/test_cli_remote.py:7-16
from parrot.knowledge.wiki.ledger.listing import render_issue_listing
# Dependency contract: TASK-5860 creates this import; verify after it lands.
```

### Existing Signatures to Use

- `ledger_list(statuses: tuple[str, ...], kind: str | None, severity: str | None, about_prefix: str | None, as_json: bool) -> None`: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3452`.
- Its remote branch at :3458 forwards unchanged arguments; text uses `remote_cli.call_remote_text`, JSON uses `remote_cli.call_remote`. Local JSON at :3486 wraps `issues`.
- `async op_ledger_list(service: LedgerService, params: LedgerListInput, **context: Any) -> OperationResult`: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:151`. Its existing private `_failed` at :88 preserves errors.
- `LedgerListInput` at :69 has statuses/all_statuses/kind/severity/about_prefix. `OperationResult` at `packages/ai-parrot/src/parrot/knowledge/wiki/operations.py:35` has text/data/is_error.
- The service fixture construction is verified at `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:17`; make an equivalent local fixture in the new test file, not a cross-test import.
- Fixture constructors: `LedgerIndex(store, log)` at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:163`, `LedgerLog(path: str)` at `ledger/log.py:41`, and `LedgerStore(db_path: str, wiki_name: str = "", *, read_only: bool = False, sqlite_policy: Optional[SQLitePragmaPolicy] = None, persistent_writer: bool = False)` at `ledger/store.py:31` (all paths under the same wiki source directory).
- Existing Pydantic fixture/config classes: `SQLitePragmaPolicy` at `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:279`, `WikiRemoteConfig` at `project.py:549`, and `WikiProjectConfig` at `project.py:590`. `save_project_config(root: Path, config: WikiProjectConfig) -> Path` is at `project.py:1125`; `WikiStoreBusy` is at `store.py:300`.
- `TASK-5861` supplies enriched result fields; the CLI does not compute them again.

### Does NOT Exist

A fix-group filter option on ledger list; normalized identical local/remote JSON envelopes; a remote plan-fix command; a second local metadata scan on remote requests.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger_list",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py#op_ledger_list",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py#LedgerListInput",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py#_failed",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/operations.py#OperationResult",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#wiki",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py#LedgerLog",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py#LedgerStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#SQLitePragmaPolicy",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#WikiStoreBusy",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#WikiRemoteConfig",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#WikiProjectConfig",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#save_project_config",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.list_issues",
    "sym:packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py#service"
  ]
}
```

## Implementation Notes

- Follow spec §2 and the task's acceptance criteria; preserve the fixed signatures and file ownership.
- Use only existing dependencies. Python changes use strict type hints, Google-style docstrings, black and ruff.
- Blueprint gaps are planning instructions only: remove every FILL IN and unimplemented stub from completed files.
- Parallelism: Consumes render_issue_listing from TASK-5860 and the enriched list_issues result implemented by TASK-5861. Owns cli.py, ledger/operations.py and one new transport test file; no overlap with service or workflow writers.
- No Delegation Contract is emitted: implementation and test bodies remain bounded blueprint work for the normal implementer.
- Keep validation logs in `artifacts/logs/FEAT-934/TASK-5862/`; do not commit logs.

## Implementation Blueprint

### Steps (in order)

1. Wire the shared formatter into the local text tail — because filtering, JSON and busy behavior already work and must stay intact.
2. Populate OperationResult.text beside existing data — because remote CLI text consumes the operation's human channel.
3. Exercise both transports over identical enriched rows and an isolated service — because a mocked CLI-only assertion would miss service or remote drift.
4. Add the spec §4 required subprocess end-to-end test in the same test file — because only the installed entry point proves the actual command's stdout meets the copyable identifier contract.

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)

```python
# Add to existing imports:
from parrot.knowledge.wiki.ledger.listing import render_issue_listing
# Function anchor: "def ledger_list("
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:3452; occurrences: 1 (grep -c -F).
# PRESERVE the callback signature, decorators and body through its JSON return.
# REPLACE only the for-issue loop and empty-list tail at current lines 3489–3495:
    click.echo(render_issue_listing(issues))
# FILL IN: update callback docstring to mention issue, group and feature IDs (AC1).
# The remote text/JSON branches and WikiStoreBusy branch remain unchanged.
```

**Why**: Reusing the formatter avoids a second rendering implementation while preserving remote delegation and existing JSON behavior.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py` (MODIFY)

```python
# Add to existing imports:
from parrot.knowledge.wiki.ledger.listing import render_issue_listing
# REPLACE callback at anchor:
# "async def op_ledger_list(service: LedgerService, params: LedgerListInput, **context: Any) -> OperationResult:"
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py:151; occurrences: 1 (grep -c -F).
async def op_ledger_list(service: LedgerService, params: LedgerListInput, **context: Any) -> OperationResult:
    """Return enriched ledger issues as consistent human text and structured data."""
    try:
        statuses = get_args(IssueStatus) if params.all_statuses else (params.statuses or ("open", "claimed"))
        issues = await service.list_issues(
            statuses, kind=params.kind, severity=params.severity, about_prefix=params.about_prefix
        )
        return OperationResult(text=render_issue_listing(issues), data={"issues": issues})
    except Exception as exc:
        return _failed(exc)
# FILL IN: complete Google-style Args/Returns docs without changing the existing signature.
```

**Why**: The operation is already the transport-neutral boundary. No MCP schema or server edit is needed.

### `packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py` (CREATE)

```python
"""FEAT-934 local and remote ledger identifier contracts."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from click.testing import CliRunner

from parrot.knowledge.wiki.cli import ledger, wiki
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.operations import LedgerListInput, op_ledger_list
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.project import WikiProjectConfig, WikiRemoteConfig, save_project_config
from parrot.knowledge.wiki.store import SQLitePragmaPolicy, WikiStoreBusy


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """Return an isolated temporary ledger, matching the existing service fixture."""
    # FILL IN: construction from verified service fixture; no real checkout storage.
    raise NotImplementedError


def test_local_text_and_json(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep local text identifiers and structured nulls consistent with real listings."""
    # FILL IN: seed with asyncio.run; patch from_root; invoke CliRunner outside a running loop.
    raise NotImplementedError


async def test_operation_text_and_data(service: LedgerService) -> None:
    """Expose the same human text and additive rows through OperationResult."""
    # FILL IN: real seeded service, filters/all statuses, exact text and data.
    raise NotImplementedError


def test_remote_text_and_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Forward remote text and raw MCP JSON without touching local storage."""
    # FILL IN: fake remote config/transport; assert local from_root is never called.
    raise NotImplementedError


def test_empty_and_busy_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve empty and busy messages in the local CLI."""
    # FILL IN: AsyncMock list_issues with [] and WikiStoreBusy; check exits and text.
    raise NotImplementedError


async def test_operation_error() -> None:
    """Preserve is_error and exception text when the service fails."""
    # FILL IN: mocked failure through op_ledger_list; AC4.
    raise NotImplementedError


def test_wikitoolkit_ledger_list_end_to_end(tmp_path: Path) -> None:
    """Run the installed command and independently parse identifiers against seeded facts."""
    # FILL IN: real temporary project/config/ledger/indexes; spec §4 E2E fixture.
    # FILL IN: resolve wikitoolkit; subprocess.run with cwd/env, capture_output/text,
    # timeout=60; absolute checkout PYTHONPATH; no service/renderer/CLI mocks.
    # FILL IN: parse every stdout row independently; compare IDs/features to seeds
    # and groups to real plan-fix --json; exercise filters/all statuses/JSON/empty.
    # FILL IN: persist command/results and parser diagnostics in the task log dir.
    raise NotImplementedError
```

**Why**: The real-service tests consume TASK-5861's additive fields; fake transport tests prohibit local fallback and verify the existing remote envelope.

### FILL IN checklist

- [ ] CLI callback documentation without changing its flags or error branches (AC1).
- [ ] Operation docstrings and human/data consistency (AC2).
- [ ] Local/remote and failure regression bodies (AC3–AC5).
- [ ] Real-command subprocess fixture, independent stdout parser and evidence (AC6).

## Acceptance Criteria

- [ ] AC1: Local text displays full issue/group/feature IDs and the shared hint; callback signature, filters, empty and busy behavior remain compatible.
- [ ] AC2: op_ledger_list returns the shared text alongside enriched data; input schema and exception handling are unchanged.
- [ ] AC3: Local JSON is {issues: [...]} while remote JSON retains its raw MCP envelope with structuredContent.issues.
- [ ] AC4: Remote paths do not read local ledger/index storage; local busy output and operation is_error behavior are preserved.
- [ ] AC5: New transport tests pass, with black/ruff clean on changed Python files.
- [ ] AC6: `test_wikitoolkit_ledger_list_end_to_end` executes the real `wikitoolkit ledger list` command against a nonempty isolated ledger and satisfies every spec §4 Required CLI End-to-End Validation assertion. Missing executable, timeout, nonzero exit, malformed/incomplete rows or mismatched identifiers fail the test; no skipped fixture or mocked command qualifies. Capture command/output/parser evidence in the task log directory.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py -q`

## Test Specification

Seed connected open issues from different features plus claimed/closed rows and unknown provenance. Assert exact identifiers and optional hint across local text and op_ledger_list. Fake both call_remote_text and call_remote, preserve the raw structuredContent envelope and exact forwarded filters, and fail if local from_root runs. Assert empty list, WikiStoreBusy local message and operation exception handling; no real remote calls.

Additionally implement the required real subprocess scenario from spec §4 in this
same file. Use `save_project_config` for a local-only temporary project and
`LedgerService.from_root(tmp_path)` for seeding its own ledger; create task/review
ownership indexes below that temporary root. The CLI entry point is verified at
`packages/ai-parrot/pyproject.toml:218` (`parrot.launcher:main_wikitoolkit`), whose
loader is at `packages/ai-parrot/src/parrot/launcher.py:391`.
`LedgerService.from_root` at `ledger/service.py:168` resolves CWD and the effective
project configuration; the temporary config must resolve storage inside the
fixture. Resolve the installed executable with `shutil.which`, use stdlib
`subprocess.run` in this synchronous test with a 60-second timeout, and set
absolute feature-checkout source paths in the child environment. Parse stdout
independently with `re`/`json`, not `render_issue_listing` or an expected list
obtained from the same rendering path. Compare the seeded issue/feature map and
fresh unfiltered plan membership; assert default, filtered, all-status, JSON and
empty-result behavior. The full-file Validation Command above collects this
test, so passing in-process transport checks alone cannot complete this task.



## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug featgroup-ledger-issue --feature-id FEAT-934`; do not implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/featgroup-ledger-issue.json`.
3. Reverify existing anchors and predecessor-created imports before editing. Report scope/contract drift before expanding files.
4. Implement only declared targets from the blueprints; preserve unrelated changes.
5. Activate the shared environment and set `PYTHONPATH=packages/ai-parrot/src` when testing from a worktree so imports resolve to that branch.
6. Run the Validation Commands and the task's additional content/asset checks; apply black and ruff to changed Python files.
7. Commit only task implementation files. Complete via `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
8. Let finalization own the Completion Note and active-to-completed move; inspect and commit the resulting SDD state. Never manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5862
- Feature: featgroup-ledger-issue
- Implementation SHA: 14ed60d87aa378172d7aec7fa3c3eda618e021ab
- Closed at (UTC): 2026-12-02T14:42:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 1276.8s · Tokens: n/a |
