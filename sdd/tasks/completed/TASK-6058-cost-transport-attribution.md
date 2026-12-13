# TASK-6058: Cost transport, seat aggregation, measurement projection and dispatch_kind

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6057
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2 (G4, AC-9, AC-10, AC-11). The terminal cost a dispatcher reports through
`on_attempt_telemetry()` must survive the whole path: collector → `AttemptRecord.usage` → job journal →
`AttemptUsageRow` → `SeatUsageSummary` → reports. This task also fixes `dispatch_kind` attribution for the Google
backends and adds the one report-boundary mapping (`measurement_projection`) used by the live suite and the script.

---

## Scope

**Ladder**: R7 · reuses `AttemptTelemetryCollector.record` (`engine.py:354`), `_fold_attempt` (`summary.py:139`), `build_attempt_row` (`sdd_coder/telemetry.py:163`) · est. 90 LOC

- `AttemptTelemetryCollector.record()`: copy cost / source / coverage into `usage` per the rules below.
- `SddCoderEngine._usage_attribution_for()`: `dispatch_kind` for `google_antigravity` (`sdk`), `google_coding` and `gemini` (`cli`).
- `AttemptUsageRow`: three new fields; `build_attempt_row` fills them from `record.usage` with `.get()`.
- `measurement_projection(row)` in `sdd_coder/telemetry.py`.
- `_fold_cost(acc, usage)` in `sdd_coder/summary.py`, called from `_fold_attempt`; `summarize_job_seats` passes
  the result into `SeatUsageSummary`.
- Extend `test_antigravity_telemetry.py` with the M2 tests and the round-trip integration test.

**NOT in scope**: any dispatcher emitting cost (TASK-6061, TASK-6066). `MAX_LINE_BYTES` stays `8192`. No change to
`AttemptRecord` (the keys live in its existing `usage: Dict[str, Any]`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `record()` cost copy; `dispatch_kind` mapping |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` | MODIFY | `AttemptUsageRow` fields, `build_attempt_row`, `measurement_projection` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py` | MODIFY | `_fold_cost`, accumulator keys, summary fields |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py` | MODIFY | M2 unit + round-trip tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry           # models/telemetry.py:43 (fields from TASK-6057)
from parrot.flows.dev_loop.sdd_coder.engine import AttemptTelemetryCollector  # sdd_coder/engine.py:290
from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow, build_attempt_row, MAX_LINE_BYTES  # :43, :163, :28
from parrot.flows.dev_loop.sdd_coder.summary import summarize_job_seats       # sdd_coder/summary.py:70
from parrot.flows.dev_loop.sdd_coder.models import RosterSeat, AttemptRecord  # sdd_coder/models.py:167, :434
```

### Existing Signatures to Use
```python
# sdd_coder/engine.py
class AttemptTelemetryCollector:                                   # :290
    def __init__(self, *, attempt: int, seat: RosterSeat, attempt_uid=None, job_id=None, execution_id=None)
    self.usage: Dict[str, Any]          # filled by apply() from DispatchCompleted (incl. "total_cost_usd", :346)
    self.telemetry: Optional[Any]       # set by on_attempt_telemetry (:326)
    def apply(self, action: Any, origin: Any = None) -> None       # :337
    def record(self) -> AttemptRecord                              # :354 — builds `usage = dict(self.usage)`,
        # then `if self.telemetry is not None:` fills tokens; `elif self.error:` marks failed; returns AttemptRecord(..., usage=usage, ...)

class SddCoderEngine:
    def _usage_attribution_for(self, ctx, task, seat, *, attempt_uid, execution_id) -> UsageAttribution  # :3668
        # :3674  dispatch_kind = "sdk" if backend in ("claude", "claude-code") else "cli" if backend == "codex" else "in-process"

# sdd_coder/telemetry.py
MAX_LINE_BYTES: int = 8192                                         # :28
class AttemptUsageRow(BaseModel):                                  # :43 — last field: execution_id (:77) + docstring (:78)
# NOTE: a second `execution_id: str = Field("", max_length=64)` at :95 belongs to the OUTCOME row model — do not touch it
def build_attempt_row(record, *, feature_id, job_id, task_id, declared_files, spec_rows=None) -> AttemptUsageRow  # :163
    # returns AttemptUsageRow(... turn_series=getattr(record, "turn_series", []), execution_id=getattr(record, "execution_id", ""))

# sdd_coder/summary.py
def summarize_job_seats(jobs: Iterable[CoderJob]) -> List[SeatUsageSummary]   # :70 — acc dict built with keys incl. "cost_usd": None
def _fold_attempt(acc: dict, attempt: AttemptRecord, task_id: str) -> None    # :139 — today sums usage["total_cost_usd"] into acc["cost_usd"]
__all__ = ["JOURNAL_DIR", "load_jobs", "summarize_job_seats"]                 # last line
```

### Does NOT Exist
- ~~`measurement_projection`~~, ~~`_fold_cost`~~ — added by this task
- ~~`AttemptUsageRow.total_cost_usd` / `.cost_source` / `.cost_coverage`~~ — added by this task
- ~~`AttemptRecord.total_cost_usd`~~ — never add it; cost lives in `AttemptRecord.usage`
- ~~a `wall_clock_s` field anywhere~~ — it is only a key in `measurement_projection`'s dict (from `duration_s`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#AttemptTelemetryCollector.record",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._usage_attribution_for",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#AttemptUsageRow",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py#build_attempt_row",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py#_fold_attempt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py#summarize_job_seats"
  ]
}
```

---

## Implementation Notes

### Cost rules for `record()` (spec §3 M2 skeleton — binding)
1. Telemetry present **with** `total_cost_usd is not None` → it **replaces** `usage["total_cost_usd"]` (same
   consumption as the `DispatchCompleted` value — never summed); copy its `cost_source` / `cost_coverage`.
2. Telemetry present **without** a cost → still copy its `cost_source` / `cost_coverage` (e.g. `quota/unavailable`).
   If `usage` already holds a `DispatchCompleted` cost, keep that cost and use `provider` / `unknown`.
3. No telemetry, `DispatchCompleted` cost present → `cost_source="provider"`, `cost_coverage="unknown"`.
4. No telemetry and no cost → `"unavailable"` / `"unknown"`.
Always set both keys so every new journal row is explicit.

### Seat aggregation (spec §7 "Cost aggregation rules" — binding)
1. `cost_usd` = sum of attempts whose cost is known; `None` when none is known.
2. `cost_source`: the single source shared by all known-cost attempts; `"mixed"` when they differ; when no cost is
   known, the shared source of all attempts (so `quota/unavailable` stays visible), else `"unavailable"`.
3. `cost_coverage`: `"partial"` when ≥1 attempt is known and ≥1 is not, or when known attempts differ in coverage;
   else the shared coverage; `"unknown"` when no cost is known.
4. Failed attempts and retries are attempts. 5. `usage_known` is unchanged (tokens only).
A journal row without the keys counts as an attempt with source `unavailable` and unknown cost — except a legacy
row that has `total_cost_usd` but no source, which counts as `provider` / `unknown`.

---

## Implementation Blueprint

### Steps (in order)
1. Edit `record()` — *why*: it is the single place an attempt's usage is assembled on every exit path.
2. Edit the `dispatch_kind` line — *why*: AC-11; one expression, keep it local to the anchor (engine.py is shared).
3. Add the row fields, extend `build_attempt_row`, add `measurement_projection` — *why*: journal + report boundary.
4. Replace the cost lines of `_fold_attempt` with a `_fold_cost` call; finish the seat fields in `summarize_job_seats`.
5. Write the tests; confirm a full row (101-turn series + new fields) still fits `MAX_LINE_BYTES`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY — record)
```python
# occurrences: 1 (verified: grep -c '    def record(self) -> AttemptRecord:' sdd_coder/engine.py)
# INSERT — inside record(), immediately before `return AttemptRecord(` (the first one after :354)
        _cost, _source, _coverage = usage.get("total_cost_usd"), None, None
        if self.telemetry is not None:
            telemetry_cost = getattr(self.telemetry, "total_cost_usd", None)
            _source = getattr(self.telemetry, "cost_source", None)
            _coverage = getattr(self.telemetry, "cost_coverage", None)
            if telemetry_cost is not None:
                _cost = telemetry_cost  # REPLACES the DispatchCompleted value: same consumption, never summed
            elif _cost is not None:
                _source, _coverage = "provider", "unknown"
        elif _cost is not None:
            _source, _coverage = "provider", "unknown"
        # FILL IN: write usage["total_cost_usd"] only when _cost is not None; always write
        #   usage["cost_source"] = _source or "unavailable", usage["cost_coverage"] = _coverage or "unknown"
        #   — bounded by the four "Cost rules" above
```
**Why**: `getattr` keeps test doubles that predate TASK-6057's fields working.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY — dispatch_kind)
```python
# occurrences: 1 (verified: grep -c 'dispatch_kind = "sdk" if backend in ("claude", "claude-code")' sdd_coder/engine.py)
# REPLACE the line at engine.py:3674
        if backend in ("claude", "claude-code", "google_antigravity"):
            dispatch_kind = "sdk"
        elif backend in ("codex", "google_coding", "gemini"):
            dispatch_kind = "cli"
        else:
            dispatch_kind = "in-process"
```
**Why**: owner decision Q6 — the managed agent runs through an SDK client (`sdk`); `agy` and `gemini` are CLIs.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class AttemptUsageRow(BaseModel):' sdd_coder/telemetry.py)
# AFTER — append below the `execution_id` field (:77) + its docstring (:78) of AttemptUsageRow.
#   The anchor `execution_id: str = Field("", max_length=64)` occurs TWICE (grep -c → 2: :77 and :95); disambiguate by
#   the docstring that follows it: `"""FEAT-559: the execution this attempt ran under. Empty for historical records."""`
    total_cost_usd: Optional[float] = None
    cost_source: str = Field("unavailable", max_length=32)
    cost_coverage: str = Field("unknown", max_length=32)

# occurrences: 1 (verified: grep -c 'def build_attempt_row(' sdd_coder/telemetry.py)
# INSIDE build_attempt_row — add to the AttemptUsageRow(...) call after `execution_id=...`:
        # FILL IN: total_cost_usd / cost_source / cost_coverage from (getattr(record, "usage", {}) or {}).get(...),
        #   applying the legacy rule (cost without source -> "provider"/"unknown") — bounded by AC-9


# AFTER — new module-level function, placed after build_attempt_row
def measurement_projection(row: AttemptUsageRow) -> Dict[str, Any]:
    """Map one attempt row onto the report vocabulary (FEAT-966 G4).

    Keys: wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source, cost_coverage, backend,
    configured_model, resolved_model, turns, outcome. Absent values stay ``None``; nothing becomes ``0``.

    Args:
        row: The persisted attempt row.

    Returns:
        A JSON-serialisable dict for the MCP and live reports.
    """
    return {
        "wall_clock_s": row.duration_s,
        "input_tokens": row.provider_input_tokens,
        "output_tokens": row.provider_output_tokens,
        "cost_usd": row.total_cost_usd,
        "cost_source": row.cost_source,
        "cost_coverage": row.cost_coverage,
        "backend": row.backend,
        "configured_model": row.configured_model,
        "resolved_model": row.resolved_model,
        "turns": row.turns,
        "outcome": row.terminal,
    }
```
**Why**: the report boundary is the only place that renames (`duration_s → wall_clock_s`, provider counters →
`input_tokens`/`output_tokens`). Add `Any, Dict` to the existing `typing` import (it currently imports
`TYPE_CHECKING, List, Literal, Optional, Tuple`).

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _fold_attempt(acc: dict, attempt: AttemptRecord, task_id: str) -> None:' sdd_coder/summary.py)
# REPLACE in _fold_attempt: the block from `cost = usage.get("total_cost_usd")` to the end of the function with
    _fold_cost(acc, usage)


def _fold_cost(acc: dict, usage: Mapping[str, Any]) -> None:
    """Fold one attempt's cost into a seat accumulator per spec §7 'Cost aggregation rules' (FEAT-966)."""
    # FILL IN: record per attempt (cost-or-None, source, coverage) in acc["_costs"] (a list), applying the
    #   legacy rule; sum known costs into acc["cost_usd"] (stays None when none known) — bounded by rule 1, 4


def _seat_cost_provenance(costs: Sequence[tuple]) -> tuple[str, str]:
    """(cost_source, cost_coverage) for one seat from its folded attempts (spec §7 rules 2-3)."""
    # FILL IN: rules 2 and 3 exactly; return ("unavailable", "unknown") for an empty list
```
In `summarize_job_seats`: add `"_costs": []` to the accumulator literal, compute
`source, coverage = _seat_cost_provenance(acc["_costs"])` and pass `cost_source=source, cost_coverage=coverage`
to `SeatUsageSummary(...)`. Add `Mapping, Sequence, Any` to the `typing` import as needed.
**Why**: a private helper keeps the public surface at what the spec declares (`_fold_cost` only).

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py` (MODIFY — append)
```python
def test_collector_copies_terminal_cost() -> None:
    """Success, failure-after-usage and cancellation each land cost + source + coverage in AttemptRecord.usage."""
    # FILL IN: AttemptTelemetryCollector(attempt=1, seat=RosterSeat(label="a", backend="google_coding", model="m"));
    #   on_attempt_telemetry(AttemptTelemetry(total_cost_usd=0.5, cost_source="provider", cost_coverage="unknown",
    #   terminal=...)) for each terminal; record().usage carries the three keys


def test_collector_does_not_double_count() -> None:
    # FILL IN: apply(DispatchCompleted(total_cost_usd=0.5, ...)) + telemetry cost 0.5 -> usage["total_cost_usd"] == 0.5


def test_completion_only_cost_is_provider_unknown() -> None: ...   # FILL IN
def test_legacy_journal_row_loads() -> None: ...                    # FILL IN: build_attempt_row on usage without keys
def test_fold_cost_mixed_and_partial() -> None: ...                 # FILL IN: partial / mixed / all-unknown -> None
def test_row_fits_line_budget() -> None: ...                        # FILL IN: 101-turn series, max-length strings, < MAX_LINE_BYTES
def test_measurement_projection_keeps_nulls() -> None: ...          # FILL IN: no None becomes 0
def test_usage_attribution_dispatch_kind() -> None: ...             # FILL IN: google_coding/gemini -> cli; google_antigravity -> sdk
def test_cost_round_trip_journal_jsonl_summary() -> None: ...       # FILL IN: telemetry -> collector -> row -> JSONL -> summary -> projection
```
For `test_usage_attribution_dispatch_kind`, follow how `sdd_coder/test_engine_usage_attribution.py` builds the
engine and calls `_usage_attribution_for` — copy its setup, do not invent a constructor.

### FILL IN checklist
- [ ] `engine.py::record` — key writes; bounded by the four cost rules
- [ ] `telemetry.py::build_attempt_row` — legacy-tolerant reads; bounded by AC-9
- [ ] `summary.py::_fold_cost` / `_seat_cost_provenance` — bounded by spec §7 rules 1–5
- [ ] nine test bodies; bounded by AC-9, AC-10, AC-11

---

## Acceptance Criteria

- [ ] AC-9: cost + source + coverage survive collector → journal row → seat summary → projection for success,
      failure-after-usage and cancellation; journals without the keys still load
- [ ] AC-10: missing or differing coverage → `partial`; differing sources → `mixed`; all-unknown → `None`
- [ ] AC-11: `dispatch_kind` is `cli` for `google_coding` / `gemini`, `sdk` for `google_antigravity`
- [ ] A full row stays within `MAX_LINE_BYTES` (8192)
- [ ] Existing summary / telemetry / attribution tests still pass; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_summary.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_usage_attribution.py -q`

---

## Test Specification

See the MODIFY block for the test file: nine tests from spec §4 (M2 rows plus
`test_cost_round_trip_journal_jsonl_summary`).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6057 is `done` in `sdd/tasks/index/antigravity-agent-sdd-coder.json`.
3. Verify the Codebase Contract; `engine.py` is touched by other active work — keep both edits local to their anchors.
4. Implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
6. Close with `parrot sdd task close TASK-6058 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6058
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: 2f42bfecdbf382873967a04a6ff9bb85a9e94864
- Closed at (UTC): 2026-12-04T21:11:26+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 472.3s · Tokens: n/a |

Post-close code review: the cancellation path of AC-9 is covered only at collector level; a cancelled attempt is not recorded by the engine (issue:41f79fb1ad56, open).
