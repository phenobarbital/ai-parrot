# TASK-6699: Extend categorical REPL I/O denial

**Feature**: FEAT-1066 — REPL I/O gate and filesystem confinement
**Spec**: `sdd/specs/security-python-sanitizer-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:38437ed5ab1a`
**Discovered-from**: `issue:39da06b861f6`

## Context

Implement M1: categorical gate in the feature spec, for the linked major vulnerability reports. Claim actor: `agent:sdd-fix:bbabc821`.

## Scope

**Ladder**: R6 · reuses existing mechanisms in spec §3 (M1: categorical gate)

Extend security gate for all enumerated routes and verify both profiles, opt-out, normal compute and export_chart. Reject representative file actions before side effects.

Implement only this module and listed tests. Related modules have separate tasks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/python_sanitizer.py` | MODIFY | Extend categorical name and import checks |
| `packages/ai-parrot/tests/test_pythonrepl_security.py` | MODIFY | Add both-profile regressions |

## Codebase Contract (Anti-Hallucination)

Use existing `_PANDAS_IO_NAMES` (:213), `_walk(self, tree: ast.AST) -> List[str]` (:423), `_check_import_root(self, root: str) -> Optional[str]` and `_check_attribute(self, node: ast.Attribute) -> Optional[str]` (:536). `validate(self, code: str) -> ValidationResult` (:375) is the existing entry point. The current import root check sees only the root segment. There is no receiver provenance tracker.

Verified test imports in `packages/ai-parrot/tests/test_pythonrepl_security.py`: `from parrot.security.python_sanitizer import PythonCodeSanitizer, PythonExecutionPolicy, general_profile, data_analysis_profile`. Fixtures `gen`, `da` and class `TestDataIOGateGaps` (:245) are present.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/security/python_sanitizer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/test_pythonrepl_security.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#_PANDAS_IO_NAMES",
    "sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#PythonCodeSanitizer._walk",
    "sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#PythonCodeSanitizer._check_attribute",
    "sym:packages/ai-parrot/src/parrot/security/python_sanitizer.py#PythonCodeSanitizer._check_import_root"
  ]
}
```

## Implementation Blueprint

1. In `packages/ai-parrot/src/parrot/security/python_sanitizer.py`, anchor `_PANDAS_IO_NAMES: FrozenSet[str] = frozenset(` (one occurrence). Add the complete named I/O inventory in §3 M1, including format writers and native library access. Keep the existing attribute and import-from name checks; add full dotted module checks at `if isinstance(node, ast.Import):` and `elif isinstance(node, ast.ImportFrom):` under `deny_data_io`, covering aliases. Do not blanket-deny pandas computation such as DataFrame.rename. Keep existing opt-out semantics.
2. In `packages/ai-parrot/tests/test_pythonrepl_security.py`, anchor `class TestDataIOGateGaps:` (one occurrence). Parameterize the exact reports plus dotted imports/aliases and captured function references in both profiles. Add direct REPL probes using tmp_path and verify sentinel contents. Preserve in-memory compute and trusted opt-out. The `export_chart` helper calls rendering internally; retain its existing tests.

### Fill in checklist

- [ ] Verify each anchor and signature against current worktree.
- [ ] Apply all listed edits and focused regression tests.
- [ ] Run validation and inspect actual side effects / response evidence.

## Acceptance Criteria

- [ ] Spec AC1: Extend security gate for all enumerated routes and verify both profiles, opt-out, normal compute and export_chart. Reject representative file actions before side effects.
- [ ] Focused regression tests pass without unrelated behavior changes.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_pythonrepl_security.py -q`

## Completion Note

- Task: TASK-6699
- Feature: security-python-sanitizer-fixes-2
- Implementation SHA: c93b73f757098fcdbdeb3f66c6b2e1951dc21caa
- Closed at (UTC): 2026-12-20T16:00:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 253s · Tokens: n/a |
