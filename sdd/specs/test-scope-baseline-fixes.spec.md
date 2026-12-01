---
type: feature
base_branch: dev
feature_id: FEAT-916
projects: [ai-parrot]
tags: [dev-loop, test-scope, foreign-repo, ledger-fix]
discovered_from: issue:22669b4a0eaf
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: layout-aware test selection and PYTHONPATH for flat and src Python repositories

**Feature ID**: FEAT-916
**Date**: 2026-12-01
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger `issue:22669b4a0eaf` (minor feature_gap, from FEAT-633 v1.1, split out of `issue:dee91130fa06`). The FEAT-699
test selector only understands ai-parrot's workspace layout, `packages/<dist>/src/<top>/…` plus `tests/` and
`packages/<dist>/tests/`. Foreign Python repositories that run FEAT-699 get no fallback selection, and their
baseline and worktree runs import the wrong tree.

Verified for this spec on 2026-12-01 against `origin/dev` `f31122019b`:

- The local foreign repositories with the packaged flow (`querysource`, `navigator-auth`, `flowtask`) are all **flat
  layout**: `<pkg>/__init__.py` and `tests/` at the repo root, a root `.venv`, and a `pyproject.toml` whose
  `[project].name` normalizes to the package directory (`querysource`, `navigator-auth` → `navigator_auth`,
  `flowtask`). Two of them commit `sdd/config.json` with `test_command: null`, so they run the FEAT-699 path.
  ai-parrot's root `[project].name` is `ai-parrot-workspace`, and no `ai_parrot_workspace/` exists.
- `impact.module_name_for` (`impact.py:25-38`) maps only `packages/<dist>/src/<top>/…`. `ImportIndex.build` globs
  only `packages/*/src/**/*.py` (`impact.py:126`) and stores `distribution_of(rel)` per module (`:131`). A change to
  `querysource/x.py` therefore has no module, no importers and no impacted tests. `select.plan_tests` sees no
  "package source changed" (`select.py:209`).
- `mirror.pytest_file_target_for` (`mirror.py:94-136`), the pytest adapter's `mirror_targets` (`runners/pytest.py:39-41`)
  and QANode (`nodes/qa.py:645-650`) return `None` for any path outside `tests/` and `packages/<dist>/` (`mirror.py:118`).
- `baseline._baseline_pythonpath` (`baseline.py:139-152`) builds `checkout/packages/<src_dist>/src` plus every other
  `packages/*/src`. For distribution `root` it uses `src_dist = "ai-parrot"` (`baseline.py:159`). In a flat repo
  both entries are missing, so the baseline imports whatever the shared venv's editable install points at, which
  is the main checkout.
- `select_tests._worktree_env` (`sdd/scripts/select_tests.py:203-222`) prepends every `<worktree>/packages/*/src`
  so worktree runs import the worktree. In a flat repo it adds nothing. `navigator-auth` has no root `conftest.py`,
  so its worktree runs import the main checkout's package.

### Goals
- One stdlib detector, `test_scope/layout.py` `PythonLayout`, recognizes three layouts: `packages/<dist>/src/<top>/…`
  (today), `src/<pkg>/…` (src layout) and a root `<pkg>/` named by `pyproject.toml` `[project].name` (flat). Src and
  flat sources belong to distribution `root`, whose tests root is `tests/`.
- The import index, impact selection, core detection and the file mirror use it. A flat or src change selects its
  mirrored `tests/…/test_<name>.py` and the root tests that import it.
- The baseline PYTHONPATH and `select_tests`' worktree PYTHONPATH put the checkout's detected import roots first, so
  the repository's existing shared venv imports the right tree. This is ai-parrot's own model.
- ai-parrot's behaviour is unchanged. Its workspace root detects no src or flat package, so every list, index and
  PYTHONPATH it produces is identical. `impact.module_name_for(path)` without a layout keeps today's result
  (`scripts/sdd/regen_core_paths.py` relies on it).

### Non-Goals (explicitly out of scope)
- A per-worktree venv, or provisioning dependencies in a worktree. FEAT-805 Module 4 (declared worktree setup command)
  owns that. This feature reuses the repository's shared venv, as ai-parrot does.
- C7 option A (a repo-supplied selection / `CORE_PATHS` policy) and core escalation in foreign repositories. Core
  hits keep emitting the existing note.
- Layout configuration in `sdd/config.json`: detection is automatic (owner decision, 2026-12-01).
- Namespace-package layouts (a flat or src top-level directory without `__init__.py`), several flat packages, and a
  flat package whose directory name differs from the normalized `[project].name`. Such repos keep today's behaviour.
- `mirror.pytest_target_for` / `pytest_targets` (the directory-mirror variant), which no planner path uses, and
  `mirror.distribution_of`, which only receives test paths.
- Non-pytest runners, FEAT-805's repository-agnostic guard and runner work, `test_command` handling.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:b4f31c4ad7394944c606d4e4c26424c3176c799013bc3107f66289d8ad526f90 evaluation_digest=sha256:2a9cdd84e206bd60254a42914cd6b249723a43f8e12b41c5aa143b1a4da27562 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`PythonLayout` is a frozen dataclass built once per tree by `PythonLayout.detect(worktree)`:

- `src_packages`: every directory `<worktree>/src/<name>` holding `__init__.py`, sorted.
- `flat_packages`: `(<normalized [project].name>,)` when `<worktree>/pyproject.toml` parses with `tomllib`, has a
  string `[project].name`, and `<worktree>/<normalized>/__init__.py` exists; otherwise `()`. Normalization is
  `re.sub(r"[-_.]+", "_", name).lower()`. An unreadable or invalid `pyproject.toml` means no flat package and never
  raises.

Path classification, `PythonLayout._split(path) -> tuple[str, tuple[str, ...]] | None` returns
`(distribution, module_parts)`, `module_parts` from the top package down to the file:

| Path shape | Distribution | Module parts |
|---|---|---|
| `packages/<dist>/src/<top>/…/<file>` (≥ 5 parts) | `<dist>` | `parts[3:]` |
| `src/<pkg>/…/<file>` with `<pkg>` in `src_packages` (≥ 3 parts) | `root` | `parts[1:]` |
| `<pkg>/…/<file>` with `<pkg>` in `flat_packages` (≥ 2 parts) | `root` | `parts` |
| anything else | — | `None` |

On top of `_split`:

- `module_name(path)` gives the dotted name for a `.py` path (`__init__.py` → its package), else `None`.
- `distribution(path)` gives the owning distribution, or raises `ValueError`.
- `tests_root(distribution)` gives `tests` for `root`, else `packages/<dist>/tests`.
- `source_globs()` gives `packages/*/src/**/*.py`, plus `src/<pkg>/**/*.py` per src package and `<pkg>/**/*.py` per
  flat package.
- `pythonpath(checkout, first=None)` lists the existing directories `checkout/packages/<first>/src`, then every other
  `checkout/packages/*/src` sorted, then `checkout/src` when `src_packages`, then `checkout` when `flat_packages`.

Consumers:

1. `impact.py`:
   - `module_name_for(path, layout=None)` delegates to `(layout or PythonLayout()).module_name(path)`.
   - `ImportIndex` gains `layout: PythonLayout`. `build` detects it, globs `layout.source_globs()` and stores
     `layout.distribution(rel)`. A cache hit re-detects the layout.
   - The cache prefix becomes `parrot-test-scope-index-v2-`, so caches built before this change (no flat modules) are
     never reused.
   - `impacted_tests` and `detect_core` use `index.layout`.
2. `mirror.py`: `pytest_file_target_for(path, worktree_path, layout=None)` and `pytest_file_targets(files,
   worktree_path, layout=None)` detect the layout once when it is not given. A source path maps through `_split`:
   tests root `layout.tests_root(dist)`, subdirs `module_parts[1:-1]`, name `test_<stem>.py`, the same walk-up as
   today.
3. `select.py`: `plan_tests` detects the layout once and uses `layout.module_name` for `package_sources_changed`.
4. `baseline.py`: `_baseline_pythonpath(checkout, src_dist)` returns
   `os.pathsep.join(PythonLayout.detect(checkout).pythonpath(checkout, first=src_dist))`.
5. `select_tests._worktree_env(worktree)` prepends `PythonLayout.detect(worktree).pythonpath(worktree)`, read through
   the path-loaded kernel (`import test_scope.layout`), and leaves the environment unchanged when that list is empty.

### Component Diagram
```
pyproject.toml / src/ ──→ PythonLayout.detect ──┬─→ ImportIndex (globs, module names, dists) ─→ impacted_tests / detect_core
                                                ├─→ mirror.pytest_file_target_for (tests root + walk-up)
                                                ├─→ select.plan_tests (package_sources_changed)
                                                ├─→ baseline._baseline_pythonpath (baseline checkout)
                                                └─→ select_tests._worktree_env (worktree runs)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `impact.module_name_for`, `ImportIndex`, `impacted_tests`, `detect_core` | modifies | layout-aware (`impact.py:21-38,111-210,234-280`) |
| `mirror.pytest_file_target_for` / `pytest_file_targets` | modifies | optional `layout` (`mirror.py:89-136`) |
| `select.plan_tests` | modifies | `select.py:209` |
| `baseline._baseline_pythonpath` | modifies | `baseline.py:139-152` |
| `sdd/scripts/select_tests._worktree_env` | modifies | `select_tests.py:203-222` |
| `runners/pytest.PytestAdapter.mirror_targets`, `nodes/qa.QANode` | unchanged callers | gain the layouts through `pytest_file_targets` |
| `scripts/sdd/regen_core_paths.py` | unchanged caller | `module_name_for(rel)` without a layout is unchanged |

### Data Models
```python
@dataclass(frozen=True)
class PythonLayout:
    src_packages: tuple[str, ...] = ()
    flat_packages: tuple[str, ...] = ()
```

### New Public Interfaces
`parrot.flows.dev_loop.test_scope.layout.PythonLayout` and `ROOT_DISTRIBUTION` (kernel-internal; not re-exported
from `test_scope/__init__.py`).

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: layout detector + selection | yes | detection rules, `_split` table, method contracts and consumer edits fixed in §2 | — |
| M2: PYTHONPATH from the layout | yes | `pythonpath` order and the two call sites fixed in §2 | — |

### Module 1: layout detector + layout-aware selection
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/layout.py` (new), `impact.py`, `mirror.py`,
  `select.py`
- **Responsibility**: classify Python source paths per layout; select mirrored and impacted tests for flat and src
  sources.
- **Depends on**: stdlib only (`re`, `tomllib`, `dataclasses`, `pathlib`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/layout.py  (new)
  ROOT_DISTRIBUTION: str = "root"

  @dataclass(frozen=True)
  class PythonLayout:
      """Where a tree's importable Python sources live (FEAT-916)."""
      src_packages: tuple[str, ...] = ()
      flat_packages: tuple[str, ...] = ()

      @classmethod
      def detect(cls, worktree: Path) -> "PythonLayout":
          """Detect src and flat packages of ``worktree``; never raises for missing or invalid files."""
      def module_name(self, path: str) -> str | None:
          """Dotted module of a source ``.py`` path (``__init__.py`` → package), else None."""
      def distribution(self, path: str) -> str:
          """Distribution owning a source path. Raises ValueError for a non-source path."""
      def tests_root(self, distribution: str) -> str:
          """``tests`` for the root distribution, else ``packages/<dist>/tests``."""
      def source_globs(self) -> tuple[str, ...]:
          """Glob patterns covering every source file of this layout."""
      def pythonpath(self, checkout: Path, *, first: str | None = None) -> list[str]:
          """Existing import roots of ``checkout``, in import-precedence order."""
      def _split(self, path: str) -> tuple[str, tuple[str, ...]] | None:
          """``(distribution, module parts from the top package to the file)``, or None."""
  ```

### Module 2: PYTHONPATH from the layout
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py`
- **Responsibility**: baseline and worktree runs import the checkout's own flat / src package.
- **Depends on**: Module 1.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_layout.py::test_detect_flat_from_project_name` | M1 | `[project].name = "navigator-auth"` + `navigator_auth/__init__.py` → `flat_packages == ("navigator_auth",)` |
| `test_layout.py::test_detect_ignores_workspace_root` | M1 | `[project].name = "ai-parrot-workspace"` with no such dir, plus `packages/a/src` → no src, no flat |
| `test_layout.py::test_detect_tolerates_missing_or_invalid_pyproject` | M1 | no file / invalid TOML / no `[project].name` → no flat package, no exception |
| `test_layout.py::test_detect_src_layout` | M1 | `src/pkg/__init__.py` → `src_packages == ("pkg",)`; `src/notpkg/` without `__init__` ignored |
| `test_layout.py::test_module_name_and_distribution_per_layout` | M1 | the `_split` table, `__init__.py` → package, `ValueError` for `tests/…`, `docs/…` |
| `test_layout.py::test_pythonpath_order_and_existing_only` | M1 | `packages/<first>/src` first, others sorted, then `src`, then the checkout; missing dirs dropped |
| `test_mirror.py::test_file_mirror_flat_and_src_layouts` | M1 | `pkg/a/b.py` → `tests/a/test_b.py`, walks up to `tests/test_b.py`; src layout the same; no tests → None |
| `test_impact.py::test_flat_layout_index_and_impacted_tests` | M1 | flat repo: module `pkg.mod` with dist `root`; a root test importing it is impacted |
| `test_impact.py::test_module_name_for_default_is_packages_only` | M1 | `module_name_for("pkg/mod.py")` is None without a layout, `pkg.mod` with one |
| `test_select.py::test_fallback_selects_flat_layout_mirror` | M1 | `plan_tests` on a flat tree selects `tests/test_mod.py` for a change to `pkg/mod.py` |
| `test_baseline.py::test_baseline_pythonpath_flat_and_src_layouts` | M2 | flat checkout → `[checkout]`; src checkout → `[checkout/src]` |
| `test_select_tests_base_ref.py::test_worktree_env_prepends_flat_and_src_roots` | M2 | flat worktree → root first; src worktree → `src` first; inherited value kept last |
| existing tests in the files below | M1, M2 | unchanged, still pass (ai-parrot layout behaviour identical) |

### Integration Tests
| Test | Description |
|---|---|
| `test_select_tests_base_ref.py::test_child_resolves_symbol_from_worktree_not_main_checkout` | existing child-process check; still passes |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_layout.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_mirror.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_impact.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_select.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_core_paths.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_stdlib_only.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_baseline.py
- packages/ai-parrot/tests/sdd/test_select_tests_base_ref.py
markers: none

### Test Data / Fixtures

Synthetic trees under `tmp_path`, written with each test file's existing `_write` style helper:

```text
flat/                         src/                          workspace/
  pyproject.toml                pyproject.toml                pyproject.toml   [project] name = "ai-parrot-workspace"
    [project] name = "pkg"      src/pkg/__init__.py           packages/a/src/a/__init__.py
  pkg/__init__.py               src/pkg/mod.py                tests/test_x.py
  pkg/mod.py                    tests/test_mod.py
  tests/test_mod.py  (import pkg.mod)
```

---

## 5. Acceptance Criteria

- [ ] All Validation Contract files pass from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] A flat or src repository's fallback plan selects the mirrored test file and the root tests that import the
      changed module.
- [ ] Baseline and worktree runs of a flat repository put the checkout root on `PYTHONPATH`, and of a src repository
      `checkout/src`.
- [ ] ai-parrot: index, mirror, baseline PYTHONPATH and worktree PYTHONPATH outputs are unchanged. Existing tests
      pass unmodified. `module_name_for(path)` without a layout is unchanged.
- [ ] `layout.py` is stdlib-only (`test_stdlib_only.py`).
- [ ] `ruff check` and `black --check` (line length 120) pass on every changed file.

---

## 6. Codebase Contract

### Verified Imports
```python
from .mirror import distribution_of  # verified: impact.py:18, select.py:11, baseline.py:22
from .impact import ImportIndex, detect_core, impacted_tests, module_name_for  # verified: select.py:10
from .datatypes import BaselineVerdict  # verified: baseline.py:21
import test_scope.green_cache as green_cache  # noqa: PLC0415 — path-dependent import; verified pattern: select_tests.py:468
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py
INDEX_CACHE_PREFIX: str = "parrot-test-scope-index-"  # line 21
def module_name_for(path: str) -> str | None:  # line 25 — packages/<dist>/src only
@dataclass
class ImportIndex:  # line 111 — by_module, src_importers, module_dist, skipped
    @classmethod
    def build(cls, worktree: Path) -> "ImportIndex":  # line 121; glob at :126, distribution_of(rel) at :131
    @classmethod
    def load_or_build(cls, worktree: Path) -> "ImportIndex":  # line 172; cache constructor at :191-196
def impacted_tests(index: ImportIndex, changed: Sequence[str], *, worktree: Path, depth: int) -> list[str]:  # line 234
def detect_core(index: ImportIndex, changed: Sequence[str], *, policy: ScopePolicy) -> list[CoreHit]:  # line 264

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/mirror.py
def pytest_file_targets(files: Sequence[str], worktree_path: str) -> list[str]:  # line 89
def pytest_file_target_for(path: str, worktree_path: str) -> str | None:  # line 94; packages-only guard at :118
def distribution_of(path: str) -> str:  # line 171 — unchanged

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/select.py
def plan_tests(*, worktree, changed_files, tier, declared=(), contract=None, policy=None, registry=None) -> ScopePlan:  # line 149
    # :209 package_sources_changed = any(module_name_for(path) is not None for path in changed_files)

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py
def _baseline_pythonpath(checkout: Path, src_dist: str) -> str:  # line 139
def _classify_group(checkout, dist, nodeids, timeout_s, tmp_dir) -> dict[str, BaselineVerdict]:  # line 155
    # :159 src_dist = "ai-parrot" if dist == "root" else dist ; :180 env["PYTHONPATH"] = _baseline_pythonpath(...)

# packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py
_KERNEL_PARENT = Path(__file__).resolve().parents[2] / "flows" / "dev_loop"  # line 22
def _load_kernel() -> ModuleType:  # line 25 — imports the kernel by path as top-level `test_scope`
def _worktree_env(worktree: Path) -> dict[str, str]:  # line 203; sources glob at :218
def _run_in_worktree(argv, worktree, *, cwd=None, **kwargs) -> subprocess.CompletedProcess:  # line 225
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `PythonLayout` | `ImportIndex.build` | `layout.source_globs()` / `module_name` / `distribution` | `impact.py:126-132` |
| `PythonLayout` | pytest adapter mirror | `pytest_file_targets(list(changed), str(worktree))` | `runners/pytest.py:41` |
| `PythonLayout.pythonpath` | baseline run env | `_baseline_pythonpath` | `baseline.py:180` |
| `PythonLayout.pythonpath` | worktree run env | `_worktree_env` | `select_tests.py:239` |

### Does NOT Exist (Anti-Hallucination)
- ~~`test_scope/layout.py`~~, ~~`PythonLayout`~~ — created by this feature.
- ~~a layout setting in `sdd/config.json` / `SddConfig`~~ — none, and none is added.
- ~~a `src/` directory or a flat package at ai-parrot's repository root~~ — none.
- ~~`ImportIndex.layout`~~ — added by this feature.

### Edit Sites (Blueprint Anchors)
Verified against: `f31122019b`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py` | MODIFY | `INDEX_CACHE_PREFIX: str = "parrot-test-scope-index-"` | `impact.py:21` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py` | MODIFY | `def module_name_for(path: str) -> str \| None:` | `impact.py:25` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py` | MODIFY | `        for src_file in sorted(worktree.glob("packages/*/src/**/*.py")):` | `impact.py:126` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/impact.py` | MODIFY | `    start = {module for path in changed if (module := module_name_for(path)) is not None}` | `impact.py:236` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/mirror.py` | MODIFY | `    if len(parts) < 4 or parts[0] != "packages":` | `mirror.py:118` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/select.py` | MODIFY | `        package_sources_changed = any(module_name_for(path) is not None for path in changed_files)` | `select.py:209` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py` | MODIFY | `    first = checkout / "packages" / src_dist / "src"` | `baseline.py:150` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py` | MODIFY | `    sources = sorted(str(src) for src in (worktree / "packages").glob("*/src") if src.is_dir())` | `select_tests.py:218` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The `test_scope` kernel is stdlib-only and is also imported by path as top-level `test_scope`: use relative imports
  inside it, and `import test_scope.layout` from `select_tests.py`.
- `black` line length 120; Google-style docstrings; strict type hints.

### Known Risks / Gotchas
- Flat layout puts the checkout root on `PYTHONPATH`. A root-level directory with `__init__.py` named like an installed
  package would shadow it. pytest's rootdir insertion already does the same in repos with a root `conftest.py`
  (`querysource`, `flowtask`). Root directories without `__init__.py` (`querysource/google/`) are namespace portions
  and never shadow a regular package.
- In a worktree the shared venv imports the main checkout: run pytest with `PYTHONPATH=packages/ai-parrot/src`.
- The index cache is keyed by tree id. The prefix bump to `-v2-` keeps a pre-change cache from hiding flat modules.

### External Dependencies
None (`tomllib` is stdlib; `requires-python >= 3.11.4`).

---

## Consequences

<!-- decision-audit: input_digest=sha256:b4f31c4ad7394944c606d4e4c26424c3176c799013bc3107f66289d8ad526f90 evaluation_digest=sha256:2a9cdd84e206bd60254a42914cd6b249723a43f8e12b41c5aa143b1a4da27562 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/15285859-cbaf-4167-9316-ae609ba06883/scratchpad/dev-clone/sdd/specs/test-scope-baseline-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: foreign-repo, ledger-fix, test-scope
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "foreign-repo",
      "ledger-fix",
      "test-scope"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/15285859-cbaf-4167-9316-ae609ba06883/scratchpad/dev-clone/sdd/specs/test-scope-baseline-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:2a9cdd84e206bd60254a42914cd6b249723a43f8e12b41c5aa143b1a4da27562",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:b4f31c4ad7394944c606d4e4c26424c3176c799013bc3107f66289d8ad526f90",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Scope: Python layouts now, or fold into FEAT-805 / brainstorm first? — *Resolved (Jesus Lara, 2026-12-01,
  /sdd-fix)*: Python layouts now; the per-worktree venv stays with FEAT-805 Module 4.
- [x] Q2. Layout source: auto-detect or `sdd/config.json`? — *Resolved (Jesus Lara, 2026-12-01)*: auto-detect.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` — kernel-internal selection change; no wiki page documents the selector's layouts.
- **Pages**: none.
- **API modules**: none.

---

## Worktree Strategy

One feature worktree `feat-FEAT-916-test-scope-baseline-fixes` off `origin/dev`; two sequential tasks (M2 depends on
M1).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara | Created by /sdd-fix from `issue:22669b4a0eaf` (fixgroup:2ce6a7ad98fa) |
