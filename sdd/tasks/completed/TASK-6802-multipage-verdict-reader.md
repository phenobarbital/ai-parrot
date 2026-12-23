# TASK-6802: Multi-Page Validation Verdict Reader

**Feature**: FEAT-1084 — Multi-Page Validation Verdict Reads and Engine-Error Classification
**Spec**: `sdd/specs/fixgroup-5c4a2828388c.spec.md`
**Discovered-from**: `issue:e72c6ce822a4`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements Module 1 of `sdd/specs/fixgroup-5c4a2828388c.spec.md` (FEAT-1084). `ValidationSupervisor.wait_verdict` currently calls `store.read_artifact(execution_id, artifact_id, limit=16384)` once and raises `RuntimeError` whenever `not page["eof"]`. Because `verdict_to_json` has no total size cap, valid passed or failed verdicts larger than 16 KiB fail after the run has already settled. This task replaces that single-page read with a bounded, snapshot-verified multi-page reader while preserving `evidence.MAX_READ_LIMIT = 16384` for agent-facing `coder_read_artifact` calls.

---

## Scope

**Ladder**: R6 · reuses `ExecutionEvidenceStore.read_artifact` (`evidence.py:196`), `MAX_READ_LIMIT` (`evidence.py:55`), `verdict_from_json` (`verdict.py:236`) · est. 75 LOC

- Define `MAX_VERDICT_ARTIFACT_BYTES: int = 1_048_576` (1 MiB) and `VerdictArtifactReadError(RuntimeError)` in `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py`.
- Import `MAX_READ_LIMIT` from `parrot.flows.dev_loop.sdd_coder.evidence` (do NOT modify `evidence.py`).
- Add `ValidationSupervisor._read_verdict_artifact(self, execution_id: str, artifact_id: str) -> str` to read all pages with `offset=0, next_offset, ...` and `limit=MAX_READ_LIMIT`, enforcing:
  - `size_bytes <= MAX_VERDICT_ARTIFACT_BYTES` and cumulative UTF-8 byte count `<= MAX_VERDICT_ARTIFACT_BYTES`;
  - snapshot consistency across every page (`page["sha256"] == artifact_id`, and identical `sha256` and `size_bytes` on every page);
  - strictly advancing cursor (`isinstance(next_offset, int) and not isinstance(next_offset, bool) and offset < next_offset <= size_bytes`) whenever `not eof`;
  - wrapping store read errors (`OSError`, `ValueError`, `RuntimeError`) into `VerdictArtifactReadError`.
- Update `ValidationSupervisor.wait_verdict` to call `_read_verdict_artifact` and raise `VerdictArtifactReadError` for missing/corrupt ref files, invalid `artifact_id`, unreadable/oversized/mismatched artifacts, or invalid JSON/envelope/verdict schema (preserving `asyncio.TimeoutError` when `status.state != "finished"`).
- Add unit tests in `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py` covering passed and failed verdicts > 16 KiB, multi-byte UTF-8 characters straddling the exact 16384-byte page boundary, verdict above `MAX_VERDICT_ARTIFACT_BYTES`, snapshot mismatch across pages, unreadable/corrupt artifacts, and preservation of `evidence.MAX_READ_LIMIT == 16384`.

**NOT in scope**:
- Modifying `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (handled by `TASK-6803`).
- Modifying `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py` or `verdict.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` | MODIFY | Add `MAX_VERDICT_ARTIFACT_BYTES`, `VerdictArtifactReadError`, `_read_verdict_artifact`, and multi-page `wait_verdict` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py` | MODIFY | Add tests for >16 KiB passed/failed verdicts, UTF-8 boundary, ceiling, snapshot mismatch, corrupt artifact, and `MAX_READ_LIMIT` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore, MAX_READ_LIMIT  # verified: evidence.py:55,176
from parrot.flows.dev_loop.test_scope.datatypes import Failure, RunnerSummary, ValidationVerdict  # verified: datatypes.py:182,192,208
from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json, verdict_to_json  # verified: verdict.py:177,236
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py
MAX_READ_LIMIT: int = 16384  # line 55
class ExecutionEvidenceStore:  # line 176
    async def put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef: ...  # line 190
    async def read_artifact(
        self, execution_id: str, artifact_id: str, offset: int = 0, limit: int = 8192
    ) -> dict[str, object]: ...  # line 196
    # returns: {"content": str, "offset": int, "next_offset": int | None, "eof": bool, "size_bytes": int, "sha256": str}

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py
_MAX_SUPERVISED_LOG_BYTES = 1_048_576  # line 98
class BackgroundBudgetExceededError(TimeoutError): ...  # line 171
class ValidationSupervisor:  # line 553
    async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> "ValidationVerdict": ...  # line 828
    async def _persist_verdict_and_settle(
        self, *, execution_id: str, handle: str, log_path: Path, verdict: ValidationVerdict,
        outcome: Literal["completed", "failed", "timed_out"], exit_code: int,
    ) -> None: ...  # line 1366
```

### Does NOT Exist
- ~~`parrot.flows.dev_loop.sdd_coder.background.VerdictArtifactReadError`~~ — does not exist yet (this task creates it)
- ~~`parrot.flows.dev_loop.sdd_coder.background.MAX_VERDICT_ARTIFACT_BYTES`~~ — does not exist yet (this task creates it)
- ~~`ExecutionEvidenceStore.read_artifact_all`~~ — does not exist; use `read_artifact(offset=..., limit=MAX_READ_LIMIT)` in a loop

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py#ValidationSupervisor.wait_verdict"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep `evidence.MAX_READ_LIMIT = 16384` untouched in `evidence.py`.
- `VerdictArtifactReadError` MUST subclass `RuntimeError` so existing callers catching `RuntimeError` remain compatible while `engine.py` (TASK-6803) can catch it specifically.
- Check `isinstance(val, int) and not isinstance(val, bool)` when validating `size_bytes` and `next_offset` (`bool` is a subclass of `int` in Python).
- Verify multi-byte UTF-8 boundary test actually places a multi-byte character across byte offset 16384 in the serialized artifact bytes on disk.

### References in Codebase
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:450-476` — `_read_artifact_sync` UTF-8 continuation-byte backoff and cursor contract
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:828-856` — existing `wait_verdict`

---

## Implementation Blueprint

### Steps (in order)
1. Import `MAX_READ_LIMIT` alongside `ExecutionEvidenceStore` in `background.py` — *why*: reuse the store's canonical 16 KiB page limit instead of hardcoding `16384`.
2. Define `MAX_VERDICT_ARTIFACT_BYTES` and `VerdictArtifactReadError` in `background.py` — *why*: expose a documented total ceiling and typed exception for TASK-6803 to classify as an engine error.
3. Add `ValidationSupervisor._read_verdict_artifact` and update `wait_verdict` — *why*: read all pages up to the ceiling with snapshot and cursor verification.
4. Add unit tests in `test_background_task_tier.py` — *why*: prove >16 KiB passed/failed verdicts, UTF-8 page boundary, ceiling overrun, snapshot mismatch, corrupt artifacts, and unchanged `MAX_READ_LIMIT`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` (MODIFY)
```python
# occurrences: 1 (verified: background.py:47)
# REPLACE `from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore`
from parrot.flows.dev_loop.sdd_coder.evidence import MAX_READ_LIMIT, ExecutionEvidenceStore
```

```python
# occurrences: 1 (verified: background.py:98)
# AFTER `_MAX_SUPERVISED_LOG_BYTES = 1_048_576`
#: Documented total ceiling for internal multi-page reads of a persisted validation
#: verdict artifact (1 MiB = 64 pages of `MAX_READ_LIMIT`); agent-facing
#: `coder_read_artifact` keeps its single-page `MAX_READ_LIMIT` (16 KiB) bound.
MAX_VERDICT_ARTIFACT_BYTES: int = 1_048_576
```

```python
# occurrences: 1 (verified: background.py:171)
# AFTER `class BackgroundBudgetExceededError(TimeoutError):` docstring block
class VerdictArtifactReadError(RuntimeError):
    """Raised when a persisted validation verdict artifact cannot be read or exceeds the ceiling.

    Distinct from red tests: the engine wrote the artifact itself after the validation run
    settled, so a read, snapshot, decoding, or ceiling failure is an internal engine error
    rather than a coder failure.
    """
```

```python
# occurrences: 1 (verified: background.py:828)
# REPLACE `wait_verdict` body and add `_read_verdict_artifact` helper directly above it
    async def _read_verdict_artifact(self, execution_id: str, artifact_id: str) -> str:
        """Read all pages of one verdict artifact up to ``MAX_VERDICT_ARTIFACT_BYTES``."""
        # FILL IN: loop `self.store.read_artifact(execution_id, artifact_id, offset=offset, limit=MAX_READ_LIMIT)`:
        # - wrap `(OSError, ValueError, RuntimeError)` in `VerdictArtifactReadError`
        # - validate `content` (str), `sha256` (str), `size_bytes` (int, not bool), `eof` (bool)
        # - reject `size_bytes > MAX_VERDICT_ARTIFACT_BYTES` and cumulative UTF-8 bytes > `MAX_VERDICT_ARTIFACT_BYTES`
        # - verify `page_sha256 == artifact_id` and identical `sha256` / `size_bytes` on every page
        # - when `not eof`, require `next_offset` is int (not bool) and `offset < next_offset <= expected_size`
        # - return `"".join(chunks)`
        raise NotImplementedError

    async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> "ValidationVerdict":
        """Block until ``handle`` settles, then return its persisted validation verdict."""
        # FILL IN: keep `wait` + `status.state != "finished"` -> `asyncio.TimeoutError`;
        # raise `VerdictArtifactReadError` for missing/invalid verdict ref, invalid `artifact_id`,
        # `_read_verdict_artifact` failure, JSON/envelope error, or `verdict_from_json` ValueError/KeyError/TypeError.
        raise NotImplementedError
```
**Why this shape**: Separating `_read_verdict_artifact` from `wait_verdict` isolates the page-loop, snapshot-verification, and ceiling invariants while keeping `wait_verdict`'s signature and timeout semantics identical for all callers.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py` (MODIFY)
```python
# occurrences: 1 (verified: test_background_task_tier.py:169)
# AFTER the end of `test_task_tier_schema_and_runner_guard_agree`
# FILL IN: add async tests covering:
# 1. passed verdict > 16 KiB (long `cached` + `notes`)
# 2. failed verdict > 16 KiB (many `Failure` items with excerpts)
# 3. multi-byte UTF-8 characters (`€` 3-byte, `🚀` 4-byte) straddling byte 16384 in the stored artifact
# 4. verdict exceeding `MAX_VERDICT_ARTIFACT_BYTES` -> `VerdictArtifactReadError`
# 5. snapshot mismatch (`sha256` or `size_bytes` changed on page 2) -> `VerdictArtifactReadError`
# 6. missing/corrupt artifact & non-advancing cursor -> `VerdictArtifactReadError`
# 7. `evidence.MAX_READ_LIMIT == 16384` and `read_artifact(..., limit=16385)` raises `ValueError`
```
**Why**: Directly verifies every requirement listed in `issue:e72c6ce822a4` against the real `ExecutionEvidenceStore` and `ValidationSupervisor`.

### FILL IN checklist
- [ ] `background.py::ValidationSupervisor._read_verdict_artifact` — multi-page loop with ceiling, snapshot hash/size check, cursor monotonicity; bounded by AC 1–5
- [ ] `background.py::ValidationSupervisor.wait_verdict` — wrap ref/decode/schema errors as `VerdictArtifactReadError` while preserving `asyncio.TimeoutError`; bounded by AC 1, 5
- [ ] `test_background_task_tier.py` — 7 tests covering passed/failed > 16 KiB, UTF-8 boundary at byte 16384, ceiling, snapshot mismatch, corrupt artifact, `MAX_READ_LIMIT`; bounded by AC 2–4, 6

---

## Acceptance Criteria

- [ ] `ValidationSupervisor.wait_verdict` reads passed and failed verdicts larger than 16 KiB across multiple pages without error.
- [ ] A multi-byte UTF-8 character straddling the 16384-byte page boundary is decoded losslessly.
- [ ] A verdict exceeding `MAX_VERDICT_ARTIFACT_BYTES`, missing/corrupt on disk, or changing snapshot `sha256`/`size_bytes` between pages raises `VerdictArtifactReadError`.
- [ ] `evidence.MAX_READ_LIMIT` remains `16384`.
- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py -q` passes and `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug fixgroup-5c4a2828388c --feature-id FEAT-1084`).
2. Read `sdd/specs/fixgroup-5c4a2828388c.spec.md` for full context.
3. Verify the Codebase Contract against live files before editing.
4. Implement according to the blueprint, run the Validation Commands and `ruff check`, commit only declared files, and close the task via `parrot sdd task close TASK-6802 fixgroup-5c4a2828388c verified`.

---

## Completion Note


- Task: TASK-6802
- Feature: fixgroup-5c4a2828388c
- Implementation SHA: 2014be8cb937a742272462aacaa613ccfafc2169
- Closed at (UTC): 2026-12-23T16:33:37+00:00
- Fix commits: 2014be8cb937a742272462aacaa613ccfafc2169

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| model_feedback | coder-feedback:3cd60e2c76fb6013e0b0cc73 |
| reuse | Reuses ExecutionEvidenceStore.read_artifact and MAX_READ_LIMIT; no new dependency |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 3 (glm a1 discarded, glm a2 salvaged, kimi a3 merged) · Duration: 644.8s · Tokens: kimi 1948785/20452, glm 3800454/10076 |
