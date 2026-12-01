# TASK-5771: Register the planner's `-m` markers in the nested-config strict-markers fixture

**Feature**: FEAT-913 — strict-markers fixture for the nested-config planner test (pytest 9)
**Spec**: `sdd/specs/test-scope-planner-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:8ed3f0d117f7`

---

## Context

`test_nested_config_preserves_repository_relative_junit_nodes` writes a synthetic `packages/a/pytest.ini` with only
`addopts = --strict-markers`. It runs the planner's argv, which carries
`-m "not e2e and not real_llm and not integration"`. pytest 9 validates `-m` names against the registered markers
when strict markers are on, so the run exits 4 (`Unknown marker(s) in '-m' expression`). No real config in the repo
enables strict markers. The fixture needs to register the markers it makes strict (spec §1).

---

## Scope

- Add `import re` to `test_planner.py`.
- In the test: build the plan and argv first. Then derive the marker names from `argv[argv.index("-m") + 1]` and
  assert they are non-empty. Then write `packages/a/pytest.ini` with `addopts = --strict-markers` and a `markers =`
  block registering each name.
- Extend the test docstring with the pytest 9 constraint: a strict-markers package must register the planner's
  markers.

**NOT in scope**: `planner.py`, `policy.py`, any other test, the stale comment in
`packages/ai-parrot-integrations/pyproject.toml`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` | MODIFY | strict-markers fixture registers the derived markers |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope.planner import OVERRIDE_MARKER_EXPRESSION, build_plan, marker_expression_for  # verified: test_planner.py:12
from parrot.flows.dev_loop.test_scope.report import parse_junit, with_report  # verified: test_planner.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py
# lines 3-6: from pathlib import Path / import os / import subprocess / import sys
def test_nested_config_preserves_repository_relative_junit_nodes(tmp_path: Path) -> None:  # line 19
    # :24 (package / "pytest.ini").write_text("[pytest]\naddopts = --strict-markers\n", encoding="utf-8")
    # :25-28 tests/test_example.py asserting pytestconfig.getini('addopts') == ['--strict-markers']
    # :30 plan = build_plan([_t(node, "a")], tier="feature", worktree=tmp_path, policy=ScopePolicy())
    # :32 argv = with_report(plan.invocations[0], junit)
    # :33-41 subprocess.run([sys.executable, "-m", "pytest", *argv[1:]], cwd=tmp_path, env={..., "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}, ...)
    # :42-44 returncode == 0; parse_junit(...).nodes == ((f"{node}::test_example", "passed"),)

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/policy.py
AGENT_MARKER_EXPRESSION: str = "not e2e and not real_llm and not integration"  # line 7
```

### Does NOT Exist
- ~~`import re` in `test_planner.py`~~ — added by this task.
- ~~a strict-markers setting in any pytest config of this repository~~ — none (`git grep`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py#test_nested_config_preserves_repository_relative_junit_nodes"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Derive the names from the emitted argv, never hard-code them: the test must survive a change of
  `AGENT_MARKER_EXPRESSION`.
- Keep `--strict-markers` and the `getini('addopts')` assertion: they prove the nested config is loaded.
- `black` line length 120.

---

## Implementation Blueprint

### `test_planner.py` (MODIFY)
```python
import re  # beside `import os` (line 4)

def test_nested_config_preserves_repository_relative_junit_nodes(tmp_path: Path) -> None:
    """<keep the first line>; add: pytest 9 validates ``-m`` names when strict markers are on, so a
    strict-markers package must register every marker the planner's expression names (issue:8ed3f0d117f7)."""
    package = tmp_path / "packages" / "a"
    tests = package / "tests"
    tests.mkdir(parents=True)
    # (tests / "test_example.py") unchanged
    node = "packages/a/tests/test_example.py"
    plan = build_plan(...)          # unchanged
    junit = tmp_path / "result.xml"
    argv = with_report(plan.invocations[0], junit)
    expression = argv[argv.index("-m") + 1]
    markers = sorted(set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expression)) - {"not", "and", "or"})
    assert markers, expression
    # FILL IN: write packages/a/pytest.ini = "[pytest]\naddopts = --strict-markers\nmarkers =\n" + one
    #   "    <name>: registered by the fixture (named in the planner's -m expression)\n" line per marker
    result = subprocess.run(...)    # unchanged, then the unchanged assertions
```

---

## Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` passes from the worktree with
      `PYTHONPATH=packages/ai-parrot/src` (pytest 9.2.0).
- [ ] No change outside `test_planner.py`.
- [ ] `ruff check` and `black --check` pass on the changed file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py -q`

---

## Test Specification

See spec §4 Unit Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`.
2. **Verify the Codebase Contract** before writing code.
3. **Update the per-spec index** → `"in-progress"` with `started_at`.
4. **Implement** following the scope, the codebase contract, and the notes above.
5. **Verify** all acceptance criteria are met.
6. **Close** with `scripts/sdd/close_task.sh` (from a worktree), fill in the Completion Note.

---

## Completion Note

Implemented by `/sdd-fix` (claude-code, 2026-11-30) in commit `8ff1674053`, resolving `issue:8ed3f0d117f7`.

- Root cause: pytest 9.2.0 `_validate_marker_names` (`_pytest/mark/__init__.py:296`). With strict markers on, every
  `-m` identifier must be registered. The synthetic package's `--strict-markers` probe registered none of the
  planner's `e2e` / `integration` / `real_llm`.
- Fix: the fixture now writes `packages/a/pytest.ini` after building the argv. The ini keeps
  `addopts = --strict-markers` and adds a `markers =` block derived from the emitted `-m` expression (non-empty
  asserted). The test docstring records the constraint.
- Validation: `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` → 23 passed (was 1 failed
  on dev). `ruff check` and `black --check` pass (base file was conformant; black wrapped the one new long line).
- No change to `planner.py` / `policy.py`: no repository pytest config enables strict markers (`git grep`).
