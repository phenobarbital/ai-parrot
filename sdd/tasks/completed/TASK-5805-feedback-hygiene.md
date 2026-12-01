# TASK-5805: Feedback import uses UTC and public accessors; max_age_days warns only on explicit use, at the caller

**Feature**: FEAT-921 — bots-base-fixes
**Spec**: `sdd/specs/bots-base-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:f36630fccd91`

---

## Context

Spec §2 M4, findings (f), (h) and (j) of `issue:f36630fccd91`:
(f) `import_feedback` (`memory/dynamics/feedback.py:101`) stores `datetime.fromisoformat(recorded_at)` as is, and the
SQLite backend orders `created_at` as ISO text; (h) `CoderFeedbackStore.context()` (`knowledge/wiki/ledger/coder_feedback.py:184`)
warns on every call because the engine always passes `policy.max_age_days` (`flows/dev_loop/sdd_coder/engine.py:2774-2776`),
and `FeedbackConfig.model_post_init` (`flows/dev_loop/sdd_coder/models.py:243-249`, `stacklevel=2`) points into
pydantic; (j) `import_feedback` reads `CoderFeedbackStore._read`, `EpisodicMemoryStore._backend` and
`EpisodicMemoryStore._invalidate_scope_cache`.

---

## Scope

- `import_feedback`: aware-UTC `created_at`/`updated_at` (naive → UTC); `metadata["recorded_at"]` keeps the raw string;
  use `read_records()`, `store.backend`, `store.invalidate_scope_cache()`.
- `CoderFeedbackStore.read_records()` (public, same result as `_read`); `context(..., max_age_days: int | None = None)`:
  warn only when not `None`; `None` filters with 90 days.
- Engine `_feedback_for` passes `policy.max_age_days` only when `"max_age_days" in policy.model_fields_set`, else `None`.
- `FeedbackConfig.model_post_init`: stacklevel computed by skipping pydantic frames (Python 3.11-compatible).
- `EpisodicMemoryStore.backend` (read-only property) and `invalidate_scope_cache()` (delegates to the private method,
  which stays for its other caller at `store.py:717`).

**NOT in scope**: `memory/dream/runner.py` (`_backend` read there); SQLite backend changes; removing the private names.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dynamics/feedback.py` | MODIFY | UTC timestamps; public accessors |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | `read_records()`; optional `max_age_days` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | caller-pointing stacklevel |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | pass `None` unless explicit |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `backend` property; `invalidate_scope_cache()` |
| `packages/ai-parrot/tests/memory/dynamics/test_feedback.py` | MODIFY | UTC order; warnings; accessors |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py` | MODIFY | engine retrieval emits no deprecation warning by default |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.dynamics.feedback import import_feedback  # verified: tests/memory/dynamics/test_feedback.py:14
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore  # verified: memory/dynamics/feedback.py:11
from parrot.memory.episodic.store import EpisodicMemoryStore  # verified: memory/dynamics/feedback.py:19
from parrot.flows.dev_loop.sdd_coder.models import FeedbackConfig  # verified: models.py:225 (class), used in test_feedback.py:327
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dynamics/feedback.py
async def import_feedback(root: Path, *, store: EpisodicMemoryStore, namespace: MemoryNamespace) -> dict[str, int]:  # line 43
    # _read at :69, _backend at :71, fromisoformat at :101, _invalidate_scope_cache at :143
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py
class CoderFeedbackStore:
    def _read(self) -> list[tuple[str, CoderFeedback]]:  # line 143
    async def context(self, backend: str, model: str, files: list[str], max_tokens: int = 1800, max_age_days: int = 90) -> str:  # line 175 (warn :184-189)
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class FeedbackConfig(BaseModel):  # line 225; max_age_days Field :231; model_post_init :241-249
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
    async def _feedback_for(self, ctx: _FeatureCtx, task: PlannedTask, backend: str, model: str) -> str:  # line 2760; store.context(...) :2774-2776
# packages/ai-parrot/src/parrot/memory/episodic/store.py
class EpisodicMemoryStore:  # line 138; self._backend = backend :177
    async def _invalidate_scope_cache(self, namespace: MemoryNamespace) -> None:  # line 338
# tests/memory/dynamics/test_feedback.py
async def test_age_warning_preserves_current_effect(tmp_path: Path) -> None:  # line 314 (explicit max_age_days still warns)
```

### Does NOT Exist
- ~~`CoderFeedbackStore.read_records`~~, ~~`EpisodicMemoryStore.backend`~~, ~~`EpisodicMemoryStore.invalidate_scope_cache`~~ — this task creates them.
- ~~`warnings.warn(skip_file_prefixes=...)` on Python 3.11~~ — 3.12+ only; `requires-python >=3.11.4`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dynamics/feedback.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dynamics/test_feedback.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dynamics/feedback.py#import_feedback",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore.context",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#FeedbackConfig",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore"
  ]
}
```

---

## Implementation Notes

- The engine call stays positional (a test stub at `tests/flows/dev_loop/sdd_coder/test_feedback.py:139` replaces
  `store.context` with a positional signature).
- Stacklevel helper: walk `sys._getframe(2)` upward while the frame's file is under `os.path.dirname(pydantic.__file__)`.

---

## Implementation Blueprint

1. `coder_feedback.py`: `read_records()`; `max_age_days: int | None = None` (warn only when not None; effective 90).
2. `engine.py`: `max_age_days = policy.max_age_days if "max_age_days" in policy.model_fields_set else None`.
3. `models.py`: `_caller_stacklevel()` helper; use it in `model_post_init`.
4. `store.py`: property + public method.
5. `feedback.py`: UTC normalization + public accessors.
6. Tests.

---

## Acceptance Criteria

- [ ] Imported episodes carry aware-UTC `created_at`; mixed-offset `recorded_at` values order by instant.
- [ ] `context()` without `max_age_days` emits no `DeprecationWarning`; with it, still warns (existing test green).
- [ ] `FeedbackConfig(max_age_days=30)` warns with `filename == <the calling test file>`.
- [ ] Engine dispatch with the default `FeedbackConfig` emits no `max_age_days` warning.
- [ ] `import_feedback` touches no private member of `CoderFeedbackStore` / `EpisodicMemoryStore`.
- [ ] `ruff check` passes on the changed Python files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dynamics/test_feedback.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_feedback.py -q`

---

## Test Specification

```python
# tests/memory/dynamics/test_feedback.py (append)
async def test_import_normalizes_recorded_at_to_utc(tmp_path: Path) -> None: ...
async def test_context_without_age_bound_does_not_warn(tmp_path: Path) -> None: ...
def test_feedback_config_warning_points_at_the_caller() -> None: ...
def test_import_uses_public_accessors() -> None: ...  # source of import_feedback names no private member

# tests/flows/dev_loop/sdd_coder/test_feedback.py (append)
async def test_default_policy_dispatch_emits_no_age_deprecation(...) -> None: ...
```

---

## Agent Instructions

Work in `feat-FEAT-921-bots-base-fixes`. Verify the contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, commit only the listed files, close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed**: 2026-12-01 · **Commit**: `fc42d53bd7` · **Verification**: verified

- (f) `import_feedback` builds `created_at`/`updated_at` with `_utc_timestamp()` (naive → UTC, offsets → UTC);
  `metadata["recorded_at"]` keeps the raw string.
- (h) `CoderFeedbackStore.context(..., max_age_days: int | None = None)`: warns only when passed; `None` filters with
  `_DEFAULT_MAX_AGE_DAYS = 90`. `SddCoderEngine._feedback_for` passes `policy.max_age_days` only when
  `"max_age_days" in policy.model_fields_set` (call stays positional for the test stub). `FeedbackConfig.model_post_init`
  uses `_caller_stacklevel()` (walks past pydantic frames; Python 3.11-compatible), so the warning names the caller.
- (j) Public accessors `CoderFeedbackStore.read_records()`, `EpisodicMemoryStore.backend` (property) and
  `EpisodicMemoryStore.invalidate_scope_cache()`; `import_feedback` uses only these. The private names stay
  (`memory/dream/runner.py` and `store.py:717` still use them; out of scope).
- Tests: `test_import_normalizes_recorded_at_to_utc`, `test_context_without_age_bound_does_not_warn`,
  `test_feedback_config_warning_points_at_the_caller`, `test_import_uses_public_accessors`,
  `test_default_policy_dispatch_emits_no_age_deprecation`. Mutation-checked: all 5 fail against the dev sources.
- Validation (PYTHONPATH=packages/ai-parrot/src): `tests/memory/dynamics/test_feedback.py` +
  `tests/flows/dev_loop/sdd_coder/test_feedback.py` → 65 passed.
