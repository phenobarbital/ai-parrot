# TASK-5770: Start xdist workers from the invocation dir; explain unmapped junit testcases

**Feature**: FEAT-912 — xdist workers collect the main checkout's tests in a worktree
**Spec**: `sdd/specs/test-scope-report-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:14262fe241fd`

---

## Context

Importing `navconfig.conf` while pytest loads conftests runs `os.chdir(BASE_DIR)`, and `BASE_DIR` is the main
checkout. pytest-xdist starts its workers from the controller's current directory. So in a worktree, every
`-n` run collects the main checkout's test files. junit then reports `file="../../../packages/..."`, every
testcase is unmapped, and the validation verdict is `failed` with no failing test (spec §1). This task puts
the controller back in its invocation directory before xdist spawns workers (M1). It also makes the verdict
say why unmapped testcases fail the gate, without ever mapping another checkout's results (M2).

---

## Scope

- M1: new `tests/xdist_invocation_dir.py` (`XDIST_CONTROLLER_PLUGIN`, `restore_invocation_dir`,
  `pytest_sessionstart` with `tryfirst=True`).
- M1: root `conftest.py` gets a generic `_load_tests_helper(repo_root, filename, module_name)`.
  `_load_fspath_guard` delegates to it (same key `parrot_mock_fspath_guard`). The root conftest also
  re-exports the helper's `pytest_sessionstart`.
- M1: new `tests/test_xdist_invocation_dir.py` with the unit and subprocess tests from spec §4.
- M2: `RunReport.unmapped_outside_rootdir: int = 0` in `datatypes.py`.
- M2: `report.py` gets `_outside_rootdir()` and an early `None` in `nodeid_from_testcase` for pytest. It also
  counts outside-rootdir testcases in `parse_junit_report` and logs one warning per report.
- M2: `verdict.py` gets `_unmapped_note()`, appended by `build_verdict` for each report with `unmapped > 0`.
- M2: tests in `test_report.py` and `test_verdict.py`.

**NOT in scope**: normalising `../` junit paths (rejected, spec §Decisions); navconfig; the planner's argv /
`XDIST_SAFE_DISTRIBUTIONS`; `SuiteResult` / `parse_junit` / `RunnerSummary`; verdict status rules;
`packages/ai-parrot/conftest.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `tests/xdist_invocation_dir.py` | CREATE | the cwd-restoring hook and its helper |
| `tests/test_xdist_invocation_dir.py` | CREATE | unit + subprocess xdist tests |
| `conftest.py` | MODIFY | generic by-path loader; re-export `pytest_sessionstart` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py` | MODIFY | `RunReport.unmapped_outside_rootdir` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `_outside_rootdir`, early `None`, counter + warning |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | MODIFY | `_unmapped_note` + append |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py` | MODIFY | outside-rootdir mapping/counting tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py` | MODIFY | unmapped-note tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope import report  # verified: test_report.py:11
from parrot.flows.dev_loop.test_scope.datatypes import BaselineVerdict, RunReport  # verified: test_verdict.py:5
from parrot.flows.dev_loop.test_scope.verdict import build_verdict  # verified: test_verdict.py:6
import importlib.util  # verified: conftest.py:26 (root)
import pytest  # verified: conftest.py:28 (root)
```

### Existing Signatures to Use
```python
# conftest.py (repo root)
_WORKTREE_ROOT = os.path.dirname(os.path.abspath(__file__))  # line 31
def _load_fspath_guard(repo_root: str):  # line 34 — sys.modules key "parrot_mock_fspath_guard",
    # path os.path.join(repo_root, "tests", "mock_fspath_guard.py"), returns the cached module when present
_guard = _load_fspath_guard(_WORKTREE_ROOT)  # line 76
pytest_sessionfinish = _guard.pytest_sessionfinish  # noqa: F401 - registers the session hook  # line 78

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py
logger = logging.getLogger(__name__)  # line 29
def nodeid_from_testcase(file_attr: str | None, classname: str, name: str, *, runner: str = "pytest") -> str | None  # line 122
def parse_junit_report(junit_path: Path, *, runner: str, suite: str, exit_code: int, duration_s: float,
                       timed_out: bool = False) -> RunReport  # line 162
    # :185 `unmapped = 0`; :200 `if nodeid is None:` / `unmapped += 1` / `continue`; :229 `unmapped=unmapped,`

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
@dataclass(frozen=True)
class RunReport:  # line 152 — last field `unmapped: int = 0` at line 167, then __post_init__

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py
def build_verdict(*, tier: str, reports: Sequence[RunReport], baseline=(), cached=(), notes=(), evidence=()) -> ValidationVerdict  # line 30
    # :94-95 `if report.unmapped or reported_failures > len(failed_nodes): has_unclassified_failure = True`
    # verdict_notes is a list built from `notes`; no_tests notes use f"{report.suite}: ..."
```

### Does NOT Exist
- ~~a `pytest_sessionstart` hook in the root `conftest.py`~~ — added by this task.
- ~~`_load_tests_helper` in the root `conftest.py`~~ — added by this task.
- ~~`RunReport.unmapped_outside_rootdir`, `report._outside_rootdir`, `verdict._unmapped_note`~~ — added by this task.
- ~~a pytest/xdist flag that sets `-n` workers' start directory~~ — only `--tx popen//chdir=…`.
- ~~a `[tool.pytest.ini_options]` table in the root `pyproject.toml`~~ — settings live in `pytest.ini`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "tests/xdist_invocation_dir.py", "action": "CREATE"},
    {"path": "tests/test_xdist_invocation_dir.py", "action": "CREATE"},
    {"path": "conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#nodeid_from_testcase",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#parse_junit_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py#build_verdict",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py#RunReport"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The hook acts only when `config.pluginmanager.has_plugin("dsession")`: plain runs and xdist workers keep
  today's behaviour exactly.
- Keep `_load_fspath_guard`'s `sys.modules` key and return value. Other conftests rely on sharing one guard
  instance.
- `RunReport.unmapped_outside_rootdir` is trailing and defaulted. Every existing construction stays valid.
- The verdict status rules are unchanged. Only a note is added.
- The test_scope kernel stays stdlib-only (`test_stdlib_only.py`).
- The subprocess tests must not import `parrot`. Strip `PYTEST_ADDOPTS` / `PYTEST_XDIST_*` from the child env and
  `pytest.importorskip("xdist")`.
- `black` line length 120; Google-style docstrings; strict type hints.

### References in Codebase
- `tests/mock_fspath_guard.py` + `conftest.py:34-78` — the by-path helper pattern.
- pytest-xdist `DSession.pytest_sessionstart` (`trylast=True`) — where workers are spawned.

---

## Implementation Blueprint

### Steps (in order)
1. `tests/xdist_invocation_dir.py` + loader/re-export in `conftest.py` — *why*: root cause; the workers must
   start where pytest was invoked.
2. `tests/test_xdist_invocation_dir.py` — *why*: the subprocess pair (with / without the hook) proves both the
   reproduction and the fix.
3. `RunReport.unmapped_outside_rootdir`, `report.py`, `verdict.py` + tests — *why*: never credit another checkout,
   and tell the coder why the gate failed.
4. `black`, `ruff check`, the Validation Commands, `test_stdlib_only.py`; then the manual xdist check from the
   Acceptance Criteria in the worktree.

### `conftest.py` (MODIFY — loader, at line 34)
```python
def _load_tests_helper(repo_root: str, filename: str, module_name: str):
    # FILL IN: the body of today's _load_fspath_guard, parameterised (sys.modules cache by module_name,
    # spec_from_file_location(module_name, os.path.join(repo_root, "tests", filename)), register, exec)


def _load_fspath_guard(repo_root: str):
    """<keep today's docstring>"""
    return _load_tests_helper(repo_root, "mock_fspath_guard.py", "parrot_mock_fspath_guard")
```

### `conftest.py` (MODIFY — after line 78)
```python
# `import parrot` (navconfig.conf) moves the cwd to the main checkout while conftests load, and pytest-xdist
# starts its workers from the cwd: restore the invocation directory first (FEAT-912, tests/xdist_invocation_dir.py).
pytest_sessionstart = _load_tests_helper(  # noqa: F401 - registers the session hook
    _WORKTREE_ROOT, "xdist_invocation_dir.py", "parrot_xdist_invocation_dir"
).pytest_sessionstart
```

### `report.py` (MODIFY)
```python
def _outside_rootdir(file_attr: str | None) -> bool:
    """Return whether a junit ``file`` attribute points above the pytest rootdir."""
    return bool(file_attr) and (file_attr == ".." or file_attr.startswith("../"))

# nodeid_from_testcase, pytest branch, before the ".py" check:
    if _outside_rootdir(file_attr):
        return None
# parse_junit_report: `outside_rootdir = 0` beside `unmapped = 0`; in `if nodeid is None:` add
#   `if runner == "pytest" and _outside_rootdir(testcase.attrib.get("file")): outside_rootdir += 1`;
#   after the loop/try: one logger.warning when outside_rootdir; pass unmapped_outside_rootdir=outside_rootdir
```

### `verdict.py` (MODIFY)
```python
def _unmapped_note(report: RunReport) -> str:
    # FILL IN: exact text from spec §2 Overview M2
# in build_verdict, after the `if report.unmapped or ...` block:
        if report.unmapped:
            verdict_notes.append(_unmapped_note(report))
```

### FILL IN checklist
- [ ] `_load_tests_helper` body — today's `_load_fspath_guard` body, parameterised.
- [ ] `tests/xdist_invocation_dir.py` — spec §2 Overview M1.
- [ ] `_unmapped_note` text — spec §2 Overview M2.
- [ ] Tests — spec §4 Unit Tests.

---

## Acceptance Criteria

- [ ] The Validation Commands pass from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] In the worktree, `pytest -n 2 -o junit_family=xunit1 --junitxml=<x> --rootdir <wt> --confcutdir <wt> packages/ai-parrot-client-anthropic/tests/unit/test_entry_points.py`
      writes `file="packages/ai-parrot-client-anthropic/..."`.
- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_stdlib_only.py` passes.
- [ ] `ruff check` and `black --check` pass on the changed Python files.

---

## Validation Commands

- `pytest tests/test_xdist_invocation_dir.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py -q`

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

Implemented by `/sdd-fix` (claude-code, 2026-11-30) in commit `3ad6944cdd`, resolving `issue:14262fe241fd`.

- **Root cause confirmed by probe**: a `-p` plugin logging `os.getcwd()` showed the xdist controller already in the main
  checkout at `pytest_configure` (navconfig `conf.py:7` `os.chdir(BASE_DIR)`), and every worker's
  `invocation_params.dir` was the main checkout. With `-n 2`, `ai-parrot` tests showed the same `../../../` shape, so
  this was never specific to `ai-parrot-client-anthropic`. That distribution was just the only xdist-safe one in TASK-5751.
- **M1**: `tests/xdist_invocation_dir.py` + root `conftest.py` (`_load_tests_helper`; `_load_fspath_guard` delegates,
  same key). After the fix, the exact FEAT-911 argv (`-m "not real_llm" -n auto --confcutdir/--rootdir <wt>`) in this
  worktree writes `file="packages/ai-parrot-client-anthropic/..."`. `parse_junit_report` maps 9/9 (0 unmapped).
- **M2**: `_outside_rootdir`, early `None` in `nodeid_from_testcase`, `RunReport.unmapped_outside_rootdir`, one
  warning per report, and the `_unmapped_note` verdict note. The status rules are unchanged (fail-closed).
- **Validation**: `pytest tests/test_xdist_invocation_dir.py packages/ai-parrot/tests/flows/dev_loop/test_scope/` →
  320 passed, 1 failed. The failure is `test_planner.py::test_nested_config_preserves_repository_relative_junit_nodes`,
  and it fails identically on unmodified dev@20b05396f0 (pytest 9.2.0: `Unknown marker(s) in '-m' expression` under
  `--strict-markers`). Filed as `issue:8ed3f0d117f7`. `ruff check` passes on all 8 files. `black --check` passes on 7. The
  root `conftest.py` was already non-conformant at base (blank lines outside this diff), so it was left for
  `/sdd-done`'s style step.
- **Rejected**: the issue's suggested path normalisation (spec §Decisions `junit-outside-rootdir-never-mapped`).
