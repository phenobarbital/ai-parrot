# TASK-7021: Record the revision per suite so multi-suite test records count as evidence

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-7020
**Assigned-to**: unassigned
**Discovered-from**: `issue:a5b5f0a10ce9`

## Context

A `TaskTestRecord` stores **one** `head_sha` and increments `attempts` on every appended suite; a
`SuiteResult` has no revision of its own. `converge._record_result` therefore trusts a passing suite only
when `attempts == 1` — otherwise it cannot know that every suite in the record ran at HEAD. A real
merge-tier selection over two distributions appends two suites (`attempts == 2`) and is never counted as
evidence (observed on FEAT-1093 TASK-6866). Spec Module 12.

## Scope

**Ladder**: R6 · reuses `append_suite` (`report.py:390`) · est. 12 LOC

- `SuiteResult` gains `head_sha: str = ""`; `append_suite` stamps the run's `head_sha` on the suite it
  appends; `_record_from_payload` reads it (missing → `""`).
- `converge._record_result` attributes a passing suite by its own `head_sha`; a suite without one keeps the
  `attempts == 1` rule.

**NOT in scope**: failure attribution in `_record_result` (unchanged), `append_cached`, `select_tests.py`
(its two `append_suite` calls already pass `head_sha=`), the record-level `head_sha` guard.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | per-suite `head_sha` |
| `packages/ai-parrot/src/parrot/sdd/scripts/converge.py` | MODIFY | per-suite attribution |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py` | MODIFY | test |
| `packages/ai-parrot/tests/sdd/test_converge.py` | MODIFY | two parametrized cases |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# report.py:16 — add `replace`:
from dataclasses import asdict, dataclass, field
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:36-52` — `@dataclass(frozen=True) class SuiteResult` with fields, in order: `suite: str`, `tests: int`, `passed: int`, `failed: int`, `errors: int`, `skipped: int`, `duration_s: float`, `exit_code: int`, `argv: tuple[str, ...]`, `status: str`, `nodes: tuple[tuple[str, str], ...] = ()`, `unmapped: int = 0`, `baseline: tuple[tuple[str, str], ...] = ()`.
- `report.py:342` — `def _record_from_payload(payload: dict[str, object]) -> TaskTestRecord:` builds each `SuiteResult(...)` with `item.get(...)` for the optional fields.
- `report.py:390` — `def append_suite(feature_id: str, task_id: str, result: SuiteResult, *, head_sha: str, base_ref: str, tier: str, source: str, note: str | None = None) -> Path | None:`; it merges with `suites[result.suite] = result` (line 415) and writes `asdict(record)`.
- `report.load_records(feature_id) -> (dict[str, TaskTestRecord], notes)`.
- `packages/ai-parrot/src/parrot/sdd/scripts/converge.py:426` — `def _record_result(record, feature, task_id, head, root, declared, rechecked) -> tuple[set[str], set[str | None]]:`; `record["suites"]` is a list of plain dicts (`vars(suite)`, built in `_suite_payloads`, line 372). The rule to change (line 475): `single = type(record["attempts"]) is int and record["attempts"] == 1`, used only in `elif single and status == "ok" and suite["exit_code"] == 0 and successes:`. The function returns early unless `record["head_sha"] == head`.
- Tests: `test_report.py` — `_result(suite="core", **changes)` (line 26), model test `test_append_suite_replaces_same_suite` (line 308). `test_converge.py` — parametrized `test_evidence_precedence` (line 178) with cases built from `_record(reports, task, head, **facts)` and `_suite(**facts)`; the case `"mixed"` (`attempts=2`, two suites without `head_sha`) expects `unevidenced` and must keep doing so.

### Does NOT Exist

- `SuiteResult.head_sha` — this task creates it. `TaskTestRecord.head_sha` exists and is unchanged.
- `TaskTestRecord.suite_heads` / a per-suite attempts counter — not introduced.
- `append_suite(..., suite_head=)` — the existing `head_sha` keyword is the value to stamp.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/converge.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_converge.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#SuiteResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#append_suite",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#_record_from_payload",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_record_result"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py`

```python
# 1. import: from dataclasses import asdict, dataclass, field, replace
# 2. class SuiteResult — add as LAST field (after `baseline`):
    head_sha: str = ""
    """Revision the suite ran at; "" in records written before this field existed."""
# 3. _record_from_payload — add to the SuiteResult(...) call:
            head_sha=item.get("head_sha", ""),
# 4. append_suite — anchor `                suites[result.suite] = result`
#    (verified: report.py:415, occurrences: 1) becomes:
                suites[result.suite] = replace(result, head_sha=head_sha)
```

**Why**: the field is last and defaulted, so every existing `SuiteResult(...)` call and every stored record
stays valid.

### MODIFY `packages/ai-parrot/src/parrot/sdd/scripts/converge.py`

```python
# anchor: `        single = type(record["attempts"]) is int and record["attempts"] == 1`
# (verified: converge.py:475, occurrences: 1). Replace with:
        suite_head = suite.get("head_sha") or ""
        # A suite that names its own revision is attributable whatever the record's attempt count; a suite
        # written before that field existed keeps the single-attempt rule.
        single = (
            suite_head == head
            if suite_head
            else type(record["attempts"]) is int and record["attempts"] == 1
        )
```

(The name `single` and the branch that uses it stay as they are.)

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py`

```python
def test_append_suite_records_head_sha():
    """FEAT-1107 AC16: every suite carries the revision it ran at."""
    report.append_suite("FEAT-695", "TASK-1", _result("a"), head_sha="one", base_ref="dev", tier="task", source="test")
    report.append_suite("FEAT-695", "TASK-1", _result("b"), head_sha="two", base_ref="dev", tier="task", source="test")
    records, notes = report.load_records("FEAT-695")
    assert not notes
    assert {item.suite: item.head_sha for item in records["TASK-1"].suites} == {"a": "one", "b": "two"}
    assert records["TASK-1"].head_sha == "two"
```

Place it next to `test_append_suite_replaces_same_suite`; it relies on the same report-root fixture that test uses.

### MODIFY `packages/ai-parrot/tests/sdd/test_converge.py`

```python
# 1. Add two rows to the parametrize list of test_evidence_precedence:
        ("multi-suite", "evidenced"),
        ("multi-suite-stale", "unevidenced"),
# 2. Add two branches to its if/elif chain:
    elif case == "multi-suite":
        suites = [_suite(head_sha=head), _suite(suite="second", head_sha=head)]
        _record(reports, TASKS[0], head, attempts=2, suites=suites)
        second["runs"] = [_run(TASKS[1], head)]
    elif case == "multi-suite-stale":
        suites = [_suite(head_sha="a" * 40), _suite(suite="second", head_sha="a" * 40)]
        _record(reports, TASKS[0], head, attempts=2, suites=suites)
```

### Steps (in order)

1. `report.py` and its test. 2. `converge.py` and the two cases. 3. Run the Validation Commands; update an
   existing assertion in the two listed test files only when it compares a stored suite with a `SuiteResult`
   that lacks `head_sha`.

### FILL IN checklist

- [ ] `tests/sdd_scripts/test_test_report.py` also exercises `append_suite`. It is a Validation Command, not a
  target: if it fails because of the new field, do not edit it — report it in the Completion Note (no failure
  is expected: the field is additive).

## Acceptance Criteria

Covers: AC16

- [ ] `append_suite` stores the run's `head_sha` on the suite it appends; old records load with `head_sha == ""`.
- [ ] A record with two passing suites whose `head_sha` equals HEAD is evidence with `attempts == 2`.
- [ ] Suites without `head_sha` and `attempts == 2` stay `unevidenced` (case `mixed`).
- [ ] `ruff check` is clean on the two source files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_converge.py -q`
- `pytest tests/sdd_scripts/test_test_report.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_append_suite_records_head_sha` | `test_report.py` | per-suite revision |
| `test_evidence_precedence[multi-suite]`, `[multi-suite-stale]` | `test_converge.py` | attribution |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the four listed files.

## Completion Note

*(filled at close)*
