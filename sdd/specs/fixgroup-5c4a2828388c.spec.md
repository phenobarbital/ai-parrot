---
jira: NAV-11027
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, validation, evidence, bugfix]
docs:
  policy: none
---

# Feature Specification: Multi-Page Validation Verdict Reads and Engine-Error Classification

**Feature ID**: FEAT-1084
**Date**: 2026-12-23
**Author**: Jesus Lara / Antigravity
**Status**: approved
**Target version**: next patch

Ledger issue: `issue:e72c6ce822a4` (group `fixgroup:5c4a2828388c`, discovered from `session:bedrock-seats-dropped-2026-12-23`).

---

## 1. Motivation & Business Requirements

### Problem Statement

`ValidationSupervisor.wait_verdict` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py`) reads the persisted validation verdict with a single call `store.read_artifact(execution_id, artifact_id, limit=16384)` and raises `RuntimeError("validation verdict artifact ... exceeds the bounded read budget")` whenever `page["eof"]` is false. Because `verdict_to_json` (`packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py`) serialises every failure with its excerpt plus `cached`, `notes`, and `evidence` lists without a total size bound, a verdict with many failures or a long `cached` list exceeds 16 KiB even when the validation run already settled cleanly.

When `wait_verdict` raises `RuntimeError`, `SddCoderEngine._task_tier_gate` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`) catches `Exception` and converts it into a `ValidationVerdict(status="unavailable")`. `SddCoderEngine._consolidate` only treats `status="blocked"` with a runner `environment_error` as an infrastructure failure, so the verdict-read error falls into the `outcome="validation_failed"` path, triggering same-seat repair and burning coder retries on valid deliveries (observed in FieldSync TASK-6038, TASK-6043, and TASK-6065).

### Goals
- Read persisted validation verdict artifacts across all pages in `ValidationSupervisor.wait_verdict` using `ExecutionEvidenceStore.read_artifact(offset=..., limit=MAX_READ_LIMIT)` up to a documented ceiling (`MAX_VERDICT_ARTIFACT_BYTES = 1_048_576`), verifying snapshot consistency (`sha256` and `size_bytes`) and strictly advancing cursor offsets on every page.
- Preserve `MAX_READ_LIMIT = 16384` in `ExecutionEvidenceStore` for agent-facing `coder_read_artifact` calls, and preserve lossless UTF-8 decoding when multi-byte codepoints land on page boundaries.
- Report verdict artifacts above the ceiling or otherwise unreadable as a typed `VerdictArtifactReadError` that `SddCoderEngine` classifies as an engine infrastructure error (`status="blocked"`, runner `status="engine_error"`, `outcome="failed"`) distinct from red tests (`outcome="validation_failed"`), without counting as a seat failure, suspending the seat, or consuming a coder retry.

### Non-Goals (explicitly out of scope)
- Changing `MAX_READ_LIMIT` (16384) or the pagination contract of `coder_read_artifact` / `ExecutionEvidenceStore.read_artifact`.
- Truncating or bounding the output of `verdict_to_json`.
- Changing the existing `status="unavailable"` handling when no validation supervisor is configured or an attempt has no `execution_id`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a53e8cc5c0bc9a6f33b1cded6692538009e58c270ac39ede38548139cd65ce54 evaluation_digest=sha256:a31c0f262c7d2f343ab7e49d95cc8adc42afb0265236715f8b0e70844b67069a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

1. **Multi-page verdict reader (`background.py`)**:
   - Define `MAX_VERDICT_ARTIFACT_BYTES: int = 1_048_576` (1 MiB, 64 pages of `MAX_READ_LIMIT`, matching `_MAX_SUPERVISED_LOG_BYTES`) and `VerdictArtifactReadError(RuntimeError)`.
   - `ValidationSupervisor.wait_verdict` delegates artifact retrieval to `ValidationSupervisor._read_verdict_artifact(execution_id, artifact_id)`, which iterates `self.store.read_artifact(execution_id, artifact_id, offset=offset, limit=MAX_READ_LIMIT)` until `eof` is true.
   - On every page, verify:
     - `size_bytes <= MAX_VERDICT_ARTIFACT_BYTES` and cumulative UTF-8 byte count `<= MAX_VERDICT_ARTIFACT_BYTES` (fail fast before reading further pages).
     - Snapshot identity: `page["sha256"] == artifact_id`, and `sha256` + `size_bytes` match page 0 across every subsequent page.
     - Cursor monotonicity: when `not eof`, `next_offset` is an `int` (not `bool`) with `offset < next_offset <= size_bytes`.
   - Rely on `ExecutionEvidenceStore._read_artifact_sync`'s existing UTF-8 continuation-byte backoff (`evidence.py:463-464`), which keeps every page aligned on a UTF-8 codepoint boundary so joining page `content` strings reconstructs the exact JSON document even when 2-, 3-, or 4-byte characters straddle a 16 KiB boundary.
   - Any ref-file read failure, invalid `artifact_id`, store read error, ceiling overrun, snapshot mismatch, non-advancing cursor, JSON decode error, invalid envelope, or `verdict_from_json` schema error raises `VerdictArtifactReadError`. `asyncio.TimeoutError` when `status.state != "finished"` is unchanged.

2. **Engine-error routing (`engine.py`)**:
   - `SddCoderEngine._task_tier_gate` catches `VerdictArtifactReadError` explicitly before the generic `except Exception` fallback, increments `self._gate_env_reruns[attempt_uid]` (allowing a subsequent `merge()` to re-run under a new request id), and returns `self._gate_engine_error(f"{type(exc).__name__}: {exc}")`.
   - `_gate_engine_error(note)` returns a `ValidationVerdict` with `status="blocked"`, `tier="task"`, `runners=(RunnerSummary(runner="engine", suite="verdict-artifact", tests=0, passed=0, failed=0, errors=0, skipped=0, cached=0, duration_s=0.0, exit_code=1, status="engine_error"),)`, `failures=()`, and `notes=(note,)`.
   - `_is_gate_engine_error(verdict)` returns `any(runner.status == "engine_error" for runner in verdict.runners)`.
   - `SddCoderEngine._consolidate` routes `verdict.status == "blocked" and (self._runner_environment_error(verdict) or self._is_gate_engine_error(verdict))` through the existing terminal infrastructure-failure return (`outcome="failed"`, preserving the attempt worktree/branch and `validation`, without calling `_record_validation_red`).
   - Because `_consolidate` returns a non-`None` `TaskResult(outcome="failed")`, `_run_task` returns immediately without triggering `_repair_on_same_seat`, without entering the retry/suspension loop (`_classify_and_suspend`), and without recording a seat error on `AttemptRecord`.

### Component Diagram
```
ExecutionEvidenceStore.read_artifact (16 KiB UTF-8-safe pages)
        │  offset=0, next_offset, ... (<= MAX_VERDICT_ARTIFACT_BYTES, same sha256)
        ▼
ValidationSupervisor._read_verdict_artifact / wait_verdict (background.py)
        │  returns ValidationVerdict   │  raises VerdictArtifactReadError
        ▼                              ▼
SddCoderEngine._task_tier_gate ──→ _gate_engine_error (status="blocked", runner status="engine_error")
        │                              │
        ▼                              ▼
SddCoderEngine._consolidate ────→ TaskResult(outcome="failed", no repair, no seat suspension)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `ExecutionEvidenceStore.read_artifact` | uses | Reuses existing `offset`/`next_offset`/`eof`/`sha256`/`size_bytes` pagination and UTF-8 boundary backoff; `MAX_READ_LIMIT` (16384) unchanged. |
| `ValidationSupervisor.wait_verdict` | modifies | Replaces single-page 16 KiB read with multi-page `_read_verdict_artifact` loop up to `MAX_VERDICT_ARTIFACT_BYTES`. |
| `SddCoderEngine._task_tier_gate` | modifies | Catches `VerdictArtifactReadError`, bumps `_gate_env_reruns`, returns `_gate_engine_error`. |
| `SddCoderEngine._consolidate` | modifies | Treats `status="blocked"` + `_is_gate_engine_error` as terminal infrastructure failure (`outcome="failed"`). |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Multi-page verdict artifact reader | R6 | `ExecutionEvidenceStore.read_artifact` and `MAX_READ_LIMIT` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:55,196,450`; `verdict_from_json` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py:236` | Goal 1, Goal 2, AC 1-5 | `MAX_VERDICT_ARTIFACT_BYTES`, `VerdictArtifactReadError`, `_read_verdict_artifact` helper, update `wait_verdict` | ~75 |
| M2: Engine-error gate routing | R6 | `SddCoderEngine._task_tier_gate`, `_runner_environment_error`, `_consolidate` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1766,1770,4564`; `RunnerSummary` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py:192` | Goal 3, AC 6 | `_gate_engine_error`, `_is_gate_engine_error`, catch `VerdictArtifactReadError` in `_task_tier_gate`, route in `_consolidate` | ~35 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 0 · deferred 0 · est. new LOC 110

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Multi-page verdict artifact reader | no | Constant `MAX_VERDICT_ARTIFACT_BYTES = 1_048_576`, `VerdictArtifactReadError(RuntimeError)`, paged loop with snapshot and cursor checks | Standard coder path preferred for subtle UTF-8 boundary and snapshot edge-case tests |
| M2: Engine-error gate routing | no | `_gate_engine_error` / `_is_gate_engine_error` on `SddCoderEngine`, catch `VerdictArtifactReadError` in `_task_tier_gate`, route in `_consolidate` | Modifies `engine.py` consolidation gate and requires full task-tier gate integration tests |

### Module 1: Multi-Page Verdict Artifact Reader
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py`
- **Responsibility**: Read persisted validation verdict artifacts across multiple `MAX_READ_LIMIT` pages with snapshot consistency, cursor advancement, and a documented `MAX_VERDICT_ARTIFACT_BYTES` ceiling; raise `VerdictArtifactReadError` on unreadable, corrupt, inconsistent, or oversized artifacts.
- **Depends on**: `ExecutionEvidenceStore.read_artifact`, `MAX_READ_LIMIT` (`evidence.py`), `verdict_from_json` (`verdict.py`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py (modifies :47, :98, :171, :828)
  MAX_VERDICT_ARTIFACT_BYTES: int = 1_048_576  # documented total ceiling (1 MiB, 64 x 16 KiB pages)

  class VerdictArtifactReadError(RuntimeError):
      """Raised when a persisted validation verdict artifact cannot be read or exceeds the ceiling."""

  class ValidationSupervisor:  # verified: background.py:553
      async def _read_verdict_artifact(self, execution_id: str, artifact_id: str) -> str:
          """Read all pages of one verdict artifact up to MAX_VERDICT_ARTIFACT_BYTES, verifying snapshot identity."""

      async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> "ValidationVerdict":
          """Block until handle settles, then return its persisted validation verdict; raise VerdictArtifactReadError on artifact failure."""
  ```

### Module 2: Engine-Error Gate Routing
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
- **Responsibility**: Classify `VerdictArtifactReadError` from `wait_verdict` as a blocked engine infrastructure error distinct from red tests so the attempt is preserved without seat failure, seat suspension, or coder retry.
- **Depends on**: Module 1 (`VerdictArtifactReadError` from `background.py`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py (modifies :135, :1766, :1831, :4564)
  class SddCoderEngine:  # verified: engine.py:614
      @staticmethod
      def _is_gate_engine_error(verdict: ValidationVerdict) -> bool:
          """Return whether a blocked verdict reflects an internal gate/engine error rather than red tests."""

      @staticmethod
      def _gate_engine_error(note: str) -> ValidationVerdict:
          """Build a blocked task-tier verdict for an internal engine error (e.g., unreadable/oversized verdict artifact)."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_wait_verdict_reads_passed_verdict_over_16kib` | Module 1 | Persisted `passed` verdict > 16 KiB (long `cached`/`notes`) reads across multiple pages and returns intact `ValidationVerdict` |
| `test_wait_verdict_reads_failed_verdict_over_16kib` | Module 1 | Persisted `failed` verdict > 16 KiB (many `Failure` entries with excerpts) reads across multiple pages with every failure intact |
| `test_wait_verdict_handles_multibyte_utf8_on_page_boundary` | Module 1 | Multi-byte UTF-8 characters (3-byte `€` and 4-byte `🚀`) placed across the exact 16384-byte page boundary decode losslessly |
| `test_wait_verdict_rejects_verdict_above_ceiling` | Module 1 | Persisted verdict exceeding `MAX_VERDICT_ARTIFACT_BYTES` raises `VerdictArtifactReadError` |
| `test_wait_verdict_rejects_snapshot_mismatch_across_pages` | Module 1 | Store returning a different `sha256` or `size_bytes` on a subsequent page raises `VerdictArtifactReadError` |
| `test_wait_verdict_rejects_missing_or_corrupt_artifact` | Module 1 | Missing artifact file, non-advancing cursor, or corrupt envelope JSON raises `VerdictArtifactReadError` |
| `test_evidence_max_read_limit_preserved` | Module 1 | Confirms `evidence.MAX_READ_LIMIT == 16384` and `read_artifact(..., limit=16385)` still raises `ValueError` |

### Integration Tests
| Test | Description |
|---|---|
| `test_verdict_read_error_is_engine_error_not_red_tests` | `wait_verdict` raising `VerdictArtifactReadError` yields `outcome="failed"`, `validation.status == "blocked"`, `runners[0].status == "engine_error"`, 1 attempt, no repair/retry, no seat error, no seat suspension, preserved worktree, and `engine.merge()` reruns under `-r1` |
| `test_verdict_read_error_preserves_existing_unavailable_gate_tests` | Missing supervisor / missing `execution_id` retain existing `status="unavailable"` behavior |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
markers: none

## 5. Acceptance Criteria

- [ ] `ValidationSupervisor.wait_verdict` reads all pages of a persisted verdict artifact up to `MAX_VERDICT_ARTIFACT_BYTES` (1 MiB) and verifies consistent `sha256`, `size_bytes`, and strictly advancing `next_offset` across every page.
- [ ] Passed and failed verdicts larger than 16 KiB round-trip completely through `wait_verdict`.
- [ ] Multi-byte UTF-8 characters spanning a 16 KiB page boundary decode losslessly without corruption or `UnicodeDecodeError`.
- [ ] `evidence.MAX_READ_LIMIT` remains `16384` for `ExecutionEvidenceStore.read_artifact` and `coder_read_artifact`.
- [ ] Artifacts above `MAX_VERDICT_ARTIFACT_BYTES` or unreadable/corrupt/inconsistent raise `VerdictArtifactReadError`, and `SddCoderEngine` reports a blocked engine error (`outcome="failed"`, `validation.status == "blocked"`, runner `status="engine_error"`) distinct from `outcome="validation_failed"`, without counting as a seat failure, suspending the seat, or consuming a coder retry.
- [ ] All tests in `test_background_task_tier.py` and `test_engine_validation_gate.py` pass and `ruff check` is clean on modified files.
- [ ] No public symbol, file, or dependency beyond §3 Interface Skeletons, §6 Edit Sites, and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore, MAX_READ_LIMIT  # verified: evidence.py:55,176
from parrot.flows.dev_loop.sdd_coder.background import ValidationSupervisor  # verified: background.py:553
from parrot.flows.dev_loop.test_scope.datatypes import RunnerSummary, ValidationVerdict  # verified: datatypes.py:192,208
from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json, verdict_to_json  # verified: verdict.py:177,236
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py
MAX_READ_LIMIT: int = 16384  # line 55
class ExecutionEvidenceStore:  # line 176
    async def read_artifact(
        self, execution_id: str, artifact_id: str, offset: int = 0, limit: int = 8192
    ) -> dict[str, object]: ...  # line 196 (returns content, offset, next_offset, eof, size_bytes, sha256)

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py
class ValidationSupervisor:  # line 553
    store: ExecutionEvidenceStore  # line 592
    registry: BackgroundRegistry  # line 591
    async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> "ValidationVerdict": ...  # line 828

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
class SddCoderEngine:  # line 614
    @staticmethod
    def _runner_environment_error(verdict: ValidationVerdict) -> bool: ...  # line 1766
    async def _task_tier_gate(
        self, ctx: _FeatureCtx, task: PlannedTask, *, path: str, branch: str,
        diff_base: str, attempt_uid: str, execution_id: Optional[str],
    ) -> ValidationVerdict: ...  # line 1770
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `ValidationSupervisor._read_verdict_artifact` | `ExecutionEvidenceStore.read_artifact` | paged async loop (`offset`, `limit=MAX_READ_LIMIT`) | `evidence.py:196` |
| `SddCoderEngine._task_tier_gate` | `ValidationSupervisor.wait_verdict` | catches `VerdictArtifactReadError` | `engine.py:1831` |
| `SddCoderEngine._consolidate` | `SddCoderEngine._is_gate_engine_error` | terminal blocked-error check | `engine.py:4564` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.flows.dev_loop.sdd_coder.background.VerdictArtifactReadError`~~ — does not exist yet (created by M1)
- ~~`parrot.flows.dev_loop.sdd_coder.background.MAX_VERDICT_ARTIFACT_BYTES`~~ — does not exist yet (created by M1)
- ~~`SddCoderEngine._gate_engine_error`~~ — does not exist yet (created by M2)
- ~~`SddCoderEngine._is_gate_engine_error`~~ — does not exist yet (created by M2)

### Edit Sites (Blueprint Anchors)

Verified against: `4c15033846`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` | MODIFY | `from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore` | `background.py:47` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` | MODIFY | `_MAX_SUPERVISED_LOG_BYTES = 1_048_576` | `background.py:98` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` | MODIFY | `class BackgroundBudgetExceededError(TimeoutError):` | `background.py:171` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` | MODIFY | `    async def wait_verdict(self, execution_id: str, handle: str, timeout_s: float) -> "ValidationVerdict":` | `background.py:828` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext, ValidationVerdict` | `engine.py:93` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `from parrot.flows.dev_loop.sdd_coder.background import (` | `engine.py:135` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `    def _runner_environment_error(verdict: ValidationVerdict) -> bool:` | `engine.py:1766` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            verdict = await self._validation_supervisor.wait_verdict(execution_id, registration.handle, wait_s)` | `engine.py:1831` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            if verdict.status == "blocked" and self._runner_environment_error(verdict):` | `engine.py:4564` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py` | MODIFY | `async def test_task_tier_schema_and_runner_guard_agree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_background_task_tier.py:169` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | `async def test_noteless_failure_less_verdict_diagnostics_show_runner_summaries(git_sandbox_feature):` | `test_engine_validation_gate.py:916` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep `evidence.py` `MAX_READ_LIMIT = 16384` untouched so agent-facing `coder_read_artifact` retains its context-protection bound.
- Follow the existing blocked infrastructure error pattern established for pytest/vitest `environment_error` (`engine.py:1832`, `engine.py:4564`, `test_engine_validation_gate.py:619-695`).
- Check `isinstance(val, int) and not isinstance(val, bool)` when validating cursor/size integers from `read_artifact` responses.
- Use `self.logger` (never `print`); preserve strict type hints and Google-style docstrings.

### Known Risks / Gotchas
- Do NOT change the generic `except Exception` / `_gate_unavailable` (`status="unavailable"`) fallback for missing supervisor or missing `execution_id` — existing tests (`test_no_supervisor_fails_closed`, `test_attempt_without_execution_fails_closed`, `test_gate_unavailable_never_suspends`) assert `status="unavailable"` and `outcome="validation_failed"`.
- In `test_background_task_tier.py`, when testing a multi-byte UTF-8 character straddling byte 16384, construct the exact serialized artifact bytes via `ExecutionEvidenceStore.put_artifact` and verify the multi-byte character spans byte offset 16384 (not merely exists somewhere in the payload).
- `engine.py:93` currently imports `AttemptContext, ValidationVerdict` from `parrot.flows.dev_loop.test_scope.datatypes`; M2 adds `RunnerSummary` to that import statement.

### External Dependencies
None (stdlib + existing workspace modules only).

---

## Consequences

<!-- decision-audit: input_digest=sha256:a53e8cc5c0bc9a6f33b1cded6692538009e58c270ac39ede38548139cd65ce54 evaluation_digest=sha256:a31c0f262c7d2f343ab7e49d95cc8adc42afb0265236715f8b0e70844b67069a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-5c4a2828388c.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: bugfix, evidence, sdd-coder, validation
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
      "bugfix",
      "evidence",
      "sdd-coder",
      "validation"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-5c4a2828388c.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a31c0f262c7d2f343ab7e49d95cc8adc42afb0265236715f8b0e70844b67069a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a53e8cc5c0bc9a6f33b1cded6692538009e58c270ac39ede38548139cd65ce54",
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

Status: skipped (sdd-fix SDD-lane bugfix with concrete ledger specification `issue:e72c6ce822a4`).

---

## 10. Documentation

- **Policy**: `none`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-23 | Jesus Lara / Antigravity | Initial draft for `issue:e72c6ce822a4` |
