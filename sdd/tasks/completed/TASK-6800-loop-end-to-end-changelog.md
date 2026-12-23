# TASK-6800: End-to-end submission test and changelog

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6795, TASK-6796
**Assigned-to**: unassigned

---

## Context

The unit tests check each part. This one proves that they meet: a request in, a stored submission or a 422 out.

Implements spec §3 M4, M5. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: tests and release note only · est. 0 LOC

- Submit a Loop through the HTTP handler and read the stored data.
- Write the changelog entry.
- Write the tests listed below.

**NOT in scope**: bumping the version: the repository owner releases.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/tests/integration/test_loop_submit.py` | CREATE | End-to-end test |
| `packages/parrot-formdesigner/CHANGELOG.md` | MODIFY | Release note |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.api.handlers import FormAPIHandler  # verified: tests/integration/test_clone_rest.py:18
from parrot_formdesigner.services.registry import FormRegistry  # verified: services/registry.py:240
from parrot_formdesigner.core.resolution import resolve_rule_references  # verified: core/resolution.py:28
```

### Existing Signatures to Use
```python
# api/handlers.py — FormAPIHandler.submit_data(request); mounted like clone_form in tests/integration/test_clone_rest.py:
#   a wrapper sets request["tenant"] = request.match_info["tenant"] and calls the handler
```

### Does NOT Exist
- ~~a database in `tests/integration` by default~~ — use a fake storage that keeps what it receives
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/tests/integration/test_loop_submit.py",
      "action": "CREATE"
    },
    {
      "path": "packages/parrot-formdesigner/CHANGELOG.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

Use `aiohttp_client`, not a mocked request, so the JSON body goes through the real parser. Look at `tests/test_submit_merge.py` for the storage double.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M4, M5 and the files listed above; confirm each anchor with `grep -cF`.
2. Submit a Loop through the HTTP handler and read the stored data.
3. Write the changelog entry.
4. Write the tests, and see each one fail without its change.
5. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `tests/integration/test_loop_submit.py` — CREATE

```python
"""A Loop goes from the HTTP request to the stored submission (FEAT-1083)."""
# FILL IN: test_loop_submit_end_to_end — the form of spec §2:
#   1. two valid entries, value sent as "249" → 200, and the stored data has [{"item": "Printer", "value": 249.0}, …] in order;
#   2. second entry without `item` → 422 and errors["sales[1].item"] == ["Sale 2: Which item was sold? is required"];
#   3. sales_count 3 with two entries → 422 on "sales".
```

**Why**: Assert the literal keys and messages: the web app reads them.

### `CHANGELOG.md` — MODIFY

```markdown
<!-- occurrences of `## [Unreleased]`: 2. Use the FIRST one (line 5), followed by `### Added` and "Voice forms — barge-in" -->
<!-- AFTER that `### Added` -->
- **Loop question (FEAT-1083)**: an `ARRAY` of `GROUP` with a `repeat` block repeats its questions, driven by a button or by
  an integer question. Rules inside an entry read that entry first. The JSON Schema carries `x-repeat`.

<!-- under `### Changed` of the same block; create the heading if it is missing -->
- **The rows of every `ARRAY` are now validated (FEAT-1083)**, except relational `embed` arrays. A submission with a blank
  required row or a wrong type used to pass and is now rejected with keys like `names[0]`. Review forms with `ARRAY` fields
  before upgrading.
- HTML, A2UI, PDF, Adaptive Card, Teams, Telegram and audio refuse a form with a Loop.

<!-- under `### Fixed` of the same block; create the heading if it is missing -->
- Cloning a form with conditions no longer fails: the rules follow the new field identities (FEAT-1083).
```

**Why**: The second point is the one that can affect existing users, so it must be visible.

### FILL IN checklist

- [ ] test body

---

## Acceptance Criteria

- [ ] The Validation Contract of the spec passes.
- [ ] The changelog says that plain `ARRAY` rows are validated.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/integration/test_loop_submit.py -q`

---

## Completion Note

Added `tests/integration/test_loop_submit.py` (real handler, JSON body, fake storage) and the changelog entries.

- Validation: the end-to-end test passed; the spec's Validation Contract (all listed targets) passed, 704 tests.
- Seen failing: with `has_validated_rows` temporarily disabled the test fails (value stored as the string "249").
- The changelog names no consumer: it asks to review forms with `ARRAY` fields before upgrading.
- Version not bumped (the repository owner releases).
