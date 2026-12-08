# TASK-6205: `jira_export.push` — create Epics/Tasks, record links, finish closed issues

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6202, TASK-6203, TASK-6204
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, second task on `ledger/jira_export.py`. `push` executes the plan from `plan_sync`: it resolves
or creates one Epic per group, creates or matches one Task per issue, records each link in the ledger, and
finishes the Tasks of closed issues. It talks to Jira only through the `JiraWriter` protocol, so everything here
is tested with `FakeJira`.

---

## Scope

**Ladder**: R7 · reuses `LedgerService.list_issues` (`ledger/service.py:381`), `LedgerService.link_issue` (TASK-6202), `plan_sync` (TASK-6204) · est. 110 of the module's 280 LOC

- Add `push` and its private helpers to `jira_export.py`.
- Add the push tests and the two integration tests to `test_ledger_jira_export.py`.

**NOT in scope**: `JiraToolkitWriter` / `build_writer` (TASK-6206), the CLI (TASK-6207), concurrency, Jira
priority mapping, moving a Task when an issue's feature changes, closing Epics.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` | MODIFY | `push` + helpers |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` | MODIFY | push + integration tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import logging                                                        # stdlib
from typing import TYPE_CHECKING                                      # stdlib
from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload    # created by TASK-6202 (ledger/events.py)
# under TYPE_CHECKING only (the module uses `from __future__ import annotations`):
from parrot.knowledge.wiki.ledger.service import LedgerService        # verified: ledger/service.py:157
from parrot.sdd.config import JiraSyncSettings                        # created by TASK-6203 (sdd/config.py)
# tests — verified: packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:11-15
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
class LedgerService:
    async def open_issue(self, title: str, body: str, kind="bug", severity="minor",
                         discovered_from: str = "", about: list[str] | None = None) -> str:   # line 263
    async def list_issues(self, statuses=("open", "claimed"), *, kind=None, severity=None, about_prefix=None) -> list[dict]:  # line 381
        # rows carry feature_id: "spec:FEAT-900" as discovered_from gives feature_id "FEAT-900";
        # any other source (e.g. "unknown:source") gives None
    async def get_issue(self, issue_id: str) -> dict[str, Any] | None:   # line 427 — row + "body" (NO feature_id)
    async def close_issue(self, issue_id: str, reason: str, actor: str, resolved_by=None, force=False) -> bool:  # line 513
    async def link_issue(self, issue_id: str, link: IssueLinkedPayload, actor: str) -> bool:   # TASK-6202

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py  (TASK-6202)
class IssueLinkedPayload(BaseModel):
    system: Literal["jira"] = "jira"; key: str; parent_key: str | None = None; group: str; done: bool = False

# packages/ai-parrot/src/parrot/sdd/config.py  (TASK-6203)
class JiraSyncSettings(BaseModel):
    project: str; epic_issue_type: str = "Epic"; task_issue_type: str = "Task"; parent_field: str = "parent"
    done_statuses: list[str]; superseded_statuses: list[str] | None = None
    unassigned_epic_title: str = "Ledger — unassigned"; label_prefix: str = "ledger"

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py  (TASK-6204)
UNASSIGNED_GROUP; JiraSyncUnavailable; JiraWriter (find_by_label / create / finish)
SyncAction(issue_id, group, action, status, jira_key, parent_key); PushOutcome; PushReport(project, dry_run, epics, outcomes)
def group_label(prefix: str, group: str) -> str
def issue_label(prefix: str, issue_id: str) -> str
def plan_sync(rows, *, features=(), issue_ids=(), close_only=False) -> list[SyncAction]
```

### Does NOT Exist
- ~~`LedgerService.issues_by_feature`~~ / ~~`LedgerService.feature_issues`~~ — group rows yourself from `list_issues`.
- ~~`row["body"]` on `list_issues` rows~~ — the body comes from `service.get_issue(issue_id)["body"]`.
- ~~`writer.parent_field` handling in `push`~~ — `parent_field` is the writer's concern (TASK-6206); `push` passes `parent_key` only.
- ~~`asyncio.gather` over issues~~ — calls run one at a time (spec §7 Known Shortcuts).
- ~~`transition_issue_with_candidates`~~ (`parrot.flows.dev_loop`) — do not import it; the status fallback lives in the writer.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.list_issues",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.get_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.open_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.close_issue"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `push` never raises for a Jira or ledger error: each action's exception becomes an `error` outcome with
  `detail = str(exc)[:200]`, and the loop continues (AC8, AC15).
- `JiraSyncUnavailable` is the one exception to "continue": the current action is `error` and every remaining
  action with a non-`none` action is `skipped`.
- `dry_run=True` makes no writer call and no ledger write (AC9).
- The link is written right after the create or the match, before the next issue (spec §2 step 3).
- Actions with `action == "none"` produce no outcome.
- No Jira call inside a `ledger_transaction` — `push` only calls service methods, never `service.index` or `service.store` (AC17).

### References in Codebase
- `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:205-250` — per-issue outcome loop that never raises.

---

## Implementation Blueprint

### Steps (in order)
1. Add the imports and `logger` — *why*: `LedgerService` and `JiraSyncSettings` are type-only imports, so the module still loads without `parrot.sdd` cost at import time.
2. Add the private helpers — *why*: they keep `push` readable and are the only place text formats live.
3. Add `push` — *why*: the order (Epic → Task → link) and the error taxonomy are fixed by the spec.
4. Add the tests — *why*: every branch of `push` has a row in spec §4.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` (MODIFY)
```python
# 1) imports — add to the import block at the top of the file (it starts with `from __future__ import annotations`):
import logging
from typing import TYPE_CHECKING        # merge into the existing `from typing import ...` line

from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload

if TYPE_CHECKING:
    from parrot.knowledge.wiki.ledger.service import LedgerService
    from parrot.sdd.config import JiraSyncSettings

logger = logging.getLogger(__name__)

# 2) occurrences: 1 (verified after TASK-6204: grep -c '^def plan_sync(' jira_export.py)
# AFTER — append below the END of the `plan_sync` function (it is the last definition in the file at this point)
_ALL_STATUSES: Final[tuple[str, ...]] = ("open", "claimed", "closed", "superseded")


def _task_summary(row: Mapping[str, Any]) -> str:
    """Return ``[<12 hex>] <title>`` cut to 255 characters."""
    # FILL IN: f"[{issue_id without 'issue:'}] {title}"[:255]


def _task_description(row: Mapping[str, Any], body: str) -> str:
    """Return the Task description: the issue body, then kind, severity, discovered_from, about and the issue id."""
    # FILL IN: plain text, one "Label: value" line per field after the body; `about` joined with ", ".


def _finish_comment(row: Mapping[str, Any]) -> str:
    """Return the closing comment: ledger status, ``closed_reason``, ``resolved_by`` and ``closed_by`` when set."""
    # FILL IN: e.g. "Closed in the work ledger (closed).\nReason: ...\nResolved by: ..."; omit lines whose value is None.


async def _resolve_epic(
    group: str, known: dict[str, str], writer: JiraWriter, settings: JiraSyncSettings
) -> str:
    """Return the Epic key of ``group``, creating the Epic when Jira has none; cache it in ``known``.

    Raises:
        RuntimeError: More than one Jira issue carries the group label (ambiguous — nothing is created).
    """
    # FILL IN: if group in known -> return it. label = group_label(settings.label_prefix, group);
    #   matches = await writer.find_by_label(label): 1 -> use it; >1 -> RuntimeError naming the label and keys;
    #   0 -> await writer.create(issue_type=settings.epic_issue_type, summary=<see below>, description=<one line>,
    #        labels=[label], parent_key=None).
    #   Epic summary: settings.unassigned_epic_title for UNASSIGNED_GROUP, else f"[{group}] Ledger issues"
    #   # shortcut: no feature title, upgrade when the board is triaged by people who do not know the ids
    #   Store the key in `known[group]` before returning.


async def push(
    service: LedgerService,
    writer: JiraWriter | None,
    settings: JiraSyncSettings,
    *,
    features: Collection[str] = (),
    issue_ids: Collection[str] = (),
    close_only: bool = False,
    dry_run: bool = False,
    actor: str = "agent:ledger-jira",
) -> PushReport:
    """Create missing Epics/Tasks and finish the Tasks of closed issues; never raises for a Jira or ledger error.

    Args:
        service: The ledger to read issues from and record links in.
        writer: The Jira writer; may be ``None`` only when ``dry_run`` is true.
        settings: The ``jira`` block of ``sdd/config.json``.
        features: Limit the run to these groups.
        issue_ids: Limit the run to these canonical issue ids.
        close_only: Only finish Tasks; create nothing.
        dry_run: Report ``would-create`` / ``would-finish`` and call neither Jira nor the ledger writer.
        actor: Ledger actor recorded on the link events.

    Returns:
        The per-issue report. Issues that need no action are not listed.
    """
    rows = await service.list_issues(_ALL_STATUSES)
    by_id = {row["issue_id"]: row for row in rows}
    report = PushReport(project=settings.project, dry_run=dry_run)
    # Epic keys already known from link events of ANY issue (not only the filtered ones).
    known: dict[str, str] = {}
    for row in rows:
        link = row.get("jira") or {}
        if link.get("parent_key"):
            known.setdefault(link.get("group") or UNASSIGNED_GROUP, link["parent_key"])
    failed_groups: dict[str, str] = {}
    aborted: str | None = None
    # shortcut: sequential, upgrade when pushes of ~450 creates become routine
    for action in plan_sync(rows, features=features, issue_ids=issue_ids, close_only=close_only):
        if action.action == "none":
            continue
        # FILL IN (in this order), appending exactly one PushOutcome per action:
        #  a. aborted is not None            -> "skipped", detail = aborted.
        #  b. dry_run                        -> "would-create" / "would-finish" (jira_key = action.jira_key).
        #  c. action "create":
        #       group in failed_groups       -> "error", detail = failed_groups[group].
        #       epic = await _resolve_epic(...); on exception record failed_groups[group] and report "error".
        #       matches = await writer.find_by_label(issue_label(prefix, issue_id)):
        #         >1 -> "error" ("ambiguous: <keys>"); 1 -> key = it, outcome "linked-existing";
        #         0  -> body = (await service.get_issue(issue_id) or {}).get("body", ""); key = await writer.create(
        #               issue_type=settings.task_issue_type, summary=_task_summary(row),
        #               description=_task_description(row, body), labels=[issue_label(...)], parent_key=epic);
        #               outcome "created".
        #       then await service.link_issue(issue_id, IssueLinkedPayload(key=key, parent_key=epic, group=group), actor)
        #       and set report.epics[group] = epic.
        #  d. action "finish": statuses = (settings.superseded_statuses or settings.done_statuses) when
        #       action.status == "superseded" else settings.done_statuses;
        #       reached = await writer.finish(action.jira_key, statuses, _finish_comment(row));
        #       None -> "error", detail "no matching transition (tried: ...)";
        #       else link_issue(... IssueLinkedPayload(key=action.jira_key, parent_key=action.parent_key,
        #                                              group=<group stored on the link>, done=True) ...) -> "finished".
        #  e. wrap c/d in try/except: JiraSyncUnavailable -> "error" + set aborted = str(exc);
        #       any other Exception -> "error", detail = str(exc)[:200], logger.warning(...), continue.
        # Bounded by spec §2 Overview steps 1-4, AC1-AC3, AC6-AC9.
    return report
```
**Why this shape**: one ambiguous Epic must fail the whole group without retrying the search per issue
(`failed_groups`); the Epic key of a group is taken from any existing link first so a re-run makes no Epic search;
the `done=True` link keeps the group recorded on the first link (`row["jira"]["group"]`), because an issue's
`feature_id` can change after it was linked.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6204: grep -c '^def test_plan_filters' test_ledger_jira_export.py)
# AFTER — append below the END of `test_plan_filters`
# Add to the imports: Path (pathlib), LedgerIndex, LedgerLog, LedgerService, LedgerStore, SQLitePragmaPolicy,
#   JiraSyncSettings (parrot.sdd.config), IssueLinkedPayload, and `push`, `JiraSyncUnavailable` from jira_export.
@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """A LedgerService over an isolated temporary ledger root (same as test_ledger_list_issues.py)."""
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


@pytest.fixture
def settings() -> JiraSyncSettings:
    return JiraSyncSettings(project="PROJ")


async def _open(service: LedgerService, title: str, source: str = "spec:FEAT-900") -> str:
    return await service.open_issue(title, "body", "bug", "minor", source, [f"sym:a.py#{title}"])


async def test_push_creates_epic_once_per_group(service: LedgerService, settings: JiraSyncSettings) -> None:
    a, b = await _open(service, "one"), await _open(service, "two")
    jira = FakeJira()
    report = await push(service, jira, settings)
    assert sorted(o.outcome for o in report.outcomes) == ["created", "created"]
    epics = [i for i in jira.issues.values() if i["type"] == "Epic"]
    assert len(epics) == 1 and len(jira.issues) == 3
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert rows[a]["jira"]["parent_key"] == rows[b]["jira"]["parent_key"] == report.epics["FEAT-900"]
# FILL IN — one test per remaining spec §4 row for push:
#   test_push_reuses_epic_from_sibling_link, test_push_reuses_epic_found_by_label, test_push_ambiguous_epic_fails_group,
#   test_push_links_existing_task, test_push_unassigned_group (source "unknown:source"),
#   test_push_finish_marks_done, test_push_finish_superseded_statuses, test_push_finish_no_transition,
#   test_push_dry_run_calls_nothing (jira.calls == [] and no "jira" key afterwards), test_push_error_isolated,
#   test_push_unavailable_skips_rest (a FakeJira subclass whose create raises JiraSyncUnavailable),
#   test_push_then_close_then_push (third push returns no outcomes),
#   test_second_clone_does_not_duplicate (two `service` instances over two tmp dirs, ONE FakeJira).
```
**Why**: `test_push_parent_field_custom` from spec §4 belongs to TASK-6206 — `parent_field` is applied by the
toolkit writer, not by `push`.

### FILL IN checklist
- [ ] `jira_export.py::_task_summary`, `_task_description`, `_finish_comment` — text formats; bounded by spec §3 Module 3 docstring
- [ ] `jira_export.py::_resolve_epic` — bounded by spec §2 Overview step 1, AC6
- [ ] `jira_export.py::push` loop body — bounded by spec §2 steps 1-4, AC1-AC3, AC6-AC9
- [ ] `test_ledger_jira_export.py` — thirteen test bodies listed above

---

## Acceptance Criteria

- [ ] One Epic per group, one Task per open/claimed issue; a second push with no ledger change creates nothing (AC1)
- [ ] Issues with no feature go under one Epic titled `unassigned_epic_title` (AC2)
- [ ] Each created or matched Task is recorded through `link_issue`, keys only (AC3)
- [ ] Label search before every create; one match reused, more than one is an error and creates nothing (AC6)
- [ ] Closed/superseded linked issues are finished and marked `done`; later runs skip them (AC7)
- [ ] No reachable status → `error` "no matching transition", run continues (AC8)
- [ ] `dry_run` calls neither the writer nor `link_issue` (AC9); filters and `close_only` honoured (AC10)
- [ ] `ruff check` clean; validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py -q`

---

## Test Specification

The scaffold is the test block in the blueprint above.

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
9. **Close the task** with `parrot sdd task close TASK-6205 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6205
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 090686de0471bb7d0bdad78b7959bbf1c87a5986
- Closed at (UTC): 2026-12-08T01:55:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 2 (1 = kimi-k3, nova 404 model not found) · Duration: 280.8s · Tokens: 130938/27672 |
