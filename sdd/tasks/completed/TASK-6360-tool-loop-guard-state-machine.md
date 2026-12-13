# TASK-6360: Core tool-loop guard state machine

**Feature**: FEAT-1013 — Client Tool-Loop Spiral Guards (core) & GoogleGenAIClient Streaming Parity
**Spec**: `sdd/specs/google-tool-loop-guards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §1 Goal G1, §2 Overview, §3 Module 1. A failing or empty tool result is forwarded to the model with no
memory of earlier failures in the same request, so models keep guessing arguments (24/24 `hard_trap` runs
failed after 9.8 tool calls on average). This task creates the first half of Module 1: the pure, synchronous,
per-request state machine that classifies outcomes, refuses exact repeats of failed calls, exhausts a tool after
N consecutive failures, and tells a client when every call of a round was refused.

TASK-6361 adds the prompt builders and the `tool_loop_guard_entry` adapter to the same file; TASK-6362 wires the
guard into `AbstractClient`.

---

## Scope

**Ladder**: R7 · reuses `pydantic.BaseModel` (`packages/ai-parrot/pyproject.toml:54`), `ToolResult` (`packages/ai-parrot/src/parrot/tools/abstract.py:392`), stdlib `dataclasses` / `json` · est. ~130 of Module 1's ~210 LOC

- Create `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` with:
  - `ToolLoopGuardConfig` (Pydantic v2, `extra="forbid"`, exact fields and bounds of spec §2 Data Models).
  - `ToolGuardDecision` (frozen dataclass, exact fields of spec §2 Data Models).
  - `canonical_call_signature(tool_name, args)` and `classify_tool_outcome(result)`.
  - `ToolLoopGuard` with `__init__`, `enabled`, `config`, `suspend`, `check_blocked`, `record_outcome`,
    `drain_round_decisions`, `should_halt_tools`.
- Create `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` with the 8 Module-1 unit tests listed below.

**NOT in scope**:
- `ToolLoopGuard.build_loop_note`, `ToolLoopGuard.build_forced_synthesis_prompt`, `tool_loop_guard_entry` → TASK-6361.
- Any change to `parrot/clients/base.py` or `parrot/clients/__init__.py` → TASK-6362.
- Any provider client (`GoogleGenAIClient` → TASK-6363 / TASK-6364).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` | CREATE | Config, decision, signature, classifier, guard state machine |
| `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` | CREATE | Unit tests for the state machine |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
from pydantic import BaseModel, ConfigDict, Field  # verified: packages/ai-parrot/pyproject.toml:54 ("pydantic>=2.12.5,<3")
from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/abstract.py:392
class ToolResult(BaseModel):
    success: bool = True           # line 395
    status: str = "success"        # line 396 — "error" marks a failed tool
    result: Any                    # line 397 — REQUIRED (no default): build ToolResult(result=None, ...) in tests
    error: Optional[str] = None    # line 398
    metadata: Dict[str, Any]       # line 399

# Other statuses that reach the classifier (packages/ai-parrot/src/parrot/tools/manager.py):
#   ToolResult(success=False, status="not_found", error=..., result=None)   # line 2112 — unwraps to None -> empty
#   status="authorization_required" (handled by AbstractClient._execute_tool, base.py:1887) -> neither error nor empty
```

### Does NOT Exist
- ~~`parrot.clients.tool_loop_guard`~~ — this task creates it (verified absent: `grep -rn "ToolLoopGuard\|tool_loop_guard" packages/*/src` returns nothing at `597d2ca771`).
- ~~`parrot.clients.google.tool_loop_guard`~~ — never create it; the guard lives in core.
- ~~`ToolLoopGuard.reset()` / `ToolLoopGuard.clear()`~~ — no such methods; one instance per request, then discarded.
- ~~`ToolResult.is_error`~~ — not a field; test `status == "error"`.
- ~~A module-level `import parrot.clients.base` in `tool_loop_guard.py`~~ — forbidden: `base.py` imports this module (TASK-6362), so it would be a cycle.
- ~~`asyncio.Lock` inside the guard~~ — not needed: every method is synchronous and runs on one event loop, so it is atomic.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/clients/tool_loop_guard.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_tool_loop_guard.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#ToolResult"
  ]
}
```

---

## Implementation Notes

### Decided behaviour (do not renegotiate)
- **Refusals are recorded and count toward the streak.** `check_blocked()` records its refusal through
  `record_outcome(..., was_blocked=True)` (spec §3: "A refusal is itself recorded as a decision
  (`duplicate_blocked=True`)"). A refused repeat increments the tool's consecutive-failure counter — because the
  model re-issued a call already known to fail, and counting it is what turns a duplicate loop into
  `tool_exhausted` on providers that cannot halt (spec §7 "Refusals reach providers that cannot halt").
- **Exhaustion is checked before duplication** in `check_blocked()`: the `tool_exhausted` message is the stronger
  instruction.
- **Only failed / empty signatures are cached**; a successful call is never cached and never refused (AC 3,
  polling tools such as `plan_status`).
- **Disabled guard**: when `enabled` is `False` (config off or `suspend()`ed), `check_blocked()` returns `None` and
  `record_outcome()` returns the classification decision without mutating any state or appending to the round.
- **`args` may be `None` or not a mapping** (`GoogleGenAIClient` passes `fc.args` raw when it has no `.items`,
  client.py:2740). `canonical_call_signature` must not raise on it.

### Refusal payloads (exact wording)
```python
{"status": "tool_exhausted", "tool": tool_name, "message": (
    f"'{tool_name}' failed or returned no results {n} times in a row and is disabled for the rest of this "
    "request. Do not call it again: answer with the information you already have and say what is missing.")}
{"status": "duplicate_blocked", "tool": tool_name, "message": (
    "This exact call already failed or returned no results in this request, so it was not run again. "
    "Change the arguments, try a different tool, or answer with the information you already have.")}
```

### Key Constraints
- Pure Python, no I/O, no provider imports. `self.logger = logging.getLogger(__name__)` (no `print`).
- Google-style docstrings, strict type hints, `black` 120 columns.

### References in Codebase
- `packages/ai-parrot/src/parrot/clients/base.py:1834-1895` — `_execute_tool`, the future caller (TASK-6362).

---

## Implementation Blueprint

### Steps (in order)
1. Create `tool_loop_guard.py` from the block below — *why*: signatures, fields and bounds are fixed by spec §2/§3 and are imported by three later tasks.
2. Fill in `classify_tool_outcome` with the rules in its docstring — *why*: every other decision depends on the `(is_error, is_empty)` classification (AC 3, AC 4).
3. Fill in `check_blocked` and `record_outcome` with the decided behaviour above — *why*: they are the duplicate gate and the circuit breaker.
4. Write the 8 tests, run them and `ruff check` both files — *why*: TASK-6361/6362 build on this module.

### `packages/ai-parrot/src/parrot/clients/tool_loop_guard.py` (CREATE)
```python
"""Per-request tool-loop spiral guards shared by every LLM client (FEAT-1013).

Pure, synchronous state machine: classifies tool outcomes, refuses exact repeats of failed or empty calls,
exhausts a tool after N consecutive failures and tells a client when every call of a round was refused.
Never import ``parrot.clients.base`` here: ``base`` imports this module.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field

from parrot.tools.abstract import ToolResult

_COLLECTION_KEYS: Tuple[str, ...] = ("hits", "results", "items", "documents", "rows")


class ToolLoopGuardConfig(BaseModel):
    """Validated configuration for per-request tool-loop guards (``extra="forbid"``)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(default=True, description="Master toggle for tool-loop spiral guards.")
    dedup_identical_failures: bool = Field(
        default=True, description="Block re-execution of identical (tool_name, args) calls that failed or were empty."
    )
    max_consecutive_tool_failures: int = Field(
        default=5, ge=1, le=20, description="Consecutive error/empty outcomes on one tool before it is exhausted."
    )
    force_synthesis_on_spiral: bool = Field(
        default=True, description="Disable tool calls when every call of a round is blocked or exhausted."
    )
    nudge_from_iteration: int = Field(
        default=2, ge=1, le=50, description="1-based tool round from which the budget loop_note is attached."
    )
    extra_loop_hint: Optional[str] = Field(default=None, description="Domain-specific suffix for notes and prompts.")


@dataclass(frozen=True)
class ToolGuardDecision:
    """Immutable per-tool-call guard verdict."""

    tool_name: str
    is_error: bool
    is_empty: bool
    duplicate_blocked: bool
    consecutive_failures: int
    exhausted: bool
    reason: str


def canonical_call_signature(tool_name: str, args: Mapping[str, Any]) -> str:
    """Return a deterministic key for ``(tool_name, args)``; nested key order never changes it."""
    payload: Any = dict(args) if isinstance(args, Mapping) else {"__args__": args}
    return f"{tool_name}:{json.dumps(payload, sort_keys=True, default=str, separators=(',', ':'))}"


def classify_tool_outcome(result: Any) -> Tuple[bool, bool, str]:
    """Classify a raw tool result as ``(is_error, is_empty, reason)``.

    Error: an ``Exception``, ``ToolResult(status="error")`` or a dict with a truthy ``error``.
    ``ToolResult`` with any other status is unwrapped to ``.result`` before the empty checks.
    Empty: ``None``, a whitespace-only ``str``, an empty ``list``/``dict``/``tuple``, or a dict envelope where at
    least one of ``_COLLECTION_KEYS`` / ``total`` is present, every present collection key is empty and ``total``
    (when present) is ``0``. Anything else is ``(False, False, "ok")``.
    """
    # FILL IN: apply the docstring rules in order (error -> ToolResult unwrap -> empty -> ok); reason is a short
    #   string ("exception: <Type>", "tool_result_error", "error_key", "empty") — bounded by spec §3 M1 + §7 Known Shortcuts
    raise NotImplementedError


class ToolLoopGuard:
    """Per-request stateful tool-loop spiral guard (one instance per ``ask()`` / ``ask_stream()`` call)."""

    def __init__(self, config: Optional[ToolLoopGuardConfig] = None) -> None:
        """Initialize empty request state from ``config`` (defaults to ``ToolLoopGuardConfig()``)."""
        self.logger = logging.getLogger(__name__)
        self._config: ToolLoopGuardConfig = config if config is not None else ToolLoopGuardConfig()
        self._suspended: bool = False
        self._failed_signatures: Set[str] = set()
        self._consecutive: Dict[str, int] = {}
        self._exhausted: Set[str] = set()
        self._round: List[ToolGuardDecision] = []

    @property
    def enabled(self) -> bool:
        """Return ``True`` when the config is enabled and the guard was not suspended."""
        return self._config.enabled and not self._suspended

    @property
    def config(self) -> ToolLoopGuardConfig:
        """Return the active ``ToolLoopGuardConfig``."""
        return self._config

    def suspend(self) -> None:
        """Turn this instance into a no-op for the rest of the request (computer-use loops)."""
        self._suspended = True

    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Return an in-band refusal dict when the call must not run, else ``None`` (see Implementation Notes)."""
        if not self.enabled:
            return None
        # FILL IN: exhausted first, then (dedup on) failed-signature hit; build the exact refusal payload, record it via
        #   self.record_outcome(tool_name, args, refusal, was_blocked=True) and return it — bounded by AC 3 / AC 4
        raise NotImplementedError

    def record_outcome(
        self, tool_name: str, args: Mapping[str, Any], result: Any, *, was_blocked: bool = False
    ) -> ToolGuardDecision:
        """Update streak, failure cache and exhaustion for one call; append the decision to the current round."""
        # FILL IN: classify (was_blocked -> duplicate_blocked=True, reason=refusal status); error/empty -> streak+1 and
        #   cache the signature when dedup is on; ok -> streak=0; exhausted when streak >= max_consecutive_tool_failures;
        #   disabled guard -> return the decision without mutating — bounded by AC 4 + "Decided behaviour"
        raise NotImplementedError

    def drain_round_decisions(self) -> List[ToolGuardDecision]:
        """Return the decisions recorded since the last drain and start a new round."""
        decisions, self._round = self._round, []
        return decisions

    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool:
        """Return ``True`` when every decision of a non-empty round was refused or exhausted."""
        return (
            self.enabled
            and self._config.force_synthesis_on_spiral
            and bool(round_decisions)
            and all(d.duplicate_blocked or d.exhausted for d in round_decisions)
        )
```
**Why this shape**: the config fields, bounds and `extra="forbid"` are spec §2 Data Models verbatim; the method
signatures are spec §3's Interface Skeleton and are imported by TASK-6361/6362/6363/6364 — do not rename or
re-order parameters. `should_halt_tools` and `drain_round_decisions` are complete because their rule is fully
stated in the spec. Keep the module free of provider imports (G2: one wiring point for every provider).

### `packages/ai-parrot/tests/clients/test_tool_loop_guard.py` (CREATE)
```python
"""Unit tests for the FEAT-1013 tool-loop guard state machine."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.clients.tool_loop_guard import (
    ToolLoopGuard,
    ToolLoopGuardConfig,
    canonical_call_signature,
    classify_tool_outcome,
)
from parrot.tools.abstract import ToolResult


@pytest.fixture
def strict_guard_config() -> ToolLoopGuardConfig:
    """Threshold 3, as in spec §4 Test Data."""
    return ToolLoopGuardConfig(
        enabled=True,
        dedup_identical_failures=True,
        max_consecutive_tool_failures=3,
        force_synthesis_on_spiral=True,
        nudge_from_iteration=2,
    )


def test_config_validation_bounds_and_extra_forbid() -> None:
    """Defaults (threshold 5), extra="forbid", and the 1..20 / 1..50 bounds."""
    # FILL IN: assert defaults; pytest.raises(ValidationError) for unknown field, 0 and 21 thresholds, nudge 0 and 51


def test_canonical_signature_key_order_invariant() -> None:
    """Nested key order and non-JSON values (datetime, set) produce one deterministic signature."""
    # FILL IN


def test_classify_outcome_errors_empties_and_ok() -> None:
    """Exception, ToolResult(status="error"), {"error": True}, None, "", [], {}, {"hits": [], "total": 0}, payloads."""
    # FILL IN: include ToolResult(status="success", result=[]) -> empty and {"hits": [{"id": 1}], "total": 1} -> ok


def test_duplicate_failure_blocked_but_successful_poll_allowed(strict_guard_config: ToolLoopGuardConfig) -> None:
    """A repeated failing/empty (tool, args) is refused with duplicate_blocked; a repeated success is not."""
    # FILL IN


def test_consecutive_failure_counter_resets_on_success(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Failures then a success reset the streak; 3 consecutive failures exhaust; later calls get tool_exhausted."""
    # FILL IN: use distinct args per failing call so the dedup gate is not what refuses them


def test_should_halt_tools_all_exhausted_or_blocked(strict_guard_config: ToolLoopGuardConfig) -> None:
    """True only for a non-empty round of refused/exhausted decisions and force_synthesis_on_spiral=True."""
    # FILL IN: also assert False with force_synthesis_on_spiral=False and for an empty round


def test_drain_round_decisions_starts_new_round(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Decisions are returned once; the next drain is empty."""
    # FILL IN


def test_suspend_makes_guard_noop(strict_guard_config: ToolLoopGuardConfig) -> None:
    """After suspend(), check_blocked returns None even for a known failing signature."""
    # FILL IN
```
**Why**: the test names are spec §4's Module-1 rows; TASK-6361 appends its tests to this same file, so keep the
fixture name `strict_guard_config`.

### FILL IN checklist
- [ ] `tool_loop_guard.py::classify_tool_outcome` — error → unwrap → empty → ok; bounded by spec §3 M1 docstring + §7 Known Shortcuts
- [ ] `tool_loop_guard.py::ToolLoopGuard.check_blocked` — exhausted before duplicate, exact payloads, refusal recorded; bounded by AC 3 / AC 4
- [ ] `tool_loop_guard.py::ToolLoopGuard.record_outcome` — streak, cache, exhaustion, disabled no-op; bounded by AC 4 + "Decided behaviour"
- [ ] `test_tool_loop_guard.py` — the 8 test bodies

---

## Acceptance Criteria

- [ ] `from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig, ToolGuardDecision, canonical_call_signature, classify_tool_outcome` works.
- [ ] `ToolLoopGuardConfig().max_consecutive_tool_failures == 5`; unknown fields raise `ValidationError`.
- [ ] A repeated failing/empty call is refused (`duplicate_blocked`), a repeated successful call is not (spec AC 3).
- [ ] After `max_consecutive_tool_failures` consecutive failures the tool is refused with `tool_exhausted` (spec AC 4).
- [ ] All tests pass: `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`.
- [ ] `ruff check packages/ai-parrot/src/parrot/clients/tool_loop_guard.py packages/ai-parrot/tests/clients/test_tool_loop_guard.py` exits 0.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_tool_loop_guard.py -q`

---

## Test Specification

See the test-file block in the Implementation Blueprint: 8 tests, one per spec §4 Module-1 row except
`test_build_loop_note_escalation_and_pandas_hint_gating` (TASK-6361).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-tool-loop-guards --feature-id FEAT-1013`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/google-tool-loop-guards.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/google-tool-loop-guards.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src` (a bare `pytest` in a worktree imports the main checkout)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6360 google-tool-loop-guards verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6360
- Feature: google-tool-loop-guards
- Implementation SHA: d93c088167ea5e38d8bdebf8dccdfc8078cf1cf3
- Closed at (UTC): 2026-12-11T19:42:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 209.9s · Tokens: 584282/7976 |
