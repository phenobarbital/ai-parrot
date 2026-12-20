# TASK-6683: Close REPL data IO gate gaps

**Feature**: FEAT-1061 — REPL data IO gate hardening
**Spec**: `sdd/specs/security-python-sanitizer-fixes.spec.md`
**Status**: pending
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
