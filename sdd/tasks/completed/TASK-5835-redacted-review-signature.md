# TASK-5835: Redacted tool episodes earn AGAIN through a signature digest

**Feature**: FEAT-930 — Episodic Cache and Redacted-Review Fixes
**Spec**: `sdd/specs/episodic-cache-fixes.spec.md`
**Discovered-from**: `issue:c7ba5f8de8ab`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5834
**Assigned-to**: unassigned

---

## Context

Spec §2 item 3 / Module 3. Since HOTFIX-80222ad2ca22-1 the manager records tool episodes with `redact_text=True`, so their
`error_message` is a label like `"tool error (validation)"`. `EpisodicMemoryStore.review` grades with
`select_grade(..., memory_error_signature=episode.error_message or episode.error_type)`, and AGAIN needs that to equal the
signal's signature, which `build_tool_signal` derives from the raw error text. A cited redacted episode therefore never earns
AGAIN when its failure recurs (`issue:c7ba5f8de8ab`). The fix stores a SHA-256 digest of the signal-equivalent signature on
the redacted episode and grades against it, persisting no raw text.

---

## Scope

- `attribution.py`: add `tool_error_signature(attempt)`; make `build_tool_signal` delegate to it (behavior unchanged).
- `store.py`: add `_error_signature_digest(signature)`; add keyword-only `error_signature` to `record_tool_episode` and store
  `metadata["error_signature_digest"]` for redacted episodes; add `_grading_signature(episode, signal)` and use it for the
  `select_grade` call in `review` only (the persisted `memory_error_signature` is unchanged).
- `manager.py`: pass `error_signature=tool_error_signature(attempt)` from `_record_tool_episode`.
- `wiki/memory/memory-dynamics.md`: document the redacted-episode AGAIN rule and its persisted record.
- Tests in `test_episodic_memory.py` and `test_attribution.py`.

**NOT in scope**: `select_grade`, `ReviewSignal`, the review payload; back-filling digests on existing episodes; the cache
(TASK-5833, TASK-5834).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py` | MODIFY | `tool_error_signature`; `build_tool_signal` delegates |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | digest helper, `error_signature` param, `_grading_signature` |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | pass `error_signature` when recording tool episodes |
| `packages/ai-parrot/tests/test_episodic_memory.py` | MODIFY | digest stored, no raw text |
| `packages/ai-parrot/tests/memory/dynamics/test_attribution.py` | MODIFY | end-to-end AGAIN on a recurring redacted failure |
| `wiki/memory/memory-dynamics.md` | MODIFY | Review Protocol + persisted record notes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import hashlib  # stdlib
import hmac  # stdlib
import unicodedata  # stdlib
from parrot.memory.agent_memory.attribution import ToolAttempt, build_tool_signal, validate_citation  # verified: manager.py:20
from parrot.memory.dynamics.grade import select_grade  # verified: store.py:19
from parrot.memory.dynamics.models import ReviewSignal  # verified: store.py:20-29 import block
from parrot.memory.episodic.store import EpisodicMemoryStore, _auto_importance  # verified: test_episodic_memory.py:35
from parrot.memory.agent_memory.attribution import bind_tool_event_capture, flush_tool_events, note_memory_exposure, reset_tool_event_capture  # verified: test_attribution.py:10-18
from parrot.memory.agent_memory.runtime import bind_memory_exposure, reset_memory_exposure  # verified: test_attribution.py:20
from parrot.tools.manager import ToolManager  # verified: test_attribution.py:28
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py
class ToolAttempt:  # line 24 — tool_name, call_id, terminal: Literal["returned","raised","cancelled"], observed_at,
                    #   first_attempt, correction_count, exception_class, exception_message, returned
def build_tool_signal(attempt: ToolAttempt, *, scope: MemoryRequestScope, evidence_ref: str) -> ReviewSignal | None:  # line 198
def _returned_explicit_failure(value: Any) -> bool:  # line 239
def _normalize_signature(value: str | None) -> str | None:  # line 256 — NFKC, lower, collapse whitespace, [:200]

# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def review(self, memory_ids, signal, *, namespace, exposure_id) -> list[ReviewReceipt]:  # line 610
    # grade = select_grade(signal, attribution="cited", memory_error_signature=episode.error_message or episode.error_type,
    #                      verified_recovery=bool(signal.recovery_refs))  — lines 668-673
    # _apply_review_with_current_revision(..., memory_error_signature=episode.error_message or episode.error_type, ...)  — line 708 (KEEP)
def _signal_matches_namespace(signal: ReviewSignal, namespace: MemoryNamespace) -> bool:  # line 849 (staticmethod)
async def record_tool_episode(self, namespace, tool_name, tool_args, tool_result, user_query=None, episode_id=None,
                              *, redact_text: bool = False, error_class: str | None = None) -> EpisodicMemory:  # line 881
    # metadata["text_redacted"] = True  — line 951

# packages/ai-parrot/src/parrot/memory/unified/manager.py
async def _record_tool_episode(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]:  # line 381
    # record_tool_episode(..., redact_text=True, error_class=error_class)  — lines 415-423

# packages/ai-parrot/tests/memory/dynamics/test_attribution.py
def _scope(*, tenant_id: str = "tenant-a", turn_id: str = "turn-a") -> MemoryRequestScope:  # line 33
def _namespace(*, tenant_id: str = "tenant-a") -> MemoryNamespace:  # line 45
def _candidate(memory_id, text, scope, namespace=None) -> MemoryCandidate:  # line 55
async def test_structural_recovery_and_citation_channel(tmp_path, recorded_scopes) -> None:  # line 283
```

### Does NOT Exist

- No `tool_error_signature`, `_error_signature_digest`, `_grading_signature`, or `error_signature_digest` metadata key yet.
- No public signature normalizer; do not import the private `dynamics.grade._normalize_signature` into the store.
- `ToolAttempt` has no `error_signature` field; the signal is built per attempt, not per memory.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/unified/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_episodic_memory.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dynamics/test_attribution.py", "action": "MODIFY"},
    {"path": "wiki/memory/memory-dynamics.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py#build_tool_signal",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore.review",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore.record_tool_episode",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager._record_tool_episode"
  ]
}
```

---

## Implementation Notes

- `capture_tool_attempt` derives `call_id` from `turn_id` + sequence + tool name: run the first failure under
  `_scope(turn_id="turn-a")` and the delivered, cited turn under `_scope(turn_id="turn-b")` so they are distinct events.
- A redacted episode without a digest, or a signal without a signature, grades `None`: fail closed.
- Compare digests with `hmac.compare_digest`.

---

## Implementation Blueprint

### Steps (in order)

1. `attribution.py`: add `tool_error_signature` right before `build_tool_signal`; rewrite `build_tool_signal`'s outcome block
   to call it — *why*: one derivation shared by the signal and the recorded episode.
2. `store.py`: add `import hashlib`, `import hmac`, `import unicodedata`, the module-level digest helper and domain tag; add
   the `error_signature` parameter + metadata write; add `_grading_signature` and use it in the `select_grade` call.
3. `manager.py`: import `tool_error_signature`; pass `error_signature=tool_error_signature(attempt)`.
4. Tests and wiki.

### `packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'def build_tool_signal(' attribution.py)
# BEFORE `def build_tool_signal(` (attribution.py:198)
def tool_error_signature(attempt: ToolAttempt) -> str | None:
    """Return the normalized failure signature a runtime review signal carries for this attempt.

    Args:
        attempt: One runtime-observed tool attempt.

    Returns:
        The signature for a raised attempt or an explicit ``ToolResult`` failure, ``None`` otherwise.
    """
    if attempt.terminal == "raised":
        return _normalize_signature(attempt.exception_message) or _normalize_signature(attempt.exception_class) or "exception"
    if attempt.terminal == "cancelled" or not _returned_explicit_failure(attempt.returned):
        return None
    result = attempt.returned
    return _normalize_signature(result.error) or _normalize_signature(result.status) or "failed"
```

`build_tool_signal`'s if/elif block becomes: cancelled → `outcome="cancelled"`, `error_signature=None`; otherwise
`error_signature = tool_error_signature(attempt)` and `outcome = "failure" if error_signature is not None else "incomplete"`.

### `packages/ai-parrot/src/parrot/memory/episodic/store.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '_KNOWN_ERROR_TYPES = {' store.py) — AFTER the _KNOWN_ERROR_TYPES set
_ERROR_SIGNATURE_DIGEST_TAG = "parrot.episodic.error_signature.v1"


def _error_signature_digest(signature: str) -> str:
    """Return the domain-tagged SHA-256 hex digest of an error signature, normalized as ``ReviewSignal`` does."""
    normalized = " ".join(unicodedata.normalize("NFKC", signature).lower().split())[:200]
    return hashlib.sha256(f"{_ERROR_SIGNATURE_DIGEST_TAG}\x00{normalized}".encode("utf-8")).hexdigest()
```

```python
# occurrences: 1 (verified: grep -c '            metadata["text_redacted"] = True' store.py) — AFTER it
            if error_signature:
                metadata["error_signature_digest"] = _error_signature_digest(error_signature)
```

```python
# occurrences: 1 (verified: grep -c '    def _signal_matches_namespace(' store.py) — BEFORE its @staticmethod
    @staticmethod
    def _grading_signature(episode: EpisodicMemory, signal: ReviewSignal) -> str | None:
        """Return the memory signature a review grades against; never raw text of a redacted episode."""
        # FILL IN: redacted → signal.error_signature iff its digest equals metadata["error_signature_digest"]
        #          (hmac.compare_digest), else None; otherwise episode.error_message or episode.error_type — bounded by AC-1/AC-2
```

In `review`, `select_grade(..., memory_error_signature=self._grading_signature(episode, signal), ...)`; the
`_apply_review_with_current_revision(..., memory_error_signature=episode.error_message or episode.error_type, ...)` line stays.

### `packages/ai-parrot/src/parrot/memory/unified/manager.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '                redact_text=True,' manager.py) — the call gains, after error_class=...:
                error_signature=tool_error_signature(attempt),
```

### Tests

- `test_episodic_memory.py`, `TestStoreIntegration`, after `test_store_tool_episode_redaction_keeps_the_exception_class`:
  `test_store_tool_episode_redaction_stores_signature_digest` — digest is 64 hex chars, equals
  `_error_signature_digest` of a differently-spaced/cased spelling, raw text absent from `model_dump_json()`, no digest when
  `redact_text` is false.
- `test_attribution.py`, appended: `test_redacted_tool_episode_review_matches_its_digest`, parametrized over a repeat with
  the same error (one review, grade AGAIN, stored `memory_error_signature` holds no raw text) and a different error (no
  review). Record the first failure through `bind_tool_event_capture` + `ToolManager._observed` + `flush_tool_events` under
  turn-a; cite the recorded episode in a committed exposure for turn-b; repeat under turn-b with the exposure bound.

### FILL IN checklist

- [ ] `_grading_signature` body.
- [ ] Both tests, each failing on the pre-fix code.
- [ ] Wiki bullets.

---

## Acceptance Criteria

- [ ] A manager-recorded, cited, redacted tool episode earns exactly one AGAIN review when the same failure recurs; a
      different failure earns none.
- [ ] Neither the redacted episode nor the review record contains the raw error text.
- [ ] Every existing `build_tool_signal` assertion in `test_attribution.py` still holds.
- [ ] `wiki/memory/memory-dynamics.md` documents the rule.
- [ ] `ruff check` and `black --check` are clean on the modified Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dynamics/test_attribution.py -q`
- `pytest packages/ai-parrot/tests/test_episodic_memory.py -q`
- `pytest packages/ai-parrot/tests/memory/dynamics/test_store_reviews.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager_real_store.py -q`

---

## Test Specification

Spec §4 rows `test_store_tool_episode_redaction_stores_signature_digest`, `test_redacted_tool_episode_earns_again_on_repeat_failure`
and `test_redacted_tool_episode_different_failure_selects_no_grade` (one parametrized test), plus the existing
`test_structural_recovery_and_citation_channel`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug episodic-cache-fixes --feature-id FEAT-930`).
2. Confirm TASK-5834 is `done`; verify the Codebase Contract; set `in-progress` in the per-spec index.
3. Implement from the blueprint; run the Validation Commands with `PYTHONPATH=<worktree>/packages/ai-parrot/src`.
4. Commit only the listed files; close with `scripts/sdd/close_task.sh TASK-5835 episodic-cache-fixes verified`; fill the
   Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: agent:sdd-fix:5d2639dd (/sdd-fix fixgroup:abd2108c03f3)
**Date**: 2026-12-01
**Notes**: Implementation commit `8c1f494bfd`. `attribution.tool_error_signature` now derives the failure signature;
`build_tool_signal` delegates to it (all existing assertions unchanged). `record_tool_episode` takes keyword-only
`error_signature` and, for a redacted episode, stores `metadata["error_signature_digest"]` (domain-tagged SHA-256 of the
signature, normalized as `ReviewSignal` does). `review` grades through `_grading_signature`: redacted → the signal's
signature iff `hmac.compare_digest` matches the stored digest, else `None`; otherwise the old
`error_message or error_type`. The persisted `memory_error_signature` is unchanged, so a redacted episode's review record
holds its redacted label. `UnifiedMemoryManager._record_tool_episode` passes `tool_error_signature(attempt)`.
`wiki/memory/memory-dynamics.md` documents the rule. Tests: `test_store_tool_episode_redaction_stores_signature_digest` and
`test_redacted_tool_episode_review_matches_its_digest` (returned + raised same failure → one AGAIN review; different
failure → none). Mutation checks: all three source files reverted → 3 failures; only the grading call reverted → the two
same-failure cases fail. Validation Contract (5 files): 120 passed. Merge-tier selector: 41 + 2 failures, all identical on
an untouched baseline tree at `00ffa9940d` (41 per-file; the 2 order-dependent ones also fail there in the same batch).
Resolves `issue:c7ba5f8de8ab`.

**Deviations from spec**: The spec §4 rows `..._earns_again_on_repeat_failure` / `..._different_failure_selects_no_grade`
are one parametrized test, `test_redacted_tool_episode_review_matches_its_digest`, which also covers a raised attempt.
