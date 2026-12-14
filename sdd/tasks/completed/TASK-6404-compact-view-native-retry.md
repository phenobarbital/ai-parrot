# TASK-6404: Keep the native retry reservation in the compact job view

**Feature**: FEAT-1023 — sdd-coder views fixes (the compact job view keeps the native retry reservation)
**Spec**: `sdd/specs/sdd-coder-views-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:edea156035e9`

---

## Context

Implements spec §3 Module 1. When only a native seat is left, the engine returns `outcome="retry_native"` with the
attempt-2 reservation in `TaskResult.native_retry`. The `sdd-worker` orchestrator waits with
`response_mode="compact"` and reads the model, worktree, branch, feedback and briefing from that field, but
`_compact_task_result` drops it. The orchestrator is told to launch a retry it has no data for.

---

## Scope

**Ladder**: R7 · reuses `ExecutionEvidenceStore.put_artifact` (`evidence.py:170`) and `_canonical_bytes` (`views.py:68`) · est. 50 LOC

- Add `native_retry` to `_compact_task_result`, only when the result carries one.
- Add `_TextPagePayload`, `_PAGEABLE_RETRY_TEXT_FIELDS` and `_paginate_oversized_retry_text`, and call the new
  function from `project_response`.
- Update the module docstring of `views.py` and the docstring of `coder_read_artifact` in `toolkit.py`, so both name
  the new page kind.
- Add the four tests listed in spec §4 to `test_compact_views.py`.

**NOT in scope**: the `sdd-worker` prompts (they already read `native_retry.*`); `response_mode="full"`; `NativePrep`;
the engine's retry selection; projecting `validation` or `development_output`; paging whole task entries.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | Project `native_retry`; page oversized retry text |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | `coder_read_artifact` docstring only |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py` | MODIFY | Four new tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `6ef6ac53b2`.

### Verified Imports
```python
# views.py — all present already, add no new import
import json  # views.py:18
from typing import Any, Dict, List, Literal, Optional, Tuple  # views.py:19
from pydantic import BaseModel, ConfigDict, Field  # views.py:21
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore  # views.py:23

# test_compact_views.py — all present already
import json
from pathlib import Path
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore
from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord, CoderJob, CoderJobView, NativePrep, TaskResult
from parrot.flows.dev_loop.sdd_coder.summary import summarize_job_seats
from parrot.flows.dev_loop.sdd_coder.views import COMPACT_VIEW_BUDGET_BYTES, project_response
# new in the tests, standard library
import re
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py
COMPACT_VIEW_BUDGET_BYTES = 16384                                  # line 26
_METADATA_RESERVE_BYTES = 1024                                     # line 30
_PAGEABLE_ID_FIELDS: Tuple[str, ...] = ("pending", "blocked")      # line 56
class _PagePayload(BaseModel):                                     # line 59 — field: str, ids: List[str], extra="forbid"
def _canonical_bytes(data: Dict[str, Any]) -> int:                 # line 68 — UTF-8 length of canonical JSON
def _compact_task_result(task: Dict[str, Any]) -> Dict[str, Any]:  # line 127
async def _paginate_oversized_ids(...) -> List[Dict[str, Any]]:    # line 157 — pattern to mirror
async def project_response(payload, *, mode, execution_id, store)  # line 182

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class TaskResult(BaseModel):                                       # line 489
    native_retry: Optional["NativePrep"] = None                    # line 502
class NativePrep(BaseModel):                                       # line 508
    # required: task_id, task_file, branch, worktree_path, seat_label
    # defaulted: model, effort, attempt_uid, coder_feedback, validation_verdict, experience_briefing,
    #            assessment_id, execution_id, bg_handle

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py
async def put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef:  # line 170

# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py
EXECUTION_ID = "11111111-1111-4111-8111-111111111111"              # line 27
def _job_view_with_heavy_attempts(n_tasks: int, turns_per_task: int) -> CoderJobView:  # line 58
def _canonical_bytes(data: dict) -> int:                           # line 92
async def _read_full(store, execution_id: str, artifact_id: str) -> str:  # line 96 — reassembles a paged artifact
```

### Does NOT Exist
- ~~`views._TextPagePayload`~~, ~~`views._PAGEABLE_RETRY_TEXT_FIELDS`~~, ~~`views._paginate_oversized_retry_text`~~ — this task creates them
- ~~`_PagePayload.text`~~ — `_PagePayload` holds `ids: List[str]` only and forbids extra fields; do not extend it
- ~~`CoderJobView.required_pages_remaining`~~ — it exists only in the projected dict

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py#_compact_task_result",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py#_canonical_bytes",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py#project_response",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#NativePrep",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#TaskResult"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
`_paginate_oversized_ids` (`views.py:157`): publish the full value as a durable artifact first, shorten the inline copy
second, return the ref in `required_pages_remaining`.

### Key Constraints
- Never truncate a text: it is either whole inline or whole in a page.
- A paged field keeps a marker naming its page, never an empty string — an empty string reads as "no feedback", and
  the retry would silently run without it.
- Count `required_pages` in the size compared with the budget. Each ref is about 410 bytes, so three of them already
  exceed the 1024-byte metadata reserve.
- Compare UTF-8 bytes, not characters.
- Copy the `native_retry` dict before changing it, so the projection never edits `full_dump`.
- Let a store error propagate, as `_paginate_oversized_ids` does. Never replace a text whose page was not published.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and `_TextPagePayload` to `views.py` — *why*: `_PagePayload` forbids extra fields and holds id lists.
2. Add `native_retry` to `_compact_task_result` — *why*: this alone fixes the reported bug.
3. Add `_paginate_oversized_retry_text` and call it from `project_response` — *why*: three default-size retries measured
   32030 bytes, twice the 16 KiB budget.
4. Update the two docstrings — *why*: `coder_read_artifact`'s docstring is what the LLM sees as the tool description.
5. Add the tests, and confirm that `test_compact_keeps_native_retry_reservation` fails without step 2.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '_PAGEABLE_ID_FIELDS: Tuple[str, ...] = ("pending", "blocked")' views.py)
# AFTER — insert below `_PAGEABLE_ID_FIELDS: Tuple[str, ...] = ("pending", "blocked")` (verified: views.py:56)

#: `NativePrep` free text that may move to a durable page when the view outgrows
#: its budget. Every other reservation field is identity and always stays inline.
_PAGEABLE_RETRY_TEXT_FIELDS: Tuple[str, ...] = ("coder_feedback", "validation_verdict", "experience_briefing")
```
```python
# occurrences: 1 (verified: grep -cF 'def _canonical_bytes(data: Dict[str, Any]) -> int:' views.py)
# BEFORE — insert above `def _canonical_bytes(data: Dict[str, Any]) -> int:` (verified: views.py:68)
class _TextPagePayload(BaseModel):
    """Durable artifact holding one paged free-text field in full."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(..., min_length=1)
    text: str
```
```python
# occurrences: 1 (verified: grep -cF 'def _compact_task_result(task: Dict[str, Any]) -> Dict[str, Any]:' views.py)
# REPLACE the body of `_compact_task_result` (verified: views.py:127-139): keep the nine existing keys as they are,
# bind the dict to `compact`, then:
    native_retry = task.get("native_retry")
    if native_retry:
        # The attempt-2 reservation: without it `retry_native` cannot be acted on. Copied because
        # `_paginate_oversized_retry_text` may replace its free text with a page marker.
        compact["native_retry"] = dict(native_retry)
    return compact
```
```python
# occurrences: 1 (verified: grep -cF 'async def project_response(' views.py)
# BEFORE — insert above `async def project_response(` (verified: views.py:182)
async def _paginate_oversized_retry_text(
    compact: Dict[str, Any],
    *,
    execution_id: str,
    store: ExecutionEvidenceStore,
    budget_bytes: int,
    required_pages: List[Dict[str, Any]],
) -> None:
    """Move the largest `native_retry` texts to durable pages until `compact` fits `budget_bytes`.

    Each text is published in full BEFORE its inline copy is replaced by a marker that names the
    page, and its ref is appended to `required_pages`. The refs count against the budget too.
    """
    # FILL IN: collect every non-empty _PAGEABLE_RETRY_TEXT_FIELDS text of every compact["tasks"] entry that has a
    # `native_retry`, sorted by UTF-8 size, largest first — bounded by AC3 (largest first needs the fewest pages).
    # FILL IN: per text, stop when _canonical_bytes({**compact, "required_pages_remaining": required_pages}) already
    # fits budget_bytes, or when the text is no larger than its marker plus its own page entry — bounded by AC3/AC4.
    #   page field name: f"tasks.{task_id}.native_retry.{name}"
    #   page payload:    _TextPagePayload(field=<page field name>, text=<full text>)
    #   page entry:      {"field": <page field name>, **ref.model_dump(mode="json")}
    #   marker:          f"[paged: read required_pages_remaining field '{field}' with coder_read_artifact before dispatch]"
```
```python
# occurrences: 1 (verified: grep -cF '    compact["evidence_ref"] = full_ref.model_dump(mode="json")' views.py)
# BEFORE — insert above `    compact["evidence_ref"] = full_ref.model_dump(mode="json")` (verified: views.py:216)
    await _paginate_oversized_retry_text(
        compact,
        execution_id=execution_id,
        store=store,
        budget_bytes=content_budget,
        required_pages=required_pages,
    )
```
**Why this shape**: the projection stays structural (dict keys only, no model import). `native_retry` is added only when
present, so every other view stays byte-identical (AC2). The size estimate can be checked before or after publishing the
page: artifacts are content-addressed, so an unused one is harmless.

Also in the module docstring, after the sentence about oversized id lists, add that a `retry_native` reservation's free
text is paged the same way. In `project_response`'s docstring, `required_pages_remaining` becomes "any paginated id lists
or retry texts, empty when none".

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'one of their paginated `pending`/`blocked` overflow pages) that a' toolkit.py)
# REPLACE that docstring line (verified: toolkit.py:551) with:
        one of their overflow pages: a paginated `pending`/`blocked` list, or a
        `native_retry` text too large to stay inline) that a
```
**Why**: the docstring is the LLM-facing tool description. No code change in this file.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def test_byte_reduction_and_foreign_artifact(tmp_path: Path) -> None:')
# BEFORE — insert above `async def test_byte_reduction_and_foreign_artifact(tmp_path: Path) -> None:` (verified: :188)
REPO_ROOT = Path(__file__).resolve().parents[6]
WORKER_PROMPTS = (".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md")


def _retry_job(n_tasks: int, *, feedback: str, briefing: str) -> CoderJobView:
    """A job whose every task came back `retry_native` with its attempt-2 reservation."""
    view = _job_view_with_heavy_attempts(n_tasks=n_tasks, turns_per_task=1)
    for task in view.tasks:
        task.outcome = "retry_native"
        task.native_retry = NativePrep(
            task_id=task.task_id,
            task_file=f"sdd/tasks/active/{task.task_id}.md",
            branch=f"demo--{task.task_id}-a2",
            worktree_path=f"/tmp/demo--{task.task_id}-a2",
            seat_label="native",
            model="opus",
            attempt_uid=f"uid-{task.task_id}",
            coder_feedback=feedback,
            experience_briefing=briefing,
            assessment_id=f"asm-{task.task_id}",
            execution_id=EXECUTION_ID,
            bg_handle=f"uid-{task.task_id}",
        )
    return view


async def test_compact_keeps_native_retry_reservation(tmp_path: Path) -> None:
    """The reservation the orchestrator launches from survives the projection (issue:edea156035e9)."""
    # FILL IN: compact["tasks"][0]["native_retry"] == full dump's, required_pages_remaining == [] — bounded by AC1


async def test_compact_omits_native_retry_for_other_outcomes(tmp_path: Path) -> None:
    """A result without a reservation gains no key."""
    # FILL IN: "native_retry" not in any task of a `merged` job — bounded by AC2


async def test_compact_pages_oversized_native_retry_text(tmp_path: Path) -> None:
    """Oversized retry text moves to mandatory pages and is never truncated."""
    # FILL IN: three tasks, non-ASCII feedback over 8 KB each — bounded by AC3 and AC4:
    #   view <= COMPACT_VIEW_BUDGET_BYTES; at least one page; for every task and text field the inline value is either
    #   the original text or a marker containing its page's field name, and that page's "text" (via _read_full) equals
    #   the original; every non-text field equals the full dump's


async def test_compact_native_retry_covers_worker_prompt_fields(tmp_path: Path) -> None:
    """Every `native_retry.<field>` a worker prompt reads exists on the reservation it gets."""
    # FILL IN: re.findall(r"native_retry\.(\w+)", prompt) for each WORKER_PROMPTS file is non-empty and a subset of the
    #   compact reservation's keys — build that reservation through project_response — bounded by AC5
```
**Why**: the last test guards the seam that broke. The prompts and the projection each looked right on their own.

### FILL IN checklist
- [ ] `views.py::_paginate_oversized_retry_text` — collection, order and stop rule; bounded by AC3 and AC4
- [ ] `test_compact_views.py` — bodies of the four tests; bounded by AC1–AC5

---

## Acceptance Criteria

- [ ] AC1. The compact view of a `retry_native` result has `native_retry` with every field of the full dump's.
- [ ] AC2. A view of any other outcome has no `native_retry` key.
- [ ] AC3. With three simultaneous oversized retries the view is at most `COMPACT_VIEW_BUDGET_BYTES` and every identity
      field is inline.
- [ ] AC4. Every paged text is recoverable verbatim from its `tasks.<task_id>.native_retry.<field>` page, published
      before the inline copy is replaced.
- [ ] AC5. Every `native_retry.<field>` named in both `sdd-worker` prompts is in the compact reservation.
- [ ] AC6. `response_mode="full"` is unchanged and the existing tests pass.
- [ ] `ruff check` is clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py -q`

---

## Test Specification

See the `test_compact_views.py` block in the blueprint and spec §4.

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug sdd-coder-views-fixes --feature-id FEAT-1023`).
2. **Read the spec** at the path listed above.
3. **Verify the Codebase Contract** before writing code; if an entry is stale, correct it here first.
4. **Update status** in `sdd/tasks/index/sdd-coder-views-fixes.json` → `"in-progress"` (set `started_at`).
5. **Implement** from the blueprint, completing every `# FILL IN:` marker. Never change a name or path it fixes.
6. **Run the Validation Commands** with `PYTHONPATH=packages/ai-parrot/src`.
7. **Commit the code** — stage only the files this task lists.
8. **Close the task** (`verified`), fill in the Completion Note, then commit the SDD state.

---

## Completion Note


- Task: TASK-6404
- Feature: sdd-coder-views-fixes
- Implementation SHA: 9a51787e8d5507d7b693741bd5feda23010e8ab6
- Closed at (UTC): 2026-12-14T16:05:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 156.6s · Tokens: 604645 in / 6191 out |
