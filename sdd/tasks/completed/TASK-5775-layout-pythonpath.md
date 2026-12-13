# TASK-5775: Baseline and worktree PYTHONPATH from the detected layout

**Feature**: FEAT-916 — layout-aware test selection and PYTHONPATH for flat and src Python repositories
**Spec**: `sdd/specs/test-scope-baseline-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5774
**Assigned-to**: unassigned
**Discovered-from**: `issue:22669b4a0eaf`

---

## Context

`baseline._baseline_pythonpath` adds only `packages/*/src` (with `ai-parrot` first for the `root` distribution), and
`select_tests._worktree_env` adds only `<worktree>/packages/*/src`. In a flat or src repository neither adds the
checkout's own package, so the baseline and worktree runs import the main checkout through the shared venv's
editable install. TASK-5774 adds `PythonLayout.pythonpath`. This task wires it into both call sites (spec §2 items
4 and 5).

---

## Scope

- `baseline.py`: `from .layout import PythonLayout`; `_baseline_pythonpath(checkout, src_dist)` returns
  `os.pathsep.join(PythonLayout.detect(checkout).pythonpath(checkout, first=src_dist))`. Update its docstring.
  `_classify_group` is unchanged.
- `select_tests.py`: in `_worktree_env`, load the kernel (`_load_kernel()`), then
  `import test_scope.layout as layout_mod  # noqa: PLC0415 — path-dependent import`, then
  `sources = layout_mod.PythonLayout.detect(worktree).pythonpath(worktree)`. The rest of the function is unchanged:
  prepend when non-empty, keep the inherited value last. Update the docstring.
- Tests: `test_baseline.py::test_baseline_pythonpath_flat_and_src_layouts` and
  `test_select_tests_base_ref.py::test_worktree_env_prepends_flat_and_src_roots` (spec §4, M2 rows).

**NOT in scope**: `_classify_group`'s `src_dist = "ai-parrot" if dist == "root" else dist`; `_run_in_worktree`;
per-worktree venvs (FEAT-805 Module 4).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py` | MODIFY | layout PYTHONPATH |
| `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` | MODIFY | layout PYTHONPATH for worktree runs |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py` | MODIFY | flat / src baseline PYTHONPATH test |
| `packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py` | MODIFY | flat / src worktree env test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .datatypes import BaselineVerdict  # verified: baseline.py:21 (relative kernel imports)
import test_scope.green_cache as green_cache  # noqa: PLC0415 — path-dependent import; pattern verified: select_tests.py:468
```

### Existing Signatures to Use
```python
# baseline.py
def _baseline_pythonpath(checkout: Path, src_dist: str) -> str:  # line 139 — :150 first = checkout / "packages" / src_dist / "src"
#   :151 others = sorted(...glob("*/src") if path.is_dir() and path != first); :152 os.pathsep.join(...)

# select_tests.py
def _load_kernel() -> ModuleType:  # line 25
def _worktree_env(worktree: Path) -> dict[str, str]:  # line 203 — :218 sources = sorted(... (worktree / "packages").glob("*/src") ...)
#   :219-221 prepend when sources, inherited PYTHONPATH last

# layout.py (TASK-5774)
class PythonLayout:
    @classmethod
    def detect(cls, worktree: Path) -> "PythonLayout": ...
    def pythonpath(self, checkout: Path, *, first: str | None = None) -> list[str]: ...

# tests
# test_baseline.py:217 test_baseline_pythonpath_lists_every_checkout_src(tmp_path) — must keep passing
# test_select_tests_base_ref.py:26, :36, :42 — the three _worktree_env tests must keep passing
```

### Does NOT Exist
- ~~a `--pythonpath` flag on `select_tests`~~ — none; the env is derived from the tree.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py#_baseline_pythonpath",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py#_worktree_env"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- ai-parrot unchanged: an empty layout yields `packages/<first>/src` (when it exists) followed by the other sorted
  `packages/*/src`. The only difference from today is that a missing `packages/<first>/src` is dropped.
- `black` line length 120; Google-style docstrings.

---

## Implementation Blueprint

### `baseline.py` (MODIFY)
```python
from .layout import PythonLayout


def _baseline_pythonpath(checkout: Path, src_dist: str) -> str:
    """Return a PYTHONPATH that imports the checkout's own sources (FEAT-830, FEAT-916). ..."""
    return os.pathsep.join(PythonLayout.detect(checkout).pythonpath(checkout, first=src_dist))
```

### `select_tests.py` (MODIFY)
```python
def _worktree_env(worktree: Path) -> dict[str, str]:
    """... every detected import root of ``worktree`` (``packages/*/src``, ``src``, or the root of a flat layout) ..."""
    env = dict(os.environ)
    _load_kernel()
    import test_scope.layout as layout_mod  # noqa: PLC0415 — path-dependent import

    sources = layout_mod.PythonLayout.detect(worktree).pythonpath(worktree)
    if sources:
        ...  # unchanged
    return env
```

---

## Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py`
      passes from the worktree with `PYTHONPATH=packages/ai-parrot/src`, existing tests unmodified.
- [ ] No change outside the four listed files.
- [ ] `ruff check` and `black --check -l 120` pass on every changed file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py -q`

---

## Test Specification

See spec §4 Unit Tests (M2 rows).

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

**Completed**: 2026-12-01 by claude-code:sdd-fix (`agent:sdd-fix:3954f8c5`) · code commit `91ad05061d`
**Resolves (with TASK-5774)**: `issue:22669b4a0eaf`

- `baseline.py`: `_baseline_pythonpath` returns `os.pathsep.join(PythonLayout.detect(checkout).pythonpath(checkout,
  first=src_dist))`; `_classify_group` is unchanged. A missing `packages/<src_dist>/src` is now dropped instead of
  listed (no effect in ai-parrot, where it exists).
- `select_tests.py`: `_worktree_env` loads the kernel and uses `test_scope.layout.PythonLayout.detect(worktree)
  .pythonpath(worktree)`. Prepend and inherited-last logic unchanged.
- Tests: `test_baseline.py::test_baseline_pythonpath_flat_and_src_layouts` and
  `test_select_tests_base_ref.py::test_worktree_env_prepends_flat_and_src_roots` (2 cases). Validation set → 21 passed.
  The existing `_worktree_env` / `_baseline_pythonpath` tests are unmodified and pass. Neighbouring
  `test_worktree_environment.py` + `test_scripts_ledger_worktree.py` → 212 passed; `test_stdlib_only.py` +
  `tests/sdd_scripts/test_test_report.py` pass.
- The 3 new cases fail against the main checkout's old code (scratchpad copies).
- Read-only check on real repositories (kernel loaded by path, `ImportIndex.build` in memory, no cache written):
  querysource and navigator-auth detect as flat (`querysource`, `navigator_auth`) with `pythonpath == [<repo root>]`.
  The mirror maps `querysource/auth/credentials.py` → `tests/auth/test_credentials.py` and
  `navigator_auth/mfa/login.py` → `tests/test_login.py`; impacted tests are found (27 and 38).
- `ruff check` clean; `black -l 120` unchanged.
