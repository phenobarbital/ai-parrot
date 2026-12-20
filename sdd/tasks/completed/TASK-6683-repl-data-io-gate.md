# TASK-6683: Close REPL data IO gate gaps

**Feature**: FEAT-1061 — REPL data IO gate hardening
**Spec**: `sdd/specs/security-python-sanitizer-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:ebb0fe50bccb`

## Context

FEAT-1046 review confirmed secure REPL execution permits NumPy file read/write and pandas pickle write. The categorical deny set covers pandas read_csv/to_csv but omits reported operations. The issue crosses REPL scopes and is a security boundary.

## Scope

**Ladder**: R6 · reuses existing categorical IO deny checks · est. 15 LOC

Extend the existing check for save, load, savetxt, genfromtxt, tofile, fromfile, to_pickle, savez, savez_compressed, loadtxt and memmap. Ensure direct and aliased from-imports, attribute references and wildcard imports cannot bypass the categorical list. Deny ambiguous load under deny_data_io even when spelled json.load because it consumes a file-like object; preserve json.loads/dumps. Retain the explicit opt-out. Add both profile and normal secure REPL regressions without real external data access.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/python_sanitizer.py` | MODIFY | Extend existing categorical IO gate |
| `packages/ai-parrot/tests/test_pythonrepl_security.py` | MODIFY | Regressions for both profiles and execution |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.security.python_sanitizer import PythonCodeSanitizer, PythonExecutionPolicy, general_profile, data_analysis_profile
from parrot.tools.pythonrepl import PythonREPLTool
```

Verified in existing test module imports. Source sanitizer line 195 defines `_PANDAS_IO_NAMES`; line 393 defines `_walk(self, tree: ast.AST) -> List[str]`; line 491 defines `_check_attribute(self, node: ast.Attribute) -> Optional[str]`. `validate(self, code: str) -> ValidationResult` is the public gate. Existing gen/da/repl fixtures exercise it.

### Does NOT Exist

No alias-provenance tracking in the current AST walker and no separate NumPy IO policy.

## Complexity Contract

```json
{"schema_version":1,"targets":[{"path":"packages/ai-parrot/src/parrot/security/python_sanitizer.py","action":"MODIFY"},{"path":"packages/ai-parrot/tests/test_pythonrepl_security.py","action":"MODIFY"}],"contract_symbols":["sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#_PANDAS_IO_NAMES","sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#PythonCodeSanitizer._walk","sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#PythonCodeSanitizer._check_attribute","sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#PythonCodeSanitizer.validate"]}
```

## Implementation Blueprint

1. Extend the single existing categorical IO set (anchor `_PANDAS_IO_NAMES: FrozenSet[str] = frozenset(`, once, line 195) to include the specified APIs. Update its description to cover both data libraries.
2. At `if alias.name in _PANDAS_IO_NAMES:` (once, line 415), preserve alias-name denial and deny wildcard imports under deny_data_io. Review existing attribute check to ensure the shared set applies to a reference even without a call. Preserve current policy guards and return types.
3. In `test_pythonrepl_security.py`, add parameterized sanitizer tests near `class TestAllowlistGateInREPL:` (once) and execution tests inside that class. Use temporary files and assert denial prefix and absence of write effects. Check both profiles and explicit opt-out, including safe computation and json.loads.

### FILL IN checklist

- [ ] Cover all API spellings and alias forms in the spec.
- [ ] Confirm regression tests fail before the fix and pass afterward.
- [ ] Verify ordinary compute and opt-out behavior.

## Acceptance Criteria

- [ ] All reported IO operations denied under both default profiles.
- [ ] Import alias, wildcard and captured attribute paths denied.
- [ ] Secure REPL blocks representative operations before side effects.
- [ ] Safe compute, JSON loads/dumps and explicit opt-out remain functional.
- [ ] Validation passes and relevant changes are committed.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_pythonrepl_security.py -q`

## Agent Instructions

Implement only in the feature worktree. Verify source contracts and use the shared venv with worktree PYTHONPATH. Commit implementation and finalize with real task evidence; preserve the issue link for sdd-done.

## Completion Note

- Task: TASK-6683
- Feature: security-python-sanitizer-fixes
- Implementation SHA: cf04b88c4fc0c1dbadd48b0160b6b66cd94ac724
- Closed at (UTC): 2026-12-20T00:29:27+00:00
- Fix commits: cf04b88c4fc0c1dbadd48b0160b6b66cd94ac724

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 164.7s · Tokens: in 2546350 / out 12347 · Feedback: coder-feedback:8b76a8e4e4eb4131b3610aa2 |

### Feature review (after task closure): done with issues

- Fixed: `match` class patterns bound blocked attributes past the gate (second review-fix commit, pre-existing gap).
- Open, critical (issue:6f0b8c5c2afd): `tests/repl_worker/test_e2e.py::test_e2e_data_analysis_session` fails because altair `.save` is now denied. Needs an owner decision.
- Deferred: issue:39da06b861f6 and issue:38437ed5ab1a (file IO outside the listed names), issue:2612a87e2c82 (stale `chart.save` hint).

### Export helper (owner approved) and second review

- Added `export_chart` (spec section 11); issue:6f0b8c5c2afd and issue:2612a87e2c82 are fixed on this branch.
- Second review found three escapes (class patterns, mutable report directory, closure cells), fixed in daf5bdc708. That fix has no independent review.
- Still open: file IO outside the listed names (issue:39da06b861f6, issue:38437ed5ab1a).
