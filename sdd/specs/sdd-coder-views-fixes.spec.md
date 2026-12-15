---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, compact-view, native-retry, ledger-fix]
docs:
  policy: none
---

# Feature Specification: sdd-coder views fixes (the compact job view keeps the native retry reservation)

**Feature ID**: FEAT-1023
**Date**: 2026-12-14
**Author**: /sdd-fix (agent:sdd-fix:5f95f424)
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:edea156035e9`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:b70ebcf0c43b` (`wikitoolkit ledger plan-fix`, planner v2,
> lane `sdd`, severity `minor`, kind `bug`). No brainstorm or proposal: the issue body is the requirement, checked
> against `origin/dev` @ `6ef6ac53b2`.

---

## 1. Motivation & Business Requirements

### Problem Statement

When attempt 1 of a restricted task fails and only a native seat is left, the engine reserves attempt 2 and returns
`TaskResult(outcome="retry_native", native_retry=NativePrep(...))` (`engine.py:4862-4871`). The reservation carries
everything the orchestrator needs to launch the coder: model, task file, worktree, branch, assessment id, attempt uid,
feedback and experience briefing.

The `sdd-worker` prompts wait with `coder_wait(..., response_mode="compact")` and tell the orchestrator to read that
reservation from `native_retry`, and NOT to call `coder_prepare_native` again. But `_compact_task_result`
(`views.py:127-139`) builds its projection from a fixed list of keys that has no `native_retry`. The orchestrator
therefore receives `outcome: "retry_native"` with no reservation at all.

Reproduced at the base commit: the full dump of a `retry_native` result has `native_retry`; its compact projection has
only `attempts, branch, conflict_files, diagnostics, lint, outcome, task_id, unexpected_files, worktree_path`.

The data is still in the durable snapshot behind `evidence_ref`, but nothing in the view or the prompt says so, and
`required_pages_remaining` is empty, so the view claims to be complete. This breaks the module's own rule ("never drops
a decision, an outcome, a reason or a blocker/pending id") and FEAT-584 R2.

### Goals
- G1. A compact `coder_wait`/`coder_status` view of a `retry_native` result carries its `native_retry` reservation.
- G2. Reservation text is never truncated. When the view would exceed its budget, the text moves to a durable page
  that `required_pages_remaining` lists, the mechanism already used for `pending`/`blocked`.
- G3. A test fails if a `native_retry.<field>` read by either `sdd-worker` prompt is missing from the compact view.

### Non-Goals (explicitly out of scope)
- Changing the `sdd-worker` prompts. Both already read `native_retry.*` and already say "consume every required
  decision page before dispatch".
- Changing `response_mode="full"`, the engine's retry selection, or `NativePrep`.
- Projecting `TaskResult.validation` or `development_output`; both stay in the durable snapshot as before.
- Deferred: paging whole task entries of a very large chunk — justified only if a real job with no retry text left to
  page exceeds 16 KiB.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f0bf76a4d9c1d07d53b67b3d7c46ab54e7e2ca0ff6ae6b5b8dbe05202ff768b0 evaluation_digest=sha256:8d51226d558142ef9ddf495121dd3d66351517e3038de7e2dc58350390836bd4 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Two steps, both inside `views.py`:

1. **Project.** `_compact_task_result` copies the whole `native_retry` dict when the result has one. The key is absent
   for every other outcome, so those views stay byte-identical.
2. **Page when over budget.** After the existing id paging, a second pass looks at the three free-text fields of each
   reservation (`coder_feedback`, `validation_verdict`, `experience_briefing`). While the view is over budget it takes
   the largest remaining text, publishes it in full as a durable artifact, adds a `required_pages_remaining` entry
   named `tasks.<task_id>.native_retry.<field>`, and replaces the inline text with a marker that names that entry.

The marker is deliberate. An empty string would look like "no feedback" and the retry would silently run without it; a
marker forwarded by mistake is visible in the coder's prompt.

Identity fields (`model`, `effort`, `task_file`, `worktree_path`, `branch`, `seat_label`, `attempt_uid`,
`assessment_id`, `execution_id`, `bg_handle`) always stay inline.

Measured with a prototype of this rule (view bytes, budget 16384):

| Simultaneous retries | Feedback + briefing per task | Plain copy | With paging | Pages |
|---|---|---|---|---|
| 1 | 7.2 KB + 2 KB (default feedback cap) | 10794 | 11243 (all inline) | 0 |
| 3 | 7.2 KB + 2 KB | 32030 | 12498 | 3 |
| 6 | 24 KB + 4 KB (maximum feedback cap) | 176684 | 15679 | 12 |

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `views.project_response` | modifies | calls the new pass after `_paginate_oversized_ids` |
| `ExecutionEvidenceStore.put_artifact` | uses | durable page, unchanged |
| `coder_read_artifact` | uses | reads the page, unchanged; only its docstring names the new page kind |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: native retry in the compact view | R7 | `ExecutionEvidenceStore.put_artifact` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:170`; `_canonical_bytes` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py:68`. Nothing pages text: Does NOT Exist `_TextPagePayload` (query: `grep -rnE "_TextPagePayload\|_paginate_oversized_retry_text" packages --include=*.py`) | G1, G2, G3, AC1–AC6 | 1 private model, 1 private function, 1 constant, 1 projected key | ~50 |

Totals: 1 module — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 1 · est. new LOC 50

### Module 1: native retry in the compact view
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py`
- **Responsibility**: keep the reservation in the compact view, within budget, without truncating text
- **Depends on**: nothing in this spec
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py
  #: `NativePrep` free text that may move to a durable page when the view outgrows its budget.
  _PAGEABLE_RETRY_TEXT_FIELDS: Tuple[str, ...] = ("coder_feedback", "validation_verdict", "experience_briefing")

  class _TextPagePayload(BaseModel):  # sibling of _PagePayload, verified: views.py:59
      """Durable artifact holding one paged free-text field in full."""
      field: str
      text: str

  def _compact_task_result(task: Dict[str, Any]) -> Dict[str, Any]:  # verified: views.py:127
      """Unchanged signature; adds a copy of `native_retry` only when the result carries one."""

  async def _paginate_oversized_retry_text(
      compact: Dict[str, Any],
      *,
      execution_id: str,
      store: ExecutionEvidenceStore,
      budget_bytes: int,
      required_pages: List[Dict[str, Any]],
  ) -> None:
      """Move the largest `native_retry` texts to durable pages until `compact` fits `budget_bytes`.

      Publishes each text in full BEFORE replacing the inline copy, and appends its ref to
      `required_pages`, whose own bytes count against the budget. Store errors propagate.
      """
  ```
- `toolkit.py`: the `coder_read_artifact` docstring (the LLM-facing tool description) names the new page kind. No
  signature or behaviour change.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | signatures, field names, page naming and marker rule are fixed above | one small edit to an existing file plus tests; the normal route is cheaper |

---

## 4. Test Specification

### Unit Tests

All in `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py`.

| Test | Module | Description |
|---|---|---|
| `test_compact_keeps_native_retry_reservation` | M1 | Small reservation: the compact `native_retry` equals the full dump's and no page is required |
| `test_compact_omits_native_retry_for_other_outcomes` | M1 | A `merged` result has no `native_retry` key in the compact view |
| `test_compact_pages_oversized_native_retry_text` | M1 | Three large reservations with non-ASCII text: view within budget, identity fields inline, every paged text recovered verbatim through its page, the marker names its page, inline plus paged text loses nothing |
| `test_compact_native_retry_covers_worker_prompt_fields` | M1 | Every `native_retry.<field>` in both `sdd-worker` prompts is a key of the compact reservation |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
markers: none

### Validation Notes

Inside a worktree run pytest with `PYTHONPATH=packages/ai-parrot/src`; a bare run imports the main checkout.

---

## 5. Acceptance Criteria

- [ ] AC1. The compact view of a `retry_native` result has `native_retry` with every field of the full dump's.
- [ ] AC2. A view of any other outcome has no `native_retry` key.
- [ ] AC3. With three simultaneous retries whose text exceeds the budget, the compact view is at most
      `COMPACT_VIEW_BUDGET_BYTES` and every identity field is still inline.
- [ ] AC4. Every paged text is recoverable verbatim from its `required_pages_remaining` entry, named
      `tasks.<task_id>.native_retry.<field>`, and the page is published before the inline copy is replaced.
- [ ] AC5. Every `native_retry.<field>` named in `.claude/agents/sdd-worker.md` and
      `.agents/agents/sdd-worker/agent.md` is present in the compact reservation.
- [ ] AC6. `response_mode="full"` output is unchanged and the existing tests in both contract files pass.
- [ ] AC7. No public symbol, file or dependency beyond §3 and §6 Edit Sites.

---

## 6. Codebase Contract

Verified against `6ef6ac53b2`.

### Verified Imports
```python
# already imported by views.py
from pydantic import BaseModel, ConfigDict, Field  # views.py:21
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore  # views.py:23
# already imported by test_compact_views.py
from parrot.flows.dev_loop.sdd_coder.models import AttemptRecord, CoderJob, CoderJobView, NativePrep, TaskResult
from parrot.flows.dev_loop.sdd_coder.views import COMPACT_VIEW_BUDGET_BYTES, project_response
```

### Existing Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py
COMPACT_VIEW_BUDGET_BYTES = 16384                                  # line 26
_METADATA_RESERVE_BYTES = 1024                                     # line 30
_PAGEABLE_ID_FIELDS: Tuple[str, ...] = ("pending", "blocked")      # line 56
class _PagePayload(BaseModel): field: str; ids: List[str]          # line 59
def _canonical_bytes(data: Dict[str, Any]) -> int                  # line 68
def _compact_task_result(task: Dict[str, Any]) -> Dict[str, Any]   # line 127
async def _paginate_oversized_ids(compact, *, execution_id, store, budget_bytes) -> List[Dict[str, Any]]  # line 157
async def project_response(payload, *, mode, execution_id, store) -> Dict[str, object]                    # line 182

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class TaskResult(BaseModel): native_retry: Optional["NativePrep"] = None   # lines 489, 502
class NativePrep(BaseModel):                                               # line 508
    # task_id, task_file, branch, worktree_path, seat_label, model, effort, attempt_uid, coder_feedback,
    # validation_verdict, experience_briefing, assessment_id, execution_id, bg_handle

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py
async def put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef                        # line 170
async def read_artifact(self, execution_id, artifact_id, offset=0, limit=8192) -> dict[str, object]       # line 177

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/optimization_models.py
class EvidenceRef(OptimizationModel): artifact_id, sha256, relative_path, size_bytes, media_type          # line 124
```

### Does NOT Exist
- ~~`views._TextPagePayload`~~, ~~`views._paginate_oversized_retry_text`~~ — this feature creates them
- ~~`_PagePayload.text`~~ — `_PagePayload` holds `ids: List[str]` only and is `extra="forbid"`
- ~~`required_pages_remaining` on `CoderJobView`~~ — it exists only in the projected dict

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | `_PAGEABLE_ID_FIELDS: Tuple[str, ...] = ("pending", "blocked")` | `views.py:56` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | `def _canonical_bytes(data: Dict[str, Any]) -> int:` | `views.py:68` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | `def _compact_task_result(task: Dict[str, Any]) -> Dict[str, Any]:` | `views.py:127` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | `async def project_response(` | `views.py:182` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/views.py` | MODIFY | `    compact["evidence_ref"] = full_ref.model_dump(mode="json")` | `views.py:216` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | ``one of their paginated `pending`/`blocked` overflow pages) that a`` | `toolkit.py:551` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_compact_views.py` | MODIFY | `async def test_byte_reduction_and_foreign_artifact(tmp_path: Path) -> None:` | `test_compact_views.py:188` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Mirror `_paginate_oversized_ids`: publish the full value first, shorten the inline copy second.
- Keep the projection structural (dict keys only); `views.py` does not import `CoderJobView` or `NativePrep`.

### Known Risks / Gotchas
- Page refs cost about 410 bytes each, so three or more would overrun the 1024-byte metadata reserve. The new pass
  must count `required_pages` in the size it compares with the budget.
- Moving a short text to a page can make the view larger. Stop when the next largest text is smaller than its marker
  plus its ref.
- The `native_retry` dict must be copied before its text is replaced, so the projection never edits `full_dump`.
- Text is arbitrary Unicode: compare UTF-8 bytes, not characters.
- Task entries themselves are not paged. Eight simultaneous retries at the maximum feedback cap reached 20697 bytes in
  the prototype, over budget but complete. That limit existed before this change (see Non-Goals).

### External Dependencies
None.

---

## Decisions

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:f0bf76a4d9c1d07d53b67b3d7c46ab54e7e2ca0ff6ae6b5b8dbe05202ff768b0 evaluation_digest=sha256:8d51226d558142ef9ddf495121dd3d66351517e3038de7e2dc58350390836bd4 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-views-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: compact-view, ledger-fix, native-retry, sdd-coder
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "compact-view",
      "ledger-fix",
      "native-retry",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-views-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:8d51226d558142ef9ddf495121dd3d66351517e3038de7e2dc58350390836bd4",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f0bf76a4d9c1d07d53b67b3d7c46ab54e7e2ca0ff6ae6b5b8dbe05202ff768b0",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; ledger-driven fix)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none` — `wiki/sdd-tooling/dev_loop/sdd-execution-optimization.md` already requires overflow-page
  recovery for compact output and stays correct.

---

## Worktree Strategy

- One feature worktree (`feat-FEAT-1023-sdd-coder-views-fixes`), one task.
- Module graph: M1 only, no edges. Shared files: none. Exclusive resources: none. Cross-feature dependencies: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | /sdd-fix (agent:sdd-fix:5f95f424) | Initial draft from `issue:edea156035e9` |
