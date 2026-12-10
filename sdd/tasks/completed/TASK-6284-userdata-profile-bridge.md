# TASK-6284: Profile bridge: associate_id on EmployeeProfile

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 1 for FEAT-999.


## Scope

**Ladder**: R6 · reuses `EmployeeProfile` — verified: `parrot/auth/userinfo.py:44-77`; `get_profile` SELECT — `userinfo.py:168-170` · est. ~4 LOC

Binding spec row:

| M1: Profile bridge field | R6 | `EmployeeProfile` — verified: `parrot/auth/userinfo.py:44-77`; `get_profile` SELECT — `userinfo.py:168-170` | G1, AC2 | 1 field + 1 SELECT column + 1 kwarg | ~4 |

Add only `EmployeeProfile.employee_id`; extend get_profile SELECT and constructor. Update stale coexistence docstrings. Run the existing profile/email regression files; TASK-6287 adds the explicit associate_id mapping assertion in its declared test_session_profile.py target. No new or undeclared test file is modified here.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. No dependencies: modifies only auth/userinfo.py and runs existing profile/email regressions.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/userinfo.py` | MODIFY | Bridge the Navigator profile to the authoritative hierarchy key. |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
from parrot.auth.userinfo import EmployeeProfile, ManagerRef, UserInfoService
import pytest
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`auth/userinfo.py:44,77,149,197`: EmployeeProfile; get_profile(self, user_id: Any) -> EmployeeProfile | None; get_profile_by_email(self, email: str) -> EmployeeProfile | None. `tests/auth/test_userinfo_service.py:86,134`: _make_service(rows) and TestUserInfoService already provide a fake DB.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile`
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService`
- `sym:packages/ai-parrot/tests/auth/test_userinfo_service.py#_make_service`

### Does NOT Exist

- EmployeeProfile.employee_id does not exist until this task; EmployeeProfile.associate_oid is not requested.
- PermissionContext.employee_id does not exist; later consumers must use the profile bridge.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/auth/userinfo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile",
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#UserInfoService",
    "sym:packages/ai-parrot/tests/auth/test_userinfo_service.py#_make_service"
  ]
}
```

## Implementation Notes

Use the shared virtualenv from the main checkout. In the implementation worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-server/src`
so tests import the worktree. Keep logs under `artifacts/logs/FEAT-999/`.
Use black (120 columns), ruff on changed Python files, strict type hints, Google docstrings,
and async I/O. Blueprint gaps are planning markers: remove all unfinished placeholders
from completed implementation files. Do not copy ellipses or FILL IN markers into a final commit.
No Delegation Contract is signed: the remaining test bodies and behavior checks need implementation judgment.

## Implementation Blueprint

### Steps (in order)

1. Add the optional field and SELECT mapping — because hierarchy uses associate_id, not a guessed user-id prefix.
2. Update docstrings and run regressions — because PBAC consumers must retain existing behavior and old rows may omit the field.

### `packages/ai-parrot/src/parrot/auth/userinfo.py` (MODIFY)

Anchor `    manager: ManagerRef | None = None` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/auth/userinfo.py:77` (literal line search; re-check before editing).

Anchor `department_code, worker_type, manager_id, groups, programs` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/auth/userinfo.py:169` (literal line search; re-check before editing).

Anchor `            manager=manager,` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/auth/userinfo.py:192` (literal line search; re-check before editing).

```python
# AFTER: manager: ManagerRef | None = None (one occurrence)
employee_id: str | None = None
# SELECT: append associate_id after programs in get_profile, keeping $1 binding.
# EmployeeProfile constructor: AFTER manager=manager, add:
employee_id=row.get("associate_id"),
# FILL IN: rewrite the module and affected class docstrings as the single source
# for PBAC, SessionProfileResolver and the new toolkits (AC2, hard-cut contract).
```

**Why**: Bridge the Navigator profile to the authoritative hierarchy key.

### FILL IN checklist

- [ ] Finish docstring updates and verify the three fixed field/SELECT/constructor edits against AC2.

## Acceptance Criteria

- [ ] AC2: employee_id comes from associate_id; absent/NULL values remain None.
- [ ] User-id binding, manager lookup, TTL cache and email lookup behavior remain unchanged.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_userinfo_service.py packages/ai-parrot/tests/auth/test_userinfo_by_email.py -q`

## Test Specification

Run existing manager/cache/missing-row tests and email regressions; the email path delegates to get_profile. TASK-6287 owns the new E100/missing-column mapping assertions in test_session_profile.py, keeping this task within the spec edit-site list.

## Agent Instructions

1. Use `$sdd-start TASK-6284` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6284
- Feature: session-userdata-layer
- Implementation SHA: 941570966a39bfb05104b0a8d5863f45e9c32615
- Closed at (UTC): 2026-12-09T17:24:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 103.4s · Tokens: n/a (job total 677k/7k) |
