# TASK-6245: `jira_export` — transition before commenting, keep the created key, clean Task input

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6205, TASK-6206
**Assigned-to**: unassigned

**Discovered-from**: `issue:1b2bd45d3145`
**Discovered-from**: `issue:d3d87f3ca53e`
**Discovered-from**: `issue:40acb644ea65`
**Discovered-from**: `issue:402a379c393b`
**Discovered-from**: `issue:b476e1a83d11`
**Discovered-from**: `issue:9f2568ec65e5`
**Discovered-from**: `issue:c1b0085619cb`
**Discovered-from**: `issue:6c33836fdab3`
**Discovered-from**: `issue:50acc4b51570`
**Discovered-from**: `issue:e5d815e93266`

---

## Context

FEAT-986's own review filed these ledger issues against `jira_export.py`. They are folded into the feature
before PR #2321 merges.

- `issue:6c33836fdab3` (major): `JiraToolkitWriter.finish` comments first and transitions second, and `push`
  records `done: true` only on success. A Task that cannot reach any status (e.g. moved to Closed by hand) gets
  one more close comment on EVERY push (the review probe saw 3 runs → 3 comments). A transition that fails with a
  client error (HTTP 400, e.g. the transition screen requires a field) is not a `ValueError`, so the remaining
  statuses are never tried. The spec was amended for this (§2 step 4 "Finish", Module 3 writer mapping, AC7,
  AC8): **transition first, comment only once a status is reached, HTTP 400 = try the next status.**
- `issue:50acc4b51570` (minor): in `push`, when `service.link_issue` raises after `writer.create`, the generic
  `except` reports `jira_key=action.jira_key`, which is `None` for a create. The report then hides the Jira key
  that was just created. A `False` return from `link_issue` is ignored and the issue is still reported `created`.
- `issue:e5d815e93266` (low), the `jira_export.py` half: `_task_summary` keeps newlines (Jira rejects a
  multi-line summary); `_task_description` has no length cap; the toolkit's `JIRA_DEFAULT_COMPONENTS` /
  `JIRA_DEFAULT_DUE_DATE_OFFSET` / `JIRA_DEFAULT_ESTIMATE` defaults also land on the Epics the sync creates.
  (The CLI half of this issue is TASK-6246.)

---

## Scope

- Rewrite `JiraToolkitWriter.finish`: walk `statuses` in order with `jira_transition_to`. A `ValueError` → next
  status. An exception whose `status_code == 400` → log at info, next status. After the first status that is
  reached, call `jira_add_comment(key, comment)` once and return that status. Return `None` (and comment
  nothing) when no status is reached. Auth failures still become `JiraSyncUnavailable`; any other error
  propagates.
- Update the `JiraWriter.finish` Protocol docstring to the new order.
- In `push`: keep the created/linked Task key visible in the error outcome when anything after `writer.create`
  fails, and treat `link_issue(...) is False` as an `error` outcome at BOTH `link_issue` call sites (create branch
  and finish branch). Do not record a `created`/`linked-existing`/`finished` outcome in that case.
- `_task_summary`: collapse every run of whitespace (newlines included) in the title into one space before the
  255-character cut.
- `_task_description`: cap the result at `_DESCRIPTION_LIMIT = 32000` characters. Truncate the BODY, never the
  metadata block, and mark the cut.
- `JiraToolkitWriter.create`: when `issue_type == self._settings.epic_issue_type`, pass `components=[]`,
  `due_date=""` and `original_estimate=""` to `jira_create_issue`. The toolkit applies its `JIRA_DEFAULT_*` values
  only when these are `None` and drops falsy values from the payload, so the Epic gets none of them. Tasks keep
  the defaults.
- Update the `FakeJira` test double so it comments only when a status is reached, update
  `test_toolkit_writer_calls` for the new call order, and add the tests in "Test Specification".

**NOT in scope**: the `ledger jira push` CLI (TASK-6246); `close_resolved_issues.py` (TASK-6247); changing the
`JiraWriter` Protocol's signatures; `PushOutcome`/`PushReport` fields; `parrot_tools/jiratoolkit.py` (no change there).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` | MODIFY | finish order, 400 handling, created key, False link, summary/description/Epic defaults |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` | MODIFY | FakeJira order, updated + new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported at the top of jira_export.py — add nothing new
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol      # jira_export.py:7
from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload   # jira_export.py:11
logger = logging.getLogger(__name__)                                  # jira_export.py:17
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py
class JiraWriter(Protocol):                                                     # line 28
    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:  # line 39
class PushOutcome(BaseModel):                                                   # line 54
    issue_id: str; group: str; outcome: Literal[...]; jira_key: str | None = None; detail: str = ""
def _task_summary(row: Mapping[str, Any]) -> str:                               # line 139
def _task_description(row: Mapping[str, Any], body: str) -> str:                # line 146
async def push(service, writer, settings, *, features=(), issue_ids=(), close_only=False,
               dry_run=False, actor="agent:ledger-jira") -> PushReport:          # line 207
    #   row = by_id[action.issue_id]                                            # line 273, then `try:`
    #   create branch: task_key = await writer.create(...)                      # line 321
    #                  await service.link_issue(...)                            # line 329
    #   finish branch: await service.link_issue(... done=True ...)              # line 362
    #   generic handler: except Exception as exc:  # noqa: BLE001              # line 394
def _is_auth_failure(exc: BaseException) -> bool:                              # line 418
class JiraToolkitWriter:                                                         # line 423
    self._toolkit; self._settings                                               # line 426-428
    async def create(self, *, issue_type, summary, description, labels, parent_key) -> str:  # line 452
    async def finish(self, key, statuses, comment) -> str | None:               # line 479

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:531
async def link_issue(self, issue_id: str, link: IssueLinkedPayload, actor: str) -> bool:
    # True when appended; False (nothing appended) when the issue does not exist

# packages/ai-parrot/src/parrot/sdd/config.py:56
epic_issue_type: str = "Epic"   # field of JiraSyncSettings

# packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:2690 — JiraToolkit.jira_create_issue(..., components=None,
#   due_date=None, original_estimate=None, ...): applies default_components / default_due_date_offset /
#   default_estimate only when the argument `is None` (lines 2761-2772), and sets issue_fields only
#   `if components:` / `if due_date:` / `if original_estimate:` (lines 2837-2851).
# packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:2371 — jira_transition_to(issue, target_status, ...):
#   returns without a transition when the issue is already in target_status; ValueError when the walk stalls.

# packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py
class FakeJira:                  # line 33 — .issues, .calls, .finishable, .fail_create_for; finish() at line 70
def _stub_toolkit() -> MagicMock:  # line 551
async def test_toolkit_writer_calls(settings)  # line 560 — asserts the OLD order; must be updated
class _ClientError(Exception):   # line 671 — carries .status_code; reuse it for HTTP 400
```

### Does NOT Exist
- ~~`jira.exceptions.JIRAError` import in `jira_export.py`~~ — do NOT import `jira`; detect HTTP 400 with
  `getattr(exc, "status_code", None) == 400`, the same duck-typing `_is_auth_failure` uses for 401
  (`test_import_does_not_load_parrot_tools_or_jira` guards this).
- ~~`JiraToolkit.jira_create_issue(..., apply_defaults=False)`~~ — no such switch; pass the empty values.
- ~~`PushOutcome.created_key`~~ — not a field; use `jira_key`.
- ~~`LedgerService.link_issue` raising for an unknown issue~~ — it returns `False`.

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
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#JiraToolkitWriter.finish",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#JiraToolkitWriter.create",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#push",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#_task_summary",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#_task_description",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.link_issue"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `push` must still never raise for a Jira or ledger error (only the `writer is None` `ValueError`).
- A comment failure AFTER a reached status propagates out of `finish`. `push` reports `error` and records no
  `done` link, so the next push retries: `jira_transition_to` is a no-op on an issue already in that status, and
  the comment is then posted once. Do not swallow it.
- Keep `finish`'s auth mapping (`JiraSyncUnavailable`) for both the transition and the comment calls.

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite `JiraToolkitWriter.finish`, so that a Task that never reaches a status is never commented (issue 6c33).
2. Update the Protocol docstring at line 39, because the spec's interface skeleton now documents the new order.
3. Make the created key survive in `push`, so the report names the ticket that exists in Jira (issue 50ac).
4. Clean `_task_summary` / `_task_description` and suppress Epic defaults (issue e5d8).
5. Update `FakeJira.finish` and `test_toolkit_writer_calls`, then add the new tests. The existing tests encode
   the old order.

### `jira_export.py` — `JiraToolkitWriter.finish` (MODIFY)
```python
# occurrences: 2 (verified: grep -cxF '    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:')
# Edit the SECOND one (line 479, inside JiraToolkitWriter, right below `create`); the first (line 39) is the Protocol.
    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        """Try each status in order; comment the issue only once one is reached. Return that status, or ``None``.

        A ``ValueError`` (no path to the status) or a client error with HTTP 400 (e.g. the transition screen
        requires a field) moves on to the next status. Nothing is commented when no status is reached, so a Task
        that cannot be finished is not commented again on every push.

        Raises:
            JiraSyncUnavailable: Jira rejected the credentials.
        """
        try:
            for status in statuses:
                try:
                    await self._toolkit.jira_transition_to(key, status)
                except ValueError:
                    continue
                except Exception as exc:
                    if getattr(exc, "status_code", None) != 400:
                        raise
                    logger.info("Transition of %s to %r refused (HTTP 400): %s", key, status, exc)
                    continue
                await self._toolkit.jira_add_comment(key, comment)
                return status
        except Exception as exc:
            if _is_auth_failure(exc):
                raise JiraSyncUnavailable(str(exc)) from exc
            raise
        return None
```
**Why**: this is the order the amended spec fixes (§2 step 4, AC7/AC8). 400 is handled inside the loop because
only that status failed, not the run.

### `jira_export.py` — Protocol docstring (MODIFY)
```python
# line 40, the docstring right below the FIRST `async def finish(...)` (line 39, class JiraWriter):
        """Try each status in order; comment once one is reached. Return that status, or ``None``."""
# FILL IN: keep the Protocol's existing indentation; change only the docstring text.
```

### `jira_export.py` — `push` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '        row = by_id[action.issue_id]')  line 273
# AFTER that line, before the `try:` that follows it:
        task_key: str | None = None
# create branch — replace the bare call at line 329 (occurrences: 1, 16-space indent)
                linked = await service.link_issue(
                    action.issue_id,
                    IssueLinkedPayload(key=task_key, parent_key=epic_key, group=action.group),
                    actor,
                )
                if not linked:
                    # FILL IN: append PushOutcome(outcome="error", jira_key=task_key,
                    #   detail=f"{task_key} exists in Jira but the link could not be recorded: unknown ledger issue")
                    #   and `continue` — bounded by issue 50ac; no `created`/`linked-existing` outcome
                    ...
# finish branch — the call at line 362 (occurrences: 1, 20-space indent): same treatment, jira_key=action.jira_key.
# generic handler at line 394 (occurrences: 1) — report the key that exists in Jira:
                    jira_key=action.jira_key or task_key,
```
**Why**: `task_key` is assigned by `writer.create(...)` (line 321) or by the label match. Pre-declaring it per
iteration lets the generic handler name the Task when `link_issue` raises after the create.

### `jira_export.py` — `_task_summary` / `_task_description` / `create` (MODIFY)
```python
# near the other module constants (after _CLOSED_STATUSES, line 21):
_DESCRIPTION_LIMIT: Final[int] = 32000  # Jira rejects descriptions over 32,767 characters

# _task_summary — replace line 142 (occurrences: 1):
    title = " ".join(str(row.get("title") or "").split())

# _task_description — after `stripped_body = body.strip()` (line 158, occurrences: 1):
    # FILL IN: when len(stripped_body) + len(meta) + 2 > _DESCRIPTION_LIMIT, cut stripped_body so the total fits,
    #   ending it with "\n[… truncated; the full text is in the ledger issue]" — bounded by: meta is never cut,
    #   the result is never longer than _DESCRIPTION_LIMIT

# JiraToolkitWriter.create — before `if parent_key is not None:` (line 463, occurrences: 1):
        if issue_type == self._settings.epic_issue_type:
            # The toolkit applies JIRA_DEFAULT_COMPONENTS / _DUE_DATE_OFFSET / _ESTIMATE only to None arguments.
            kwargs.update(components=[], due_date="", original_estimate="")
```

### FILL IN checklist
- [ ] `push` — `link_issue(...) is False` → `error` outcome with the key, at both call sites; bounded by issue 50ac
- [ ] `_task_description` — body truncation with marker; bounded by `_DESCRIPTION_LIMIT`, meta intact
- [ ] Protocol docstring text only

---

## Acceptance Criteria

- [ ] With no reachable status, three consecutive pushes post **zero** comments and report `error` each time.
- [ ] A transition raising an error with `status_code == 400` moves on to the next status. If a later status is
      reached, the Task is commented once and that status is returned.
- [ ] `JiraToolkitWriter.finish` calls are, in order: `jira_transition_to` … then a single `jira_add_comment`.
- [ ] When `link_issue` raises after a create, the `error` outcome's `jira_key` is the created key. When it
      returns `False`, the outcome is `error` (with the key), not `created`.
- [ ] A title with newlines yields a one-line summary; a 100k-character body yields a description of at most
      32,000 characters that still ends with the metadata block.
- [ ] Epic creation passes `components=[]`, `due_date=""`, `original_estimate=""`; Task creation passes none
      of those keys.
- [ ] `ruff check` is clean on both files; `jira_export` still imports neither `parrot_tools` nor `jira`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py — additions (names fixed, bodies FILL IN)

async def test_finish_without_reachable_status_never_comments(service, settings) -> None:
    """FakeJira.finishable=False: push three times → error each time, issue comments == [] (issue 6c33)."""

async def test_toolkit_writer_finish_400_tries_next_status(settings) -> None:
    """jira_transition_to side_effect=[_ClientError(400), {}] → returns statuses[1]; one comment after it."""

async def test_toolkit_writer_finish_other_client_error_propagates(settings) -> None:
    """_ClientError(500) → raised as-is (not JiraSyncUnavailable), no comment."""

async def test_push_link_failure_keeps_created_key(service, settings, monkeypatch) -> None:
    """link_issue raises after create → outcome error with jira_key == the created PROJ-<n> (issue 50ac)."""

async def test_push_link_false_is_error(service, settings, monkeypatch) -> None:
    """link_issue returns False → outcome error with the key, never 'created'."""

def test_task_summary_single_line() -> None: ...
def test_task_description_capped_keeps_meta() -> None: ...

async def test_toolkit_writer_epic_suppresses_defaults(settings) -> None:
    """create(issue_type=settings.epic_issue_type) → kwargs components=[], due_date='', original_estimate='';
    create(issue_type='Task') → none of those keys."""
```
Update `FakeJira.finish` (line 70) so it appends the comment only when a status is reached. Update
`test_toolkit_writer_calls` (line 560): expected call order `jira_transition_to, jira_transition_to,
jira_add_comment`; the all-`ValueError` case asserts `jira_add_comment` was NOT awaited; the
"comment auth" case now needs a reachable status before the comment raises.

---

## Agent Instructions

Standard SDD flow (see `sdd/templates/task.md` § Agent Instructions). Feature slug: `wikitoolkit-ledger-sync-jira`.
Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`.

---

## Completion Note


- Task: TASK-6245
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 199b76d9c905665960f312b33b2ec89bb629e6e8
- Closed at (UTC): 2026-12-08T15:55:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 166.5s · Tokens: 706822 in / 7866 out |
