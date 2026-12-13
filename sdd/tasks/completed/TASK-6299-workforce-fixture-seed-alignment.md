# TASK-6299: Demo workforce fixture matches the seed identities

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

KI-6: the ontology seed maps E001 Ana/Finance, E002 Bruno/People, E003 Carla/Operations
(`agents/ontology_agent/company.seed.json:207-209`), but the directory fixture says E001 Alex/Operations,
E002 Sam/Finance and has no E003 (`agents/ontology_agent/workforce.fixture.json:4-11`), so directory
answers contradict the identity mapping. This task implements spec §3 Module 7 (goal G5, AC17).

---

## Scope

**Ladder**: R6 · reuses `agents/ontology_agent/workforce.fixture.json:4-11` and the seed mapping `company.seed.json:207-209` · est. ~8 LOC (data only)

- Replace the fixture's `employees` array with E001 `Ana Demo`/`Finance`, E002 `Bruno Demo`/`People`,
  and a new E003 `Carla Demo`/`Operations`. E003 gets no labor records, so the test script's L6 case
  keeps its "no rows" outcome. Every record row keeps its `employee_id`.
- Update `packages/ai-parrot-tools/tests/test_demo_workforce.py`: the profile assertions use Ana Demo /
  Finance; the test's extra Operations employee becomes E004 (E003 is now in the fixture, and a
  duplicate id fails fixture validation); the Operations listing becomes `["E003", "E004"]`.

**NOT in scope**:
- `company.seed.json` (it is the source of truth), the toolkit (`parrot_tools/demo_workforce.py`), the
  wiki and `TEST_SCRIPT.md` (TASK-6302 updates their names).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent/workforce.fixture.json` | MODIFY | employees E001/E002 renamed + re-departmented, E003 added |
| `packages/ai-parrot-tools/tests/test_demo_workforce.py` | MODIFY | assertions follow the new names; extra employee E004 |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09.

### Verified Imports
```python
from parrot_tools.demo_workforce import DemoWorkforceToolkit  # verified: packages/ai-parrot-tools/tests/test_demo_workforce.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py
#   employee rows: employee_id pattern ^E[0-9]{3}$ (line 26), department min_length=1 (line 28)
async def employees_by_department(self, department: str) -> list[dict[str, Any]]:  # line 154 — sorted by employee_id (168-171)

# agents/ontology_agent/workforce.fixture.json — "employees" array lines 2-13:
#   E001 "Alex Demo" (line 5) / "Operations" (line 6); E002 "Sam Demo" (line 10) / "Finance" (line 11)

# packages/ai-parrot-tools/tests/test_demo_workforce.py
def test_fixture_integrity(...)        # line 25 — duplicate employee ids are rejected (31-34)
async def test_directory_tools(...)    # line 73
#   77: fixture["employees"].append({"employee_id": "E003", "name": "Taylor Demo", "department": "Operations"})
#   85: "name": "Alex Demo",   86: "department": "Operations",
#   93: assert (await toolkit.employee_profile("E001"))["name"] == "Alex Demo"
#   105: assert [employee["employee_id"] for employee in operations] == ["E001", "E003"]
```

### Does NOT Exist
- ~~labor records for E003~~ — none, and none are to be added (L6 expects "no rows").
- ~~an `E004` in the fixture~~ — E004 exists only inside `test_directory_tools`, appended at run time.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/ontology_agent/workforce.fixture.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot-tools/tests/test_demo_workforce.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py#DemoWorkforceToolkit.employees_by_department"
  ]
}
```

---

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6299",
  "spec_path": "sdd/specs/ontology-intent-router-fixes.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "agents/ontology_agent/workforce.fixture.json",
      "action": "modify",
      "expected_sha256": "ec0692a8545013c95492ec43a5f2832c44089bfc1d00544cbbaa2a83808d3f49",
      "planned_changes": "Replace the whole top-level employees array (lines 2-13) with the array in impl-fixture-employees. Leave contracts, time_entries, leave_balances and absences byte-identical.",
      "blocks": ["impl-fixture-employees"]
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_demo_workforce.py",
      "action": "modify",
      "expected_sha256": "9788038751f4c1bd1437eafd9b43bcc4e45b05298a70b90a3681478ce53322ed",
      "planned_changes": "Apply the five line replacements in impl-workforce-test (lines 77, 85, 86, 93, 105); nothing else changes.",
      "blocks": ["impl-workforce-test"]
    }
  ],
  "references": [
    {
      "path": "agents/ontology_agent/company.seed.json",
      "sha256": "e22735e7f5c2b4bf1e90fc0ef98b3ea0c2b12f1abb474e45daeef65a9cb93b03",
      "start_line": 207,
      "end_line": 209,
      "purpose": "Seed identity mapping the fixture must match"
    }
  ],
  "implementation_blocks": ["impl-fixture-employees", "impl-workforce-test"],
  "acceptance_criteria": [
    "workforce.fixture.json employees are E001 Ana Demo/Finance, E002 Bruno Demo/People, E003 Carla Demo/Operations",
    "No labor record references E003",
    "pytest packages/ai-parrot-tools/tests/test_demo_workforce.py passes"
  ],
  "validation_commands": [["pytest", "packages/ai-parrot-tools/tests/test_demo_workforce.py", "-q"]]
}
```

```json id=impl-fixture-employees
  "employees": [
    {
      "employee_id": "E001",
      "name": "Ana Demo",
      "department": "Finance"
    },
    {
      "employee_id": "E002",
      "name": "Bruno Demo",
      "department": "People"
    },
    {
      "employee_id": "E003",
      "name": "Carla Demo",
      "department": "Operations"
    }
  ],
```

```python id=impl-workforce-test
# Apply to packages/ai-parrot-tools/tests/test_demo_workforce.py — five single-line replacements.
# line 77
    fixture["employees"].append({"employee_id": "E004", "name": "Taylor Demo", "department": "Operations"})
# line 85
        "name": "Ana Demo",
# line 86
        "department": "Finance",
# line 93
    assert (await toolkit.employee_profile("E001"))["name"] == "Ana Demo"
# line 105
    assert [employee["employee_id"] for employee in operations] == ["E003", "E004"]
```

Revalidate both target hashes when the task starts. If either differs, refresh this packet in the task
file against the current file before running `writer_generate`; never apply a stale packet.

---

## Implementation Notes

### Key Constraints
- The `employees` block replaces exactly lines 2-13 of the fixture; keep 2-space JSON indentation and the
  trailing comma before `"contracts"`.
- E003 must have no record in any record list.
- `test_directory_tools` mutates its own copy of the fixture; E004 is the test's synthetic extra
  Operations employee and never lands in the committed fixture.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the fixture's `employees` array with `impl-fixture-employees` — *why*: AC17, the seed is the source of truth.
2. Apply the five test-line replacements in `impl-workforce-test` — *why*: the assertions named the old employees, and E003 would now be a duplicate id.
3. Run the validation command — *why*: `test_fixture_integrity` and `test_labor_kinds_and_periods` read the committed fixture.

### `agents/ontology_agent/workforce.fixture.json` (MODIFY)
```json
// occurrences: 1 (verified: grep -c '"name": "Alex Demo",' agents/ontology_agent/workforce.fixture.json)
// REPLACE lines 2-13 (`  "employees": [` through its closing `  ],`) with block impl-fixture-employees.
```
**Why**: names and departments are fixed by spec §3 Module 7.

### `packages/ai-parrot-tools/tests/test_demo_workforce.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -c on the five verbatim lines quoted in the Codebase Contract;
#   '"department": "Operations"' alone occurs 2× (77, 86) — replace line 86 by its line number, inside the profile dict)
# Apply block impl-workforce-test.
```
**Why**: keeps `test_directory_tools` exercising a two-employee Operations listing.

### FILL IN checklist
- [ ] none — the design is complete (see the Delegation Contract)

---

## Acceptance Criteria

- [ ] AC17 — `workforce.fixture.json` employees match the seed (E001 Ana Demo/Finance, E002 Bruno Demo/People,
      E003 Carla Demo/Operations) and `test_demo_workforce.py` passes.
- [ ] `test_fixture_integrity` still passes with the new names and E003.

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_demo_workforce.py -q`

---

## Test Specification

Spec §4: `test_fixture_integrity` (updated — keeps its shape with the new names and E003) and
`test_directory_tools` (renamed assertions, E004 extra employee).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`).
2. Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`.
3. Commit only the two listed files; close with `parrot sdd task close TASK-6299 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6299
- Feature: ontology-intent-router-fixes
- Implementation SHA: 32a7e6562830968453f9aaeedccfd04fb8b93e7d
- Closed at (UTC): 2026-12-09T19:32:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 91s · Tokens: n/a |
