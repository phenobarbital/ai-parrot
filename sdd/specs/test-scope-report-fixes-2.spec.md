---
type: feature
base_branch: dev
feature_id: FEAT-912
projects: [ai-parrot]
tags: [dev-loop, test-scope, pytest, xdist, ledger-fix]
discovered_from: issue:14262fe241fd
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: xdist workers collect the main checkout's tests in a worktree

**Feature ID**: FEAT-912
**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger `issue:14262fe241fd` (major bug, discovered from `review:TASK-5751`, FEAT-911): `coder_run_validation`
reported `outcome=failed` with `exit_code=0` and no failing test. Every junit testcase of the
`ai-parrot-client-anthropic[contract]` suite was unmapped (`tests=12`, `unmapped=12`, `nodes=[]`). The junit
`file` attribute was `../../../packages/ai-parrot-client-anthropic/tests/unit/...` and `classname` was
`.TestClaudeMultiroundUsage` or `""`. `nodeid_from_testcase` (`test_scope/report.py:122`) returns `None` for
those, and `build_verdict` (`test_scope/verdict.py:94`) sets `has_unclassified_failure` for any unmapped
testcase. The issue suggested normalising the path against the rootdir.

Root cause, re-verified for this spec on 2026-11-30 in the FEAT-911 worktree
(`.parrot/worktrees/feat-FEAT-911-anthropic-upgrade`, three levels below the main checkout):

- It is not specific to `ai-parrot-client-anthropic`. That distribution is in `XDIST_SAFE_DISTRIBUTIONS`
  (`test_scope/policy.py:51`), so its invocation carries `-n auto`. The `ai-parrot` invocation in the same run
  has no `-n` and mapped normally. Running `test_context_budget.py` (an `ai-parrot` test) with `-n 2` gives the
  same `../../../packages/ai-parrot/...` paths.
- Loading the conftests imports `navconfig.conf`, which runs `os.chdir(str(BASE_DIR))` (navconfig `conf.py:7`).
  `BASE_DIR` is the main checkout that owns the shared venv. A probe plugin recorded the controller's
  `os.getcwd()` as the main checkout already at `pytest_configure`, while `config.invocation_params.dir` was the
  worktree.
- pytest-xdist starts its workers from the controller's *current* directory, in its `trylast`
  `pytest_sessionstart`. Each worker's `invocation_params.dir` was the main checkout, so the relative test
  operands resolved to the **main checkout's test files**. Those lie outside `--rootdir <worktree>`, so pytest
  gives the module node id `""` (classname `.TestX`) and the junit `file` becomes the
  `bestrelpath` from the worktree: `../../../packages/...`.

So since xdist entered the scoped runs, every `-n` validation run in a worktree has executed the main
checkout's copy of the selected test files, not the worktree's. A test changed only on the feature branch was
never run, or collected 0 items (the FEAT-781 note in project memory). The fail-closed verdict was the only
signal. Normalising the paths, as the issue suggested, would record the main checkout's results as green
evidence for the worktree and hide the bug. This spec rejects that.

### Goals
- In an xdist controller, the working directory is back at `config.invocation_params.dir` before
  pytest-xdist starts its workers. A worker in a worktree then collects the worktree's test files, and junit
  `file` attributes are rootdir-relative (`packages/...`) again.
- Non-xdist runs and xdist workers are untouched: the hook acts only when the `dsession` plugin is registered.
- `nodeid_from_testcase` explicitly never maps a testcase whose `file` points above the rootdir (`../...`).
- `parse_junit_report` counts those testcases separately (`RunReport.unmapped_outside_rootdir`) and logs a
  warning naming the suite.
- `build_verdict` explains every unmapped testcase in a verdict note, and says when they were collected
  outside the rootdir. The verdict stays fail-closed.

### Non-Goals (explicitly out of scope)
- Normalising `../` junit paths into worktree node ids (rejected, see Problem Statement and §Decisions).
- Changing navconfig's import-time `os.chdir` (a third-party package).
- Turning xdist off for `XDIST_SAFE_DISTRIBUTIONS`, or making the planner's pytest operands absolute (the argv
  is recorded and compared byte-for-byte across the test_scope kernel).
- `issue:dee91130fa06` (the FEAT-633 v1.1 foreign-repository validation phase). It shared the `/sdd-fix` group
  and was released.
- `SuiteResult` / `parse_junit` record keys and `RunnerSummary` fields.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ae675773dc339a51c2dd33eb991be83096b6e8a77a8690740a533d7ead43fbc8 evaluation_digest=sha256:3afb843679cf69fc67995d8ff0f6d42b579533d9f60d14b5eeb035e8c630b5fc rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — invocation directory for xdist workers (root of the bug).**
A new helper module `tests/xdist_invocation_dir.py` sits next to `tests/mock_fspath_guard.py`, and the root
`conftest.py` loads it the same way: by absolute path, under a fixed `sys.modules` key. It exposes:

- `XDIST_CONTROLLER_PLUGIN = "dsession"`: the name pytest-xdist registers its controller session under
  (`xdist.plugin.pytest_configure`, only when `--dist != no`).
- `restore_invocation_dir(config) -> bool`. It returns `False` and does nothing when
  `config.pluginmanager.has_plugin("dsession")` is false (plain run, xdist worker, `-n 0`, no xdist
  installed) or when the cwd already equals `config.invocation_params.dir`. Otherwise it runs
  `os.chdir(config.invocation_params.dir)` and returns `True`.
- `pytest_sessionstart(session)`, marked `@pytest.hookimpl(tryfirst=True)`, which calls
  `restore_invocation_dir(session.config)`. It runs before xdist's `trylast` `pytest_sessionstart`, which
  spawns the workers.

The root `conftest.py` gets a generic `_load_tests_helper(repo_root, filename, module_name)`, and
`_load_fspath_guard` delegates to it (its behaviour and `sys.modules` key are unchanged). Then:
`pytest_sessionstart = _load_tests_helper(_WORKTREE_ROOT, "xdist_invocation_dir.py", "parrot_xdist_invocation_dir").pytest_sessionstart`.

Workers still import parrot and chdir to the main checkout while they load conftests. That does not matter:
a worker's `invocation_params.dir` is fixed before its conftests load, and collection resolves operands
against it. Tests themselves keep running with navconfig's cwd, exactly as in a non-xdist run.

**M2 — say why the gate failed (`report.py`, `datatypes.py`, `verdict.py`).**
- `report._outside_rootdir(file_attr) -> bool`: `True` for `".."` or a value that starts with `"../"`.
- `nodeid_from_testcase`: for `runner == "pytest"`, returns `None` early when `_outside_rootdir(file_attr)`.
  Its docstring records why the path is never normalised.
- `parse_junit_report` counts unmapped pytest testcases that are outside the rootdir into
  `RunReport.unmapped_outside_rootdir`. When the count is non-zero it logs one `logger.warning` per report.
- `RunReport` gains `unmapped_outside_rootdir: int = 0` (trailing, defaulted, so every existing positional or
  keyword construction is unchanged).
- `build_verdict`: for each report with `unmapped > 0` it appends one note from `_unmapped_note(report)`:
  `"<suite>: <n> junit testcase(s) could not be mapped to a pytest node id; their outcome cannot be attributed, so the gate fails closed"`.
  When `unmapped_outside_rootdir > 0` the note adds
  `"; <k> of them were collected outside the pytest rootdir (another checkout's test files, e.g. xdist workers started from a different directory)"`.
  The status rules are unchanged.

### Component Diagram
```
pytest -n auto --rootdir <wt> packages/<dist>/tests/... (cwd=<wt>)
  ├─ load initial conftests ── import parrot → navconfig.conf → os.chdir(<main>)
  ├─ pytest_sessionstart (tryfirst, root conftest)  ── NEW: os.chdir(invocation_params.dir = <wt>)
  └─ xdist DSession.pytest_sessionstart (trylast) ── spawns workers from cwd (now <wt>)
        └─ worker: invocation_params.dir=<wt> → collects <wt>/packages/... → junit file="packages/..."
report.parse_junit_report ── file="../…" → never mapped, counted in unmapped_outside_rootdir
verdict.build_verdict ── unmapped → status failed (unchanged) + explanatory note (NEW)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| root `conftest.py` | modifies | loads the new helper and re-exports its `pytest_sessionstart` (`conftest.py:76-78`) |
| `tests/mock_fspath_guard.py` loader | refactors | `_load_fspath_guard` delegates to `_load_tests_helper` (`conftest.py:34`) |
| pytest-xdist `DSession` | consumer, unchanged | spawns workers in its `trylast` `pytest_sessionstart` |
| `report.nodeid_from_testcase` | modifies | early `None` for outside-rootdir files (`report.py:122`) |
| `report.parse_junit_report` | modifies | counts `unmapped_outside_rootdir`, warns (`report.py:185-229`) |
| `datatypes.RunReport` | extends | new trailing field (`datatypes.py:167`) |
| `verdict.build_verdict` | modifies | explanatory note beside `verdict.py:94` |

### Data Models
```python
@dataclass(frozen=True)
class RunReport:
    ...
    unmapped: int = 0
    unmapped_outside_rootdir: int = 0  # NEW — unmapped pytest testcases whose junit file is "../…"
```

### New Public Interfaces
```python
# tests/xdist_invocation_dir.py (loaded by path as module "parrot_xdist_invocation_dir")
XDIST_CONTROLLER_PLUGIN: str = "dsession"
def restore_invocation_dir(config: pytest.Config) -> bool: ...
@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: xdist invocation-dir hook | yes | helper API, hook order and loader fixed in §2 | — |
| M2: unmapped-testcase diagnostics | yes | field name, predicate and note text fixed in §2 | — |

### Module 1: invocation directory for xdist workers
- **Path**: `tests/xdist_invocation_dir.py` (new), `conftest.py`, `tests/test_xdist_invocation_dir.py` (new)
- **Responsibility**: start xdist workers from the directory pytest was invoked from.
- **Depends on**: nothing new (pytest-xdist is already a dev dependency; the tests skip without it).

### Module 2: unmapped-testcase diagnostics
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/{datatypes,report,verdict}.py`,
  `packages/ai-parrot/tests/flows/dev_loop/test_scope/{test_report,test_verdict}.py`
- **Responsibility**: never credit another checkout's tests; tell the coder why the gate failed.
- **Depends on**: nothing (stdlib only, like the rest of the kernel — `test_stdlib_only.py`).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_controller_returns_to_invocation_dir` | M1 | fake config with `dsession`, cwd elsewhere → returns `True`, cwd == invocation dir |
| `test_plain_run_is_left_alone` | M1 | no `dsession` → returns `False`, cwd unchanged |
| `test_already_in_invocation_dir_is_noop` | M1 | cwd == invocation dir → returns `False` |
| `test_hook_runs_before_xdist_spawns_workers` | M1 | `pytest_sessionstart` carries `tryfirst=True` |
| `test_root_conftest_registers_the_hook` | M1 | the loaded root conftest exports the helper's `pytest_sessionstart` |
| `test_xdist_workers_collect_the_invocation_dirs_tests` | M1 | subprocess `pytest -n 2` on a synthetic main/worktree pair whose conftest chdirs to "main" at import: with the hook, exit 0 and junit `file == "tests/test_probe.py"` |
| `test_without_the_hook_workers_collect_the_other_checkout` | M1 | same tree without the hook: junit `file` starts with `../` and the failing "main" probe ran (control — proves the simulation reproduces the bug) |
| `test_nodeid_outside_rootdir_is_never_mapped` | M2 | `../../../packages/x/tests/test_a.py` with `""` / `.TestA` classnames → `None`; a rootdir-relative file still maps |
| `test_parse_junit_report_counts_outside_rootdir` | M2 | xunit1 junit with two `../` testcases → `unmapped == 2`, `unmapped_outside_rootdir == 2`, `nodes == ()`, one warning logged |
| `test_unmapped_passing_report_fails_with_note` | M2 | `status="ok"`, `unmapped=12`, `unmapped_outside_rootdir=12` → verdict `failed`, no failures, note names both counts |
| `test_unmapped_note_without_rootdir_clause` | M2 | `unmapped=1`, outside 0 → note without the rootdir clause |

### Integration Tests
| Test | Description |
|---|---|
| — | the subprocess xdist run in M1 is the end-to-end check |

### Validation Contract

tests:
- tests/test_xdist_invocation_dir.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py
markers: none

### Test Data / Fixtures

The M1 end-to-end tests build their tree under `tmp_path`: `main/` and `wt/`, each with `pytest.ini` and
`tests/test_probe.py` (`assert False` in `main`, `assert True` in `wt`). `wt/conftest.py` calls
`os.chdir(<main>)` at import, the way `import navconfig.conf` does. When the hook is under test, it also loads
`tests/xdist_invocation_dir.py` by path and re-exports `pytest_sessionstart`. The subprocess runs
`sys.executable -m pytest -p no:cacheprovider -n 2 --rootdir wt --confcutdir wt` with a junit report and an env
without `PYTEST_ADDOPTS` / `PYTEST_XDIST_*`.

---

## 5. Acceptance Criteria

- [ ] `pytest tests/test_xdist_invocation_dir.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py`
      passes from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] In a linked worktree, `pytest -n 2 -o junit_family=xunit1 --junitxml=<x> --rootdir <wt> --confcutdir <wt> packages/ai-parrot-client-anthropic/tests/unit/test_entry_points.py`
      writes `file="packages/ai-parrot-client-anthropic/..."` (it wrote `../../../packages/...` before).
- [ ] A verdict built from a report with unmapped testcases is still `failed` and carries the explanatory note.
- [ ] `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_stdlib_only.py` still passes.
- [ ] `ruff check` and `black --check` (line length 120) pass on the changed Python files.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope import report  # verified: test_report.py:11
from parrot.flows.dev_loop.test_scope.datatypes import BaselineVerdict, RunReport  # verified: test_verdict.py:5
from parrot.flows.dev_loop.test_scope.verdict import build_verdict  # verified: test_verdict.py:6
import importlib.util  # verified: conftest.py:26 (root)
import pytest  # verified: conftest.py:28 (root)
```

### Existing Class Signatures
```python
# conftest.py (repo root)
_WORKTREE_ROOT = os.path.dirname(os.path.abspath(__file__))  # line 31
def _load_fspath_guard(repo_root: str)  # line 34; fixed sys.modules key "parrot_mock_fspath_guard"
_guard = _load_fspath_guard(_WORKTREE_ROOT)  # line 76
pytest_sessionfinish = _guard.pytest_sessionfinish  # line 78 — the re-export pattern M1 copies

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py
logger = logging.getLogger(__name__)  # line 29
def nodeid_from_testcase(file_attr: str | None, classname: str, name: str, *, runner: str = "pytest") -> str | None  # line 122
def parse_junit_report(junit_path: Path, *, runner: str, suite: str, exit_code: int, duration_s: float,
                       timed_out: bool = False) -> RunReport  # line 162; unmapped counter :185, :200, :229

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
@dataclass(frozen=True)
class RunReport:  # line 152; last field `unmapped: int = 0` at :167

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py
def build_verdict(*, tier, reports, baseline=(), cached=(), notes=(), evidence=()) -> ValidationVerdict  # line 30
    # :94 `if report.unmapped or reported_failures > len(failed_nodes): has_unclassified_failure = True`
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `tests/xdist_invocation_dir.py` | root `conftest.py` | `_load_tests_helper` + `pytest_sessionstart` re-export | `conftest.py:76-78` |
| `RunReport.unmapped_outside_rootdir` | `parse_junit_report` | keyword argument | `report.py:229` |
| `_unmapped_note` | `build_verdict` | `verdict_notes.append(...)` | `verdict.py:94` |

### Does NOT Exist (Anti-Hallucination)
- ~~a `pytest_sessionstart` hook in the root `conftest.py`~~ — added by this feature.
- ~~`RunReport.unmapped_outside_rootdir`~~ — added by this feature.
- ~~a pytest flag that sets the xdist workers' start directory for `-n`~~ — `-n` rewrites `--tx` to plain
  `popen` specs; only `--tx popen//chdir=…` can, and the planner emits `-n auto`.
- ~~a `[tool.pytest.ini_options]` table in the root `pyproject.toml`~~ — pytest settings live in `pytest.ini`
  (FEAT-720, `--import-mode=importlib`).
- ~~`tests/xdist_invocation_dir.py`, `tests/test_xdist_invocation_dir.py`~~ — created by this feature.

### Edit Sites (Blueprint Anchors)

Verified against: `4e3e224730`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `conftest.py` | MODIFY | `def _load_fspath_guard(repo_root: str):` | `conftest.py:34` | 1 |
| `conftest.py` | MODIFY | `pytest_sessionfinish = _guard.pytest_sessionfinish  # noqa: F401 - registers the session hook` | `conftest.py:78` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `def nodeid_from_testcase(file_attr: str \| None, classname: str, name: str, *, runner: str = "pytest") -> str \| None:` | `report.py:122` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `            if nodeid is None:` | `report.py:200` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `        unmapped=unmapped,` | `report.py:229` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py` | MODIFY | `    unmapped: int = 0` | `datatypes.py:167` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | MODIFY | `        if report.unmapped or reported_failures > len(failed_nodes):` | `verdict.py:94` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Helper modules under `tests/` are loaded by absolute path with a fixed `sys.modules` key (nine `tests`
  packages exist; a name import is ambiguous). See `_load_fspath_guard`'s docstring.
- The test_scope kernel is stdlib-only and logs through the module `logger`.
- `black` line length 120; Google-style docstrings; strict type hints.

### Known Risks / Gotchas
- In a worktree the shared venv imports the main checkout: run pytest with `PYTHONPATH=packages/ai-parrot/src`.
- The hook moves only the xdist *controller*. It never runs tests, so nothing observable changes for test code.
- The M1 subprocess tests start real xdist workers. Keep the synthetic tree free of `parrot` imports so they
  stay fast. Strip `PYTEST_ADDOPTS` and `PYTEST_XDIST_*` from the child env so an outer xdist run cannot leak in.
- Baseline trees (`test_scope/baseline.py`) use the base ref's root conftest, so they pick up the fix only
  after it reaches `dev`.

### External Dependencies
None new (`pytest-xdist` is already installed in the dev environment; the M1 tests `importorskip("xdist")`).

---

## Decisions

```yaml
schema_version: 1
document_id: test-scope-report-fixes-2
entries:
  - id: junit-outside-rootdir-never-mapped
    statement: A junit testcase whose file lies outside the pytest rootdir is never normalised into a node id and keeps the validation verdict failed.
    relation: forbids
    about: [dev-loop]
    targets: [sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#nodeid_from_testcase]
    contradicts: []
    supersedes: []
    rationale: Such a testcase was collected from another checkout; mapping it would record that checkout's results as this worktree's green evidence.
    rejected_alternatives:
      - Normalise ../ paths against the rootdir (the ledger issue's suggestion) — hides the xdist cwd drift.
```

## Consequences

<!-- decision-audit: input_digest=sha256:ae675773dc339a51c2dd33eb991be83096b6e8a77a8690740a533d7ead43fbc8 evaluation_digest=sha256:3afb843679cf69fc67995d8ff0f6d42b579533d9f60d14b5eeb035e8c630b5fc rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:test-scope-report-fixes-2#junit-outside-rootdir-never-mapped@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#nodeid_from_testcase; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#nodeid_from_testcase impacts 3 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#parse_junit, sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#parse_junit_report, sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py#PytestAdapter.parse_report; inferred: sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py#VitestAdapter.parse_report, sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py#test_parse_junit_nested_and_missing_file_stays_red, sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py#test_parse_junit_retains_long_pytest_failure_text, sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py#test_parse_junit_vitest_fixture

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: ledger-fix, pytest, test-scope, xdist
- Targets resolved: 1/1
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
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "ledger-fix",
      "pytest",
      "test-scope",
      "xdist"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:3afb843679cf69fc67995d8ff0f6d42b579533d9f60d14b5eeb035e8c630b5fc",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:eadb81dd21b71c66ae127c3c474aa643900cb3228fe8b09783118db42ce70b8e",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#nodeid_from_testcase impacts 3 dependent(s): sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#parse_junit, sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#parse_junit_report, sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py#PytestAdapter.parse_report; inferred: sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/vitest.py#VitestAdapter.parse_report, sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py#test_parse_junit_nested_and_missing_file_stays_red, sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py#test_parse_junit_retains_long_pytest_failure_text, sym:packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py#test_parse_junit_vitest_fixture",
      "participants": [
        {
          "decision_id": "adr:spec:test-scope-report-fixes-2#junit-outside-rootdir-never-mapped",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#nodeid_from_testcase"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:ae675773dc339a51c2dd33eb991be83096b6e8a77a8690740a533d7ead43fbc8",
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
    "structural_revision": "sha256:9cc0978268f95de2b06d4881f0ddcc3158b48681e726f6172c9df1fdf34f8c95",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Normalise the `../` junit paths as the issue suggests? — *Resolved (/sdd-fix research)*: no. They name
  the main checkout's test files; mapping them would credit the wrong code. The root cause is fixed in M1.
- [x] Q2. Reuse the FEAT-633 spec? — *Resolved (/sdd-fix plan)*: new feature. FEAT-633 is complete
  (`open: false`).

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` — a test-infrastructure fix and a verdict note; both are documented by docstrings.
- **Pages**: none.
- **API modules**: none.

---

## Worktree Strategy

One feature worktree `feat-FEAT-912-test-scope-report-fixes-2` off `origin/dev`, one task.

- Module graph: M1 and M2 are independent; one task keeps one commit.
- Shared files: none with open features (FEAT-911 touches client code, not `test_scope/` or the root conftest).
- Exclusive resources: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-11-30 | Jesus Lara | Created by /sdd-fix from `issue:14262fe241fd` (fixgroup:db7648a44734) |
