# TASK-5774: PythonLayout detector and layout-aware selection (impact, mirror, select)

**Feature**: FEAT-916 — layout-aware test selection and PYTHONPATH for flat and src Python repositories
**Spec**: `sdd/specs/test-scope-baseline-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:22669b4a0eaf`

---

## Context

The FEAT-699 selector maps only `packages/<dist>/src/<top>/…` sources. Foreign flat-layout repositories
(`querysource`, `navigator-auth`, `flowtask`) get no mirrored or impacted tests for a change under `<pkg>/`. This task
adds the stdlib `PythonLayout` detector (spec §2) and uses it for the import index, impact, core detection, the file
mirror, and `plan_tests`' "package source changed" check. PYTHONPATH is TASK-5775.

---

## Scope

- Create `test_scope/layout.py` with `ROOT_DISTRIBUTION` and `PythonLayout` exactly as in spec §2 / §3 M1.
- `impact.py`:
  - `INDEX_CACHE_PREFIX` → `"parrot-test-scope-index-v2-"`;
  - `module_name_for(path, layout=None)` delegates to `(layout or PythonLayout()).module_name(path)`;
  - `ImportIndex.layout` field. `build` detects the layout, globs `layout.source_globs()` (deduplicated, sorted) and
    stores `layout.distribution(rel)`. The `load_or_build` cache hit passes `layout=PythonLayout.detect(worktree)`;
  - `impacted_tests` / `detect_core` use `index.layout.module_name` / `index.layout.distribution`.
- `mirror.py`: `pytest_file_targets(files, worktree_path, layout=None)` and
  `pytest_file_target_for(path, worktree_path, layout=None)`. Detect once when `None`. Replace the packages-only
  source branch with `layout._split` (tests root `layout.tests_root(dist)`, subdirs `module_parts[1:-1]`, the same
  walk-up). Keep the `tests/…` and `packages/<dist>/tests/…` branches as they are.
- `select.py`: in `plan_tests`, `layout = PythonLayout.detect(worktree)` and
  `package_sources_changed = any(layout.module_name(path) is not None for path in changed_files)`.
- Tests: new `test_layout.py`; additions to `test_mirror.py`, `test_impact.py`, `test_select.py` (spec §4, M1 rows).

**NOT in scope**: `baseline.py`, `select_tests.py` (TASK-5775); `mirror.pytest_target_for` / `pytest_targets` /
`distribution_of`; `test_scope/__init__.py` exports; `regen_core_paths.py`; any `sdd/config.json` field.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/layout.py` | CREATE | `PythonLayout` detector |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py` | MODIFY | layout-aware index, impact, core |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/mirror.py` | MODIFY | layout-aware file mirror |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/select.py` | MODIFY | layout-aware `package_sources_changed` |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_layout.py` | CREATE | detector tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_mirror.py` | MODIFY | flat / src mirror test |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_impact.py` | MODIFY | flat index / default `module_name_for` tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_select.py` | MODIFY | flat fallback plan test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .mirror import distribution_of  # verified: impact.py:18, select.py:11
from .impact import ImportIndex, detect_core, impacted_tests, module_name_for  # verified: select.py:10
from parrot.flows.dev_loop.test_scope.mirror import pytest_file_target_for, pytest_file_targets, pytest_target_for  # verified: test_mirror.py:7
```

### Existing Signatures to Use
```python
# impact.py
INDEX_CACHE_PREFIX: str = "parrot-test-scope-index-"  # line 21
def module_name_for(path: str) -> str | None:  # line 25 (len(parts) < 5 or parts[0] != "packages" or parts[2] != "src" → None)
class ImportIndex:  # line 111 — @dataclass; by_module, src_importers, module_dist, skipped (field(default_factory=…))
    def build(cls, worktree: Path) -> "ImportIndex":  # line 121 — :126 glob("packages/*/src/**/*.py"), :128 module_name_for(rel), :131 distribution_of(rel)
    def load_or_build(cls, worktree: Path) -> "ImportIndex":  # line 172 — :191-196 cls(by_module=…, src_importers=…, module_dist=…, skipped=…)
def impacted_tests(index, changed, *, worktree, depth) -> list[str]:  # line 234 — :236 start = {… module_name_for(path) …}
def detect_core(index, changed, *, policy) -> list[CoreHit]:  # line 264 — :268 module_name_for(path), :274 own = distribution_of(path)

# mirror.py
def pytest_file_targets(files: Sequence[str], worktree_path: str) -> list[str]:  # line 89
def pytest_file_target_for(path: str, worktree_path: str) -> str | None:  # line 94
    # :116 tests/ → itself; :118 `if len(parts) < 4 or parts[0] != "packages": return None`;
    # :121-136 tests_root=("packages", dist, "tests"); rest[0]=="tests" → itself; rest[0]=="src" → walk-up

# select.py
def plan_tests(*, worktree, changed_files, tier, declared=(), contract=None, policy=None, registry=None):  # line 149
    # :209 package_sources_changed = any(module_name_for(path) is not None for path in changed_files)

# callers that keep their signatures
# runners/pytest.py:41  return pytest_file_targets(list(changed), str(worktree))
# nodes/qa.py:645,650   _scope_mirror.pytest_file_targets(files, worktree_path) / pytest_file_target_for(path, worktree_path)
# scripts/sdd/regen_core_paths.py:61  module = module_name_for(rel)
```

### Does NOT Exist
- ~~`test_scope/layout.py`~~, ~~`PythonLayout`~~, ~~`ImportIndex.layout`~~ — created by this task.
- ~~a src/ dir or flat package at ai-parrot's repo root~~ — none; ai-parrot detects an empty layout.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/layout.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/mirror.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/select.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_layout.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_mirror.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_impact.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_select.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py#module_name_for",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py#ImportIndex",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/mirror.py#pytest_file_target_for",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/select.py#plan_tests"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- stdlib only, relative imports inside the kernel (`from .layout import PythonLayout`); the kernel is also imported by
  path as top-level `test_scope`.
- ai-parrot output must stay identical: `PythonLayout.detect(<ai-parrot root>)` is empty, so `source_globs()` is
  `("packages/*/src/**/*.py",)` and every mapping falls into the packages branch.
- `detect` never raises: wrap `tomllib.loads` / file reads in `except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError)`;
  ignore a non-string `[project].name`.
- `black` line length 120; Google-style docstrings.

---

## Implementation Blueprint

### `layout.py` (CREATE)
```python
"""Python source-layout detection for test selection (FEAT-916). Stdlib only."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT_DISTRIBUTION: str = "root"


def _normalize(name: str) -> str:
    """PEP 503-style name → importable directory name (``navigator-auth`` → ``navigator_auth``)."""
    return re.sub(r"[-_.]+", "_", name).lower()


@dataclass(frozen=True)
class PythonLayout:
    src_packages: tuple[str, ...] = ()
    flat_packages: tuple[str, ...] = ()

    @classmethod
    def detect(cls, worktree: Path) -> PythonLayout:
        # src: sorted(d.name for d in (worktree / "src").iterdir() if (d / "__init__.py").is_file()) when src/ is a dir
        # flat: [project].name of worktree/pyproject.toml → _normalize → keep when worktree/<n>/__init__.py is a file
        ...

    def _split(self, path):  # table in spec §2
        ...
    def module_name(self, path):  # .py only; drop ".py"; pop "__init__"; ".".join(...) or None
        ...
    def distribution(self, path):  # _split or raise ValueError(f"not a Python source path: {path}")
        ...
    def tests_root(self, distribution):  # "tests" if distribution == ROOT_DISTRIBUTION else f"packages/{distribution}/tests"
        ...
    def source_globs(self):
        ...
    def pythonpath(self, checkout, *, first=None):  # TASK-5775 consumes it; implemented and tested here
        ...
```

### `mirror.py` (MODIFY) — source branch of `pytest_file_target_for`
```python
    if parts[0] == "tests":
        return "/".join(parts)
    if len(parts) >= 3 and parts[0] == "packages" and parts[2] == "tests":
        return "/".join(parts)
    layout = layout if layout is not None else PythonLayout.detect(Path(worktree_path))
    split = layout._split(path)
    if split is None or len(split[1]) < 2:
        return None
    distribution, module_parts = split
    tests_root = tuple(PurePosixPath(layout.tests_root(distribution)).parts)
    test_name = f"test_{PurePosixPath(module_parts[-1]).stem}.py"
    subdirs = module_parts[1:-1]
    # unchanged walk-up loop over (*tests_root, *subdirs[:depth], test_name)
```
Old behaviour to keep: `packages/<dist>/tests/…` returned itself only when `len(parts) >= 4`, and any other
`packages/<dist>/<x>` with `<x> != "src"` returned None. Both still hold: `_split` only accepts `packages/<d>/src/…`.

---

## Acceptance Criteria

- [ ] `pytest` on `test_layout.py`, `test_mirror.py`, `test_impact.py`, `test_select.py`, `test_core_paths.py`,
      `test_stdlib_only.py` passes from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] Existing tests in those files pass unmodified.
- [ ] No change outside the eight listed files.
- [ ] `ruff check` and `black --check -l 120` pass on every changed file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_layout.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_mirror.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_impact.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_select.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_core_paths.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_stdlib_only.py -q`

---

## Test Specification

See spec §4 Unit Tests (M1 rows).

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

**Completed**: 2026-12-01 by claude-code:sdd-fix (`agent:sdd-fix:3954f8c5`) · code commit `896b44020c`
**Resolves (with TASK-5775)**: `issue:22669b4a0eaf`

- `layout.py` created as specified (`ROOT_DISTRIBUTION`, `PythonLayout` with `detect`, `_split`, `module_name`,
  `distribution`, `tests_root`, `source_globs`, `pythonpath`). `detect` swallows `OSError`, `UnicodeDecodeError` and
  `TOMLDecodeError`, and ignores a non-string or blank `[project].name`.
- `impact.py`: cache prefix `parrot-test-scope-index-v2-`; `module_name_for(path, layout=None)`; `ImportIndex.layout`;
  `build` globs `layout.source_globs()` (deduplicated set, sorted). `rel` is now `relative_to(...).as_posix()`, which
  is identical on POSIX. `impacted_tests` and `detect_core` use `index.layout`. The unused `distribution_of` import was
  dropped; `test_scope/__init__.py` re-exports it from `mirror`.
- `mirror.py`: optional `layout` on `pytest_file_targets` / `pytest_file_target_for`. The `packages/<dist>/tests/…`
  branch is kept with the old `len(parts) >= 4` bound; source paths go through `layout._split`.
- `select.py`: `plan_tests` detects the layout for `package_sources_changed`; `module_name_for` is no longer imported
  there.
- Tests: `test_layout.py` (7 tests, 11 cases) plus one new test each in `test_mirror.py` (2 cases), `test_impact.py` (2)
  and `test_select.py` (1). The validation set (`test_layout`, `test_mirror`, `test_impact`, `test_select`,
  `test_core_paths`, `test_stdlib_only`) gives 51 passed. Before the new tests, 88 existing tests across
  mirror/impact/select/select_contract_mode/core_paths/stdlib_only/green_cache/runner_pytest/qanode_feature_tier/planner
  passed unmodified on the new kernel.
- Against the main checkout's old kernel (test copies run from the scratchpad), the 5 new mirror/impact/select cases fail
  and `test_layout.py` cannot be collected, as expected.
- `ruff check` clean; `black -l 120` reformatted `layout.py` only.
- Process note: `parrot sdd task graph <clone index>` reported `test-contract-operand-missing` for `test_layout.py`
  because the CLI resolves its root to the main checkout. `python -m parrot.sdd.scripts.check_task_graph <index>
  --root <clone>` was clean.
