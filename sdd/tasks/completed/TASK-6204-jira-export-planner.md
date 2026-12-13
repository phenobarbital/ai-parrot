# TASK-6204: `jira_export` — models, labels, `JiraWriter` protocol and the pure planner

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, first of three tasks on `ledger/jira_export.py`. This one creates the file with everything
that needs no I/O: the report models, the label helpers, the `JiraWriter` protocol and `plan_sync`, the pure
function that decides what to do with each issue row. `push` (TASK-6205) and the toolkit-backed writer
(TASK-6206) are added to the same file afterwards.

---

## Scope

**Ladder**: R7 · reuses `LedgerService.list_issues` row shape (`ledger/service.py:381`) · est. 110 of the module's 280 LOC

- Create `jira_export.py` with `UNASSIGNED_GROUP`, `JiraSyncUnavailable`, `JiraWriter`, `SyncAction`,
  `PushOutcome`, `PushReport`, `group_label`, `issue_label`, `plan_sync`.
- Create `test_ledger_jira_export.py` with the shared `FakeJira` and the planner tests.

**NOT in scope**: `push` (TASK-6205), `JiraToolkitWriter` / `build_writer` (TASK-6206), any import of
`parrot_tools`, any ledger write.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` | CREATE | models, labels, protocol, planner |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` | CREATE | `FakeJira` + planner tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from collections.abc import Collection, Mapping, Sequence   # stdlib (same names used at ledger/service.py:19)
from typing import Any, Final, Literal, Protocol            # stdlib
from pydantic import BaseModel, Field                       # verified: ledger/events.py:5
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
class LedgerService:
    async def list_issues(self, statuses: Sequence[str] = ("open", "claimed"), *, kind=None, severity=None,
                          about_prefix: str | None = None) -> list[dict[str, Any]]:   # line 381
# A row is a dict with: issue_id ("issue:<12 hex>"), title, status ("open"|"claimed"|"closed"|"superseded"),
#   kind, severity, acknowledged, discovered_from, about, claimed_by, closed_by, closed_reason, resolved_by,
#   fix_group_id, feature_id (str "FEAT-<NNN>" | None)
#   and — after TASK-6202 — an OPTIONAL "jira" dict {system, key, parent_key, group, done}, present only when linked.
# This task only reads rows as plain mappings; it imports nothing from service.py.
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.ledger.jira_export`~~ — created here.
- ~~`row["external"]`~~ — the row key is `jira`; `external` is the internal state key.
- ~~`row["group"]`~~ — the group is derived: `row.get("feature_id") or UNASSIGNED_GROUP`.
- ~~`parrot.knowledge.wiki.jira_sync`~~ as a base — that module is the Jira → wiki ingest, unrelated.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.list_issues"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- No module-level import of `parrot_tools`, `jira`, `parrot.sdd` or `LedgerService` in this task.
- `plan_sync` is pure: no I/O, no logging, input order preserved, one action per kept row.
- Names and fields are fixed by spec §2 Data Models and §3 Module 3.

---

## Implementation Blueprint

### Steps (in order)
1. Create the module with the block below — *why*: TASK-6205 and TASK-6206 attach to these names.
2. Fill in `plan_sync` — *why*: it is the single source of truth for "what would a push do", used by push, dry-run and status.
3. Create the test file with `FakeJira` and the planner tests — *why*: later tasks reuse `FakeJira` from this file.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` (CREATE)
```python
"""Ledger -> Jira sync (FEAT-986): one Epic per feature group, one Task per ledger issue."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any, Final, Literal, Protocol

from pydantic import BaseModel, Field

UNASSIGNED_GROUP: Final[str] = "unassigned"
_OPEN_STATUSES: Final[frozenset[str]] = frozenset({"open", "claimed"})
_CLOSED_STATUSES: Final[frozenset[str]] = frozenset({"closed", "superseded"})


class JiraSyncUnavailable(RuntimeError):
    """ai-parrot-tools / the ``jira`` package is not installed, or the JIRA_* credentials are rejected."""


class JiraWriter(Protocol):
    """The Jira writes the exporter needs. Tests inject a fake; production uses ``JiraToolkitWriter``."""

    async def find_by_label(self, label: str) -> list[str]:
        """Return the keys of the project's issues carrying ``label`` (empty when none)."""

    async def create(
        self, *, issue_type: str, summary: str, description: str, labels: list[str], parent_key: str | None
    ) -> str:
        """Create an issue and return its key."""

    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        """Comment, then try each status in order. Return the status reached, or ``None`` when none applied."""


class SyncAction(BaseModel):
    """What one push would do with one ledger issue."""

    issue_id: str
    group: str
    action: Literal["create", "finish", "none"]
    status: str
    jira_key: str | None = None
    parent_key: str | None = None


class PushOutcome(BaseModel):
    """What happened to one ledger issue during a push."""

    issue_id: str
    group: str
    outcome: Literal["created", "linked-existing", "finished", "would-create", "would-finish", "skipped", "error"]
    jira_key: str | None = None
    detail: str = ""


class PushReport(BaseModel):
    """The result of one ``ledger jira push``."""

    project: str
    dry_run: bool
    epics: dict[str, str] = Field(default_factory=dict)
    outcomes: list[PushOutcome] = Field(default_factory=list)


def group_label(prefix: str, group: str) -> str:
    """Return ``<prefix>-feature-<FEAT-ID>``, or ``<prefix>-unassigned`` for the unassigned group."""
    return f"{prefix}-{UNASSIGNED_GROUP}" if group == UNASSIGNED_GROUP else f"{prefix}-feature-{group}"


def issue_label(prefix: str, issue_id: str) -> str:
    """Return ``<prefix>-issue-<12 hex>`` (the ``issue:`` prefix stripped)."""
    return f"{prefix}-issue-{issue_id.removeprefix('issue:')}"


def plan_sync(
    rows: Sequence[Mapping[str, Any]],
    *,
    features: Collection[str] = (),
    issue_ids: Collection[str] = (),
    close_only: bool = False,
) -> list[SyncAction]:
    """Decide, without any I/O, what a push would do with each issue row.

    Args:
        rows: Issue rows as returned by ``LedgerService.list_issues`` (any status).
        features: Keep only these groups (``FEAT-<NNN>`` or ``"unassigned"``); empty keeps all.
        issue_ids: Keep only these canonical issue ids; empty keeps all.
        close_only: Never plan a ``create``.

    Returns:
        One action per kept row, in input order: ``create`` for an open/claimed row with no ``jira``
        link, ``finish`` for a closed/superseded row that is linked and not ``done``, else ``none``.
    """
    # FILL IN: for each row: group = row.get("feature_id") or UNASSIGNED_GROUP; apply both filters
    #   (a filter that is empty keeps everything; when both are given a row must pass both);
    #   link = row.get("jira") or {}; choose the action per the docstring (create -> "none" when close_only);
    #   carry jira_key=link.get("key"), parent_key=link.get("parent_key"). Bounded by spec §2 Overview and AC9-AC10.
```
**Why this shape**: the Protocol exists because core may not import `parrot_tools` at module level and the tests
need a fake — it is not an extension point, so add no other implementation hooks.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` (CREATE)
See `## Test Specification`.

### FILL IN checklist
- [ ] `jira_export.py::plan_sync` — body; bounded by spec §2 Overview, AC9, AC10
- [ ] `test_ledger_jira_export.py` — `FakeJira.finish` and the three planner test bodies

---

## Acceptance Criteria

- [ ] `plan_sync` yields `create` / `finish` / `none` exactly as the spec's planner rules state
- [ ] `close_only=True` never yields `create` (AC10)
- [ ] `features` (including `"unassigned"`) and `issue_ids` filter rows (AC10)
- [ ] Importing the module imports neither `parrot_tools` nor `jira` (AC13)
- [ ] `ruff check` clean on both files; validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py -q`

---

## Test Specification

```python
"""FEAT-986: ledger -> Jira exporter (planner, push, toolkit writer)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger import jira_export
from parrot.knowledge.wiki.ledger.jira_export import UNASSIGNED_GROUP, group_label, issue_label, plan_sync


class FakeJira:
    """In-memory JiraWriter: records calls, hands out PROJ-<n> keys, searchable by label."""

    def __init__(self) -> None:
        self.issues: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, Any]] = []
        self.finishable: bool = True
        self.fail_create_for: set[str] = set()   # summaries whose create raises RuntimeError

    async def find_by_label(self, label: str) -> list[str]:
        self.calls.append(("find_by_label", label))
        return [key for key, issue in self.issues.items() if label in issue["labels"]]

    async def create(self, *, issue_type: str, summary: str, description: str, labels: list[str],
                     parent_key: str | None) -> str:
        self.calls.append(("create", summary))
        if summary in self.fail_create_for:
            raise RuntimeError("boom")
        key = f"PROJ-{len(self.issues) + 1}"
        self.issues[key] = {"type": issue_type, "summary": summary, "description": description,
                            "labels": list(labels), "parent_key": parent_key, "status": "To Do", "comments": []}
        return key

    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        self.calls.append(("finish", key))
        # FILL IN: append the comment; when self.finishable set status to statuses[0] and return it, else return None


def _row(issue_id: str, status: str, feature_id: str | None = "FEAT-900", jira: dict | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"issue_id": issue_id, "title": f"T {issue_id}", "status": status, "feature_id": feature_id}
    if jira is not None:
        row["jira"] = jira
    return row


def test_labels() -> None:
    assert group_label("ledger", "FEAT-900") == "ledger-feature-FEAT-900"
    assert group_label("ledger", UNASSIGNED_GROUP) == "ledger-unassigned"
    assert issue_label("ledger", "issue:aaaaaaaaaaaa") == "ledger-issue-aaaaaaaaaaaa"


def test_plan_create_finish_none() -> None: ...           # FILL IN: 4 statuses x unlinked / linked / linked+done
def test_plan_close_only_never_creates() -> None: ...     # FILL IN
def test_plan_filters() -> None: ...                      # FILL IN: features incl. "unassigned", issue_ids
```
(`sys`, `pytest` and `jira_export` are imported for the tests TASK-6205 and TASK-6206 add; mark them `# noqa: F401`
if ruff flags them in this task.)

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
9. **Close the task** with `parrot sdd task close TASK-6204 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6204
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 80e70ec9c542d6667a9628ce39d5436dd65d3ed3
- Closed at (UTC): 2026-12-08T01:46:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 157.6s · Tokens: see seat roll-up |
