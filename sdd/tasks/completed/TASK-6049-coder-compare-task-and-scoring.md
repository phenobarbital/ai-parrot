# TASK-6049: Comparison harness — task materialization and deterministic scoring

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4, first half. The requester's four-level evaluation compares the repository's own
known-good code with three model-written versions of it. The task (chosen 2026-12-04): fill in the
bodies of `translate()` and its three helpers in a copy of
`packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`, using the docstrings and
`test_bedrock_models.py` as the specification. This task builds the offline parts: the data models,
the workspace materializer and the scorer. TASK-6051 adds the arms, the judge, the report and the CLI.

---

## Scope

**Ladder**: R7 · reuses the `benchmarks/sdd_lsp` conventions (runner.py:350: subprocess per attempt, isolated dir) · est. 170 LOC of the module's 380

- Create `benchmarks/coder_seat_compare/__init__.py`, `models.py`, `task.py`, `score.py`.
- Create `tests/benchmarks/test_coder_seat_compare.py` with the offline tests below.

**NOT in scope**: `arms.py`, `judge.py`, `report.py`, `__main__.py` (TASK-6051); any network call;
changes to `models.py` or `test_bedrock_models.py` (read only).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `benchmarks/coder_seat_compare/__init__.py` | CREATE | package docstring |
| `benchmarks/coder_seat_compare/models.py` | CREATE | `ArmRun`, `Score`, `Verdict`, `CompareReport` |
| `benchmarks/coder_seat_compare/task.py` | CREATE | `blank_functions`, `materialize` |
| `benchmarks/coder_seat_compare/score.py` | CREATE | `score_candidate` |
| `tests/benchmarks/test_coder_seat_compare.py` | CREATE | offline tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import BaseModel, ConfigDict, Field    # pydantic v2, used across benchmarks/sdd_lsp/models.py
# tests import the package as `benchmarks.<pkg>` — verified: tests/benchmarks/test_jailbreak_bakeoff_harness.py:9
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py — the SOURCE file (read only)
#   imports only: from __future__ import annotations; import logging; from enum import Enum  (lines 40-43)
#   top-level functions to blank (all plain `def`, no decorators):
def _is_bedrock_id(model_id: str) -> bool:                              # line 156
def _public_ids_for(bedrock_id: str) -> list[str]:                      # line 179
def _repair_unprefixed_id(model_id: str, region_prefix: str | None) -> str | None:  # line 196
def translate(public_id: str, region_prefix: str | None = None) -> str: # line 249

# packages/ai-parrot/tests/models/test_bedrock_models.py — the pinned TEST file (read only)
#   imports: from parrot.clients.amazon.models import (AmazonModel, PUBLIC_TO_BEDROCK,
#            REQUIRES_REGION_PREFIX, _is_bedrock_id, translate)   (lines 17-23)
#   uses caplog with logger="parrot.clients.amazon.models" — the candidate module must be loaded
#   under exactly that name.

# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/__init__.py exists (263 B).
# ruff.toml exists at the repository root.
# tests/benchmarks/__init__.py exists; tests there import `benchmarks.*` directly.
```

### Does NOT Exist
- ~~`benchmarks/coder_seat_compare`~~ — created by this task and TASK-6051.
- ~~a reference solution inside `benchmarks/sdd_lsp`~~ — not the benchmark task.
- ~~`tests/benchmarks/` missing~~ — **correction to spec §6**: the directory exists with an `__init__.py`; only the test file is new.
- ~~a way for pytest in the workspace to test `./models.py` without a shim~~ — `test_bedrock_models.py` imports `parrot.clients.amazon.models`, which resolves to the installed module. Without the shim conftest every arm would see a false all-green.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "benchmarks/coder_seat_compare/__init__.py", "action": "CREATE"},
    {"path": "benchmarks/coder_seat_compare/models.py", "action": "CREATE"},
    {"path": "benchmarks/coder_seat_compare/task.py", "action": "CREATE"},
    {"path": "benchmarks/coder_seat_compare/score.py", "action": "CREATE"},
    {"path": "tests/benchmarks/test_coder_seat_compare.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py#translate"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- No `import parrot` anywhere in these modules — it changes the working directory (navconfig); the
  candidate runs only in a subprocess (AC9).
- Every path is resolved to absolute before use.
- **Decided at task time** (spec gap): the workspace carries a fourth file, `conftest.py`, the shim
  that loads `./models.py` as `parrot.clients.amazon.models`. `materialize` hashes all four files.
- `score_candidate(arm, candidate, pristine_tests)`: `pristine_tests` is the **pristine workspace
  directory** (materialized for scoring, never handed to an arm). It supplies the test file, the shim
  and the blanked baseline for `changed_lines`.

---

## Implementation Blueprint

### Steps (in order)
1. Create `__init__.py` and `models.py` — *why*: `score.py` returns `Score`.
2. Create `task.py` — *why*: the shim and the task text are shared by every arm and by the scorer.
3. Create `score.py` — *why*: one scoring path for every candidate (AC9).
4. Create the test file; run it.

### `benchmarks/coder_seat_compare/__init__.py` (CREATE)
```python
"""One-off 4-way coding comparison for the Amazon Ergo seat (FEAT-964).

Offline by default; ``python -m benchmarks.coder_seat_compare --live`` runs the model arms and the judge.
"""
```

### `benchmarks/coder_seat_compare/models.py` (CREATE)
```python
"""Result models of the coder-seat comparison (FEAT-964)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ArmName = Literal["reference", "ergo", "codex", "agy"]


class ArmRun(BaseModel):
    """How one arm ran. Unknown usage is ``None``, never zero (AC11)."""

    model_config = ConfigDict(extra="forbid")

    arm: ArmName
    model: Optional[str] = None
    launched: bool
    failure_reason: Optional[str] = None
    elapsed_ms: Optional[int] = None
    turns: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None


class Score(BaseModel):
    """Executed-check results for one candidate."""

    model_config = ConfigDict(extra="forbid")

    arm: str
    tests_passed: int = Field(ge=0)
    tests_total: int = Field(ge=0)
    lint_clean: bool
    changed_lines: int = Field(ge=0)
    deterministic_pass: bool


class Verdict(BaseModel):
    """The judge's blind ranking; ``label_map`` is attached only after the judge answered."""

    model_config = ConfigDict(extra="forbid")

    ranking: list[str]
    notes: dict[str, str] = Field(default_factory=dict)
    label_map: dict[str, str] = Field(default_factory=dict)


class CompareReport(BaseModel):
    """Everything written to results.json."""

    model_config = ConfigDict(extra="forbid")

    task_sha256: str
    seed: int
    runs: list[ArmRun]
    scores: list[Score]
    verdict: Optional[Verdict] = None
    limits: list[str] = Field(default_factory=list)
```
**Why**: shapes are fixed by spec §2 Data Models; `extra="forbid"` keeps results.json auditable.

### `benchmarks/coder_seat_compare/task.py` (CREATE)
```python
"""Benchmark task: re-implement translate() and its helpers against the pinned tests (FEAT-964)."""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from typing import Sequence

TARGET_FUNCTIONS: tuple[str, ...] = ("translate", "_repair_unprefixed_id", "_is_bedrock_id", "_public_ids_for")
SOURCE_FILE = "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py"
TEST_FILE = "packages/ai-parrot/tests/models/test_bedrock_models.py"

_WORKSPACE_FILES: tuple[str, ...] = ("models.py", "test_bedrock_models.py", "conftest.py", "TASK.md")

_SHIM_CONFTEST = '''"""Load ./models.py as parrot.clients.amazon.models so the pinned tests exercise it."""
import importlib.util
import pathlib
import sys

import parrot.clients.amazon as _amazon_pkg

_PATH = pathlib.Path(__file__).with_name("models.py")
_SPEC = importlib.util.spec_from_file_location("parrot.clients.amazon.models", _PATH)
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules["parrot.clients.amazon.models"] = _MODULE
_SPEC.loader.exec_module(_MODULE)
_amazon_pkg.models = _MODULE
'''

_TASK_TEXT = """# Task

`models.py` in this directory maps public Amazon Bedrock model ids to Bedrock model ids.
The bodies of four functions were removed and replaced with `raise NotImplementedError`:
`translate`, `_repair_unprefixed_id`, `_is_bedrock_id` and `_public_ids_for`.
Implement them. Their signatures and docstrings, the tables in the module and
`test_bedrock_models.py` are the specification.

Rules:
- Edit only `models.py`. Do not edit `test_bedrock_models.py` or `conftest.py`.
- Do not change any table, constant or other function in `models.py`.
- Check your work with: `python -m pytest -q test_bedrock_models.py`
- Stop when every test passes, or when you cannot make more progress.
"""


def blank_functions(source: str, names: Sequence[str]) -> str:
    """Return *source* with the body of each named top-level function replaced by
    ``raise NotImplementedError``, keeping its signature and docstring.

    Raises:
        ValueError: When a name is not a top-level function of *source*.
    """
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    found = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names}
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(f"functions not found at module level: {missing}")
    for node in sorted(found.values(), key=lambda n: n.lineno, reverse=True):
        # FILL IN: compute the slice to replace — from the first statement after the docstring
        #   (or the first body statement when there is no docstring) through node.end_lineno —
        #   and replace it with one line `<indent>raise NotImplementedError\n`, indent taken from
        #   that statement's col_offset; a function whose body is only a docstring gets the line
        #   appended after the docstring. Bounded by test_blank_functions_keeps_signature_and_docstring.
        raise NotImplementedError
    return "".join(lines)


def materialize(repo_root: Path, workdir: Path) -> str:
    """Write the workspace (blanked models.py, the pinned test file, the shim conftest.py and
    TASK.md) into *workdir* and return the sha256 of the four files.

    Raises:
        ValueError: When *workdir* is inside *repo_root* or is not empty.
    """
    repo_root, workdir = repo_root.resolve(), workdir.resolve()
    if workdir.is_relative_to(repo_root):
        raise ValueError(f"workdir {workdir} must be outside the repository {repo_root}")
    if workdir.exists() and any(workdir.iterdir()):
        raise ValueError(f"workdir {workdir} is not empty")
    workdir.mkdir(parents=True, exist_ok=True)
    source = (repo_root / SOURCE_FILE).read_text(encoding="utf-8")
    contents = {
        "models.py": blank_functions(source, TARGET_FUNCTIONS),
        "test_bedrock_models.py": (repo_root / TEST_FILE).read_text(encoding="utf-8"),
        "conftest.py": _SHIM_CONFTEST,
        "TASK.md": _TASK_TEXT,
    }
    digest = hashlib.sha256()
    for name in _WORKSPACE_FILES:
        (workdir / name).write_text(contents[name], encoding="utf-8")
        digest.update(name.encode() + b"\0" + contents[name].encode())
    return digest.hexdigest()
```
**Why**: the same four files go to every arm and to the pristine scoring workspace, so every
candidate meets identical checks. The shim gives arms truthful feedback when they run pytest.

### `benchmarks/coder_seat_compare/score.py` (CREATE)
```python
"""Deterministic scoring of one candidate models.py (FEAT-964)."""

from __future__ import annotations

import difflib
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from benchmarks.coder_seat_compare.models import Score

_PYTEST_TIMEOUT_S = 300
_RUFF_CONFIG = Path(__file__).resolve().parents[2] / "ruff.toml"


def score_candidate(arm: str, candidate: Path, pristine_tests: Path) -> Score:
    """Score *candidate* with the pinned tests of the pristine workspace *pristine_tests*.

    The candidate is copied as ``models.py`` into a fresh temporary directory next to the pristine
    ``test_bedrock_models.py`` and ``conftest.py`` and tested there in a subprocess
    (``sys.executable -m pytest``) — it is never imported into this process, and the copy the arm
    could edit is never used. Also runs ``ruff check`` on it and counts changed lines against the
    pristine (blanked) ``models.py``.
    """
    candidate, pristine_tests = candidate.resolve(), pristine_tests.resolve()
    with tempfile.TemporaryDirectory(prefix="coder-seat-score-") as tmp:
        work = Path(tmp)
        shutil.copyfile(candidate, work / "models.py")
        for name in ("test_bedrock_models.py", "conftest.py"):
            shutil.copyfile(pristine_tests / name, work / name)
        junit = work / "junit.xml"
        # FILL IN: run [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir",
        #   str(work), f"--junitxml={junit}", "test_bedrock_models.py"] with cwd=work and
        #   timeout=_PYTEST_TIMEOUT_S (a timeout or a missing junit file scores 0 passed of 0 total);
        #   read tests/failures/errors/skipped from the junit <testsuite>; tests_passed =
        #   tests - failures - errors - skipped — bounded by AC9.
        # FILL IN: lint_clean = exit code 0 of [sys.executable, "-m", "ruff", "check", "--no-cache",
        #   "--config", str(_RUFF_CONFIG), str(work / "models.py")] (fall back to shutil.which("ruff")
        #   when `python -m ruff` is unavailable).
        # FILL IN: changed_lines = count of '+'/'-' lines (excluding the '+++'/'---' headers) in
        #   difflib.unified_diff(pristine models.py lines, candidate lines).
        raise NotImplementedError
```
**Why**: AC9 — one scoring path, pristine tests, subprocess isolation. `deterministic_pass` is
`tests_total > 0 and tests_passed == tests_total`.

### `tests/benchmarks/test_coder_seat_compare.py` (CREATE)
```python
"""Offline tests of the FEAT-964 coder-seat comparison harness."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.coder_seat_compare.score import score_candidate
from benchmarks.coder_seat_compare.task import SOURCE_FILE, TARGET_FUNCTIONS, blank_functions, materialize

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_blank_functions_keeps_signature_and_docstring():
    source = (REPO_ROOT / SOURCE_FILE).read_text(encoding="utf-8")
    blanked = blank_functions(source, TARGET_FUNCTIONS)
    # FILL IN: compile(blanked) succeeds; each target still has its `def` line and docstring and
    #   its body is exactly `raise NotImplementedError`; tables are byte-identical; a missing name
    #   raises ValueError.
    ...


def test_materialize_refuses_workdir_inside_repo(tmp_path):
    with pytest.raises(ValueError):
        materialize(REPO_ROOT, REPO_ROOT / "benchmarks" / "coder_seat_compare" / "_tmp_ws")
    # FILL IN: also a non-empty tmp_path dir raises ValueError; an empty one returns a 64-hex digest
    #   and contains exactly the four workspace files.


def test_reference_candidate_scores_full_pass(tmp_path):
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    score = score_candidate("reference", REPO_ROOT / SOURCE_FILE, pristine)
    assert score.deterministic_pass and score.tests_total > 0


def test_blanked_candidate_fails_deterministic_checks(tmp_path):
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    score = score_candidate("blank", pristine / "models.py", pristine)
    assert not score.deterministic_pass
    assert score.changed_lines == 0
```

### FILL IN checklist
- [ ] `task.py::blank_functions` slice computation — bounded by its test.
- [ ] `score.py::score_candidate` pytest/junit, ruff, diff — bounded by AC9.
- [ ] the two test bodies marked FILL IN; replace each `...`.

---

## Acceptance Criteria

- [ ] AC9: every candidate is scored by the same pinned tests from the pristine workspace, in a subprocess.
- [ ] The reference (repository) file scores `deterministic_pass: true`; the blanked file does not.
- [ ] No `import parrot` in `benchmarks/coder_seat_compare/`; `ruff check` clean on the new files.

---

## Validation Commands

- `pytest tests/benchmarks/test_coder_seat_compare.py -q`

---

## Test Specification

See the test file block above.

---

## Agent Instructions

1. Work in the feature worktree; verify the Codebase Contract.
2. Mark `"in-progress"`; implement from the blueprint; complete every FILL IN.
3. Run the Validation Command from the worktree root (the scorer's subprocess uses `sys.executable`,
   so run it with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-amazon/src`).
4. Commit only the five files; close the task; fill the Completion Note.

---

## Completion Note


- Task: TASK-6049
- Feature: amazon-ergo-code-seat
- Implementation SHA: edac11ffffbda360627c3feeadec970f8e1b04c0
- Closed at (UTC): 2026-12-04T20:41:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 344.274s · Tokens: n/a |
