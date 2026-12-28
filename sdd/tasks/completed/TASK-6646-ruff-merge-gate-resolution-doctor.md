# TASK-6646: Merge gate resolves ruff like the lint gate; doctor reports a missing ruff; ruff in the workspace dev group

**Feature**: FEAT-1052 — finalize_task fixes (review lineage, host-applied paths, ruff for the merge gate)
**Spec**: `sdd/specs/scripts-finalize-task-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:e6118efc7c50`

---

## Context

Spec §1 C, §2 M3. `check_banned_imports` spawns `ruff` by bare name at the merge boundary (engine.py:3884, :5025) and
fails closed, so on 2026-12-17 every coder merge touching a `.py` file failed (FEAT-1041, FEAT-1042, FEAT-1043). Three
gaps: the workspace root `[dependency-groups] dev` has no ruff (so `uv sync` never installs it and removes one installed
by hand); the bare name ignores the interpreter's bin directory that `lint.resolve_bin` already searches for the lint
gate; `parrot self doctor` has no ruff check.

---

## Scope

**Ladder**: R2 · reuses `resolve_bin` (lint.py:93), `DoctorCheck` (doctor.py:43), ruff already locked (uv.lock:14521, 0.17.4) · est. 35 LOC + tests

- `check_banned_imports` (signature unchanged): after the no-`.py` short-circuit, resolve `ruff_bin` with a lazy
  `resolve_bin` import; `None` → the one "ruff: not installed ..." line of spec §2 M3, without spawning; otherwise spawn
  the resolved path. Docstring updated.
- `doctor.py`: new `_check_ruff()` (`"sdd: ruff"`), called in `_check_sdd` right after `_check_gh()`.
- Root `pyproject.toml`: `"ruff>=0.4"` in `[dependency-groups] dev`; `uv.lock`: the two lines `uv lock` writes for it.
- Tests: two in `test_fidelity.py`, one in `test_doctor_sdd.py`.

**NOT in scope**: `engine.py` (FEAT-1047 is editing it; it calls `check_banned_imports` unchanged);
`packages/ai-parrot/pyproject.toml` (ruff stays in its `dev` extra only; a runtime extra is deferred, spec Non-Goals);
the launcher preflight (`coder_preflight.py`); running `uv lock` / `uv sync` (host step, AC-5).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | resolve ruff via `lint.resolve_bin`; missing-ruff line |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `_check_ruff` + its call in `_check_sdd` |
| `pyproject.toml` | MODIFY | `"ruff>=0.4"` in the workspace `dev` group |
| `uv.lock` | MODIFY | two metadata lines for the workspace root package |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | two tests + imports |
| `packages/ai-parrot/tests/self_/test_doctor_sdd.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `485704e511` (target files identical to `548a164d2d`). Use these exact
> names. Locate every edit by its anchor text.

### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.lint import resolve_bin  # lint.py:93 — LAZY, inside check_banned_imports and _check_ruff only
from parrot.flows.dev_loop.sdd_coder import lint  # tests: monkeypatch.setattr(lint, "resolve_bin", ...); the lazy import reads it at call time
# sdd_coder/__init__.py resolves names lazily (PEP 562), so importing .lint does not pull the engine.
# fidelity.py already imports SPAWN_FAILED_RC, run_bounded (:12). doctor.py already imports shutil, subprocess, Path (:17-21).
# test_fidelity.py imports today (:1-3):
from pathlib import Path
from parrot.flows.dev_loop.sdd_coder.fidelity import check_banned_imports, check_fidelity, parse_task_files
# test_doctor_sdd.py imports pytest, Path and "from parrot.self_ import doctor" (:14-21).
```

### Existing Signatures to Use
```python
async def check_banned_imports(cwd: str, changed: List[str], *, ruff_bin: str = "ruff") -> List[str]  # fidelity.py:93 ; short-circuit :105-107 ; run_bounded argv :108-122 ; SPAWN_FAILED_RC :123-124
def resolve_bin(name: str) -> Optional[str]  # lint.py:93 ; shutil.which(name), then Path(sys.executable).parent / name if executable ; resolve_bin("/nonexistent/ruff") -> None
class DoctorCheck(BaseModel)  # doctor.py:43 ; name, ok, detail="", fix="", informational=False
def failed(checks: list[DoctorCheck]) -> list[DoctorCheck]  # doctor.py:53 ; non-informational failures
def _check_sdd(root: Path) -> list[DoctorCheck]  # doctor.py:392 ; checks.append(_check_gh()) :404
def _check_gh() -> DoctorCheck  # doctor.py:552-563
def _check_project_conventions(root: Path) -> DoctorCheck  # doctor.py:479 ; the lazy-import + ImportError pattern
# test helpers
def _sandbox(tmp_path: Path) -> Path  # test_fidelity.py:55 ; writes a TID251 ruff.toml banning requests/httpx, makes pkg/
def ready_repo(tmp_path, monkeypatch) -> Path  # test_doctor_sdd.py:31 (fixture) ; patches shutil.which → f"/usr/bin/{name}" (:58-63), so resolve_bin("ruff") resolves there
```

### Does NOT Exist
- ~~`_check_ruff`~~, ~~a "ruff" string in doctor.py~~ — added by this task.
- ~~ruff in the root `[dependency-groups] dev`~~ (pyproject.toml:63-78) — added by this task.
- ~~a ruff runtime extra~~ — out of scope; do not add one. No test reads the root dependency groups.
- ~~a module-level `lint` import in fidelity.py~~ — keep it lazy.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/self_/doctor.py", "action": "MODIFY"},
    {"path": "pyproject.toml", "action": "MODIFY"},
    {"path": "uv.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/self_/test_doctor_sdd.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#check_banned_imports",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_sdd",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_gh",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#DoctorCheck",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py#_sandbox",
    "sym:packages/ai-parrot/tests/self_/test_doctor_sdd.py#ready_repo"
  ]
}
```

---

## Implementation Notes

- **Never run `uv lock`, `uv sync` or `uv add`**: the worker sandbox has no route to PyPI and the shared venv belongs to
  the host. Edit `uv.lock` by hand with exactly the two lines below. Measured on the host at `48993ee08f`: those two
  lines are all `uv lock` changes for this manifest edit (ruff 0.17.4 is already locked), `uv lock --check --offline`
  exits 0 with them and 1 without them. Do not touch the `revision` header (a host relock with uv 0.13.7 bumps it 3 → 5).
- The `uv.lock` lists are alphabetical: `ruff` goes after `pytest-xdist` in both. The anchors are each unique; if
  `grep -cF` returns anything but 1 (dev relocked meanwhile), stop and record it in the Completion Note: the host relock
  of AC-5 then applies.
- **Baseline on dev**: `test_fidelity.py`, `test_doctor_sdd.py` and `test_engine_plan_merge.py` pass.
  `test_check_banned_imports_fails_closed_without_ruff` stays green: `resolve_bin("/nonexistent/ruff")` is `None` and
  the new line starts with `ruff:`. `test_engine_plan_merge.py` is a validation target only (FEAT-1047 edits it).
- Every `_check_sdd(ready_repo)` test patches `shutil.which` on the shared module, so `resolve_bin("ruff")` returns
  `/usr/bin/ruff` there and `test_ready_repo_has_no_sdd_failures` stays green; the other `_check_sdd` tests assert
  membership only.
- The resolve happens after the no-`.py` short-circuit, so `ruff_bin="/nonexistent"` with no Python file still returns
  `[]` (two existing tests rely on it).

---

## Implementation Blueprint

### Steps (in order)
1. `check_banned_imports` resolution — *why*: the lint gate already finds the venv's ruff; the merge gate did not.
2. `_check_ruff` and its call — *why*: report a missing ruff before a worker spends attempts on it.
3. Manifest and lock lines — *why*: `uv sync` installs ruff and stops removing it.
4. Tests, then the Validation Commands; check AC-5 with `git diff --numstat`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '``changed`` holds no ``.py`` file (ruff is not spawned then). Fails closed: a missing ruff' fidelity.py) - :97
# occurrences: 1 (verified: grep -cF 'or an exit code >= 2 yields a single ``"ruff: <reason>"`` line. Never raises.' fidelity.py) - :98
# REPLACES the docstring lines :97-98:
    ``changed`` holds no ``.py`` file (ruff is neither resolved nor spawned then). ``ruff_bin`` is resolved with
    ``lint.resolve_bin`` (PATH, then the interpreter's bin directory), the lookup the lint gate uses. Fails closed: an
    unresolvable ruff yields one ``"ruff: not installed ..."`` line naming the install, a spawn failure or an exit
    code >= 2 one ``"ruff: <reason>"`` line (issue:e6118efc7c50). Never raises.
# occurrences: 1 (verified: grep -cF 'rc, out, err = await run_bounded(' fidelity.py) - :108
# BEFORE it (after "        return []" of the short-circuit at :107):
    from parrot.flows.dev_loop.sdd_coder.lint import resolve_bin  # lazy: keeps the module-level imports unchanged

    resolved = resolve_bin(ruff_bin)
    if resolved is None:
        return [
            "ruff: not installed (not on PATH nor next to the Python interpreter); the merge gate needs it for the "
            "TID251 banned-import check: uv pip install 'ruff>=0.4' into the environment that runs parrot-sdd-coder"
        ]
# occurrences: 1 (verified: grep -cF '            ruff_bin,' fidelity.py) - :110 ; REPLACES it:
            resolved,
```

### `packages/ai-parrot/src/parrot/self_/doctor.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'checks.append(_check_gh())' doctor.py) - :404 ; AFTER it:
    checks.append(_check_ruff())
# occurrences: 1 (verified: grep -cF 'def _sdd_status(root: Path) -> dict[str, Any] | None:' doctor.py) - :566
# BEFORE it (after _check_gh, which ends at :563; keep two blank lines around the new function):
def _check_ruff() -> DoctorCheck:
    """``ruff`` resolvable the way the sdd-coder merge gate resolves it (issue:e6118efc7c50).

    Lazy ``resolve_bin`` import; an ImportError degrades to an informational pass. A missing ruff fails (not
    informational): every coder merge that touches a ``.py`` file fails closed without it.
    """
    name = "sdd: ruff"
    try:
        from parrot.flows.dev_loop.sdd_coder.lint import resolve_bin  # lazy, like _check_project_conventions
    except ImportError:
        return DoctorCheck(
            name=name, ok=True, informational=True, detail="sdd-coder modules unavailable in this build"
        )
    path = resolve_bin("ruff")
    if path:
        return DoctorCheck(name=name, ok=True, detail=f"ruff found at {path}")
    return DoctorCheck(
        name=name,
        ok=False,
        detail=(
            "ruff not found on PATH or next to the Python interpreter; "
            "the sdd-coder merge gate fails every .py merge without it"
        ),
        fix=(
            "uv pip install 'ruff>=0.4' into the environment that runs parrot-sdd-coder "
            "(in the ai-parrot workspace, uv sync installs it with the dev group)"
        ),
    )
```

### `pyproject.toml` (MODIFY)
```toml
# occurrences: 1 (verified: grep -cF '"pytest-timeout>=2.3",' pyproject.toml) - :77 (last entry of [dependency-groups] dev) ; AFTER it:
    "ruff>=0.4",
```

### `uv.lock` (MODIFY)
```toml
# occurrences: 1 (verified: grep -cF '    { name = "pytest-xdist" },' uv.lock) - :2597 ([package.dev-dependencies] dev of the workspace root) ; AFTER it:
    { name = "ruff" },
# occurrences: 1 (verified: grep -cF '    { name = "pytest-xdist", specifier = "==3.3.1" },' uv.lock) - :2644 ([package.metadata.requires-dev] dev) ; AFTER it:
    { name = "ruff", specifier = ">=0.4" },
```

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from pathlib import Path' test_fidelity.py) - :1 ; REPLACES it:
import sys
from pathlib import Path

import pytest
# occurrences: 1 (verified: grep -cF 'from parrot.flows.dev_loop.sdd_coder.fidelity import check_banned_imports, check_fidelity, parse_task_files' test_fidelity.py) - :3 ; AFTER it:
from parrot.flows.dev_loop.sdd_coder import lint
# occurrences: 1 (verified: grep -cF 'async def test_check_banned_imports_ignores_noqa_suppression(tmp_path):' test_fidelity.py) - :93 (last test, ends at :100)
# AFTER the end of the file, two blank lines, then:
async def test_check_banned_imports_missing_ruff_names_the_install(tmp_path, monkeypatch):
    """issue:e6118efc7c50: an unresolvable ruff fails closed with the install command, without spawning."""
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(lint, "resolve_bin", lambda name: None)
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    # FILL IN: exactly one line; it starts with "ruff: not installed" and contains "ruff>=0.4" — bounded by AC-2


async def test_check_banned_imports_finds_ruff_next_to_interpreter(tmp_path, monkeypatch):
    """issue:e6118efc7c50: with ruff off PATH, the merge gate still finds the interpreter's own ruff."""
    if not (Path(sys.executable).parent / "ruff").is_file():
        pytest.skip("no ruff next to the interpreter")
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("import requests\n")
    monkeypatch.setenv("PATH", "")
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    # FILL IN: one finding starting "pkg/a.py:1:" (as test_check_banned_imports_flags_requests) — bounded by AC-3
```

### `packages/ai-parrot/tests/self_/test_doctor_sdd.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_project_conventions_check_is_informational(tmp_path: Path) -> None:' test_doctor_sdd.py) - :85
# BEFORE it (after test_ready_repo_has_no_sdd_failures, :80-82), then two blank lines:
def test_ruff_check_reports_missing_ruff_with_fix(ready_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:e6118efc7c50: doctor resolves ruff like the merge gate and fails without it, naming the install."""
    from parrot.flows.dev_loop.sdd_coder import lint

    assert {c.name: c for c in doctor._check_sdd(ready_repo)}["sdd: ruff"].ok
    monkeypatch.setattr(lint, "resolve_bin", lambda name: None)
    check = doctor._check_ruff()
    # FILL IN: not ok, not informational, "ruff>=0.4" in check.fix, check in doctor.failed([check]) — bounded by AC-4
    monkeypatch.setattr(lint, "resolve_bin", lambda name: "/opt/venv/bin/ruff")
    # FILL IN: doctor._check_ruff() is ok and its detail names "/opt/venv/bin/ruff" — bounded by AC-4
```

### FILL IN checklist
- [ ] missing-ruff line assertions — bounded by AC-2
- [ ] interpreter-sibling finding assertion — bounded by AC-3
- [ ] doctor missing / found assertions — bounded by AC-4

---

## Acceptance Criteria

- [ ] AC-1 `check_banned_imports` resolves ruff with `lint.resolve_bin` (lazy import, after the no-`.py` short-circuit) and
      spawns the resolved path; its signature is unchanged; the five existing `check_banned_imports` tests pass unchanged.
- [ ] AC-2 An unresolvable ruff yields exactly one line starting `ruff: not installed` that names `ruff>=0.4`; nothing is
      spawned and nothing raises (`test_check_banned_imports_missing_ruff_names_the_install` passes, and fails on dev).
- [ ] AC-3 With an empty `PATH` and ruff next to `sys.executable`, a `requests` import is still flagged
      (`test_check_banned_imports_finds_ruff_next_to_interpreter`; it skips when no such ruff exists).
- [ ] AC-4 `parrot self doctor` reports `sdd: ruff` from `_check_sdd`, right after `sdd: gh`: missing → `ok=False`, not
      informational, fix names `ruff>=0.4`; found → `ok=True` with the path; an ImportError → informational pass;
      `test_ready_repo_has_no_sdd_failures` stays green.
- [ ] AC-5 The root `pyproject.toml` `[dependency-groups] dev` ends with `"ruff>=0.4",`; `git diff --numstat <base> -- uv.lock`
      is `2 0 uv.lock` (the two lines above, `revision` header untouched); `packages/ai-parrot/pyproject.toml` is unchanged.
      **Host step at `/sdd-done` (not the worker's)**: `uv lock --check` exits 0 (CI runs it too); if it does not
      (dev's lock moved), run `uv lock`, then `uv lock --check`, and commit `uv.lock` on the feature branch.
- [ ] AC-6 The Validation Commands pass; `ruff check` is clean on the four changed `.py` files; `engine.py` is unchanged.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q`
- `pytest packages/ai-parrot/tests/self_/test_doctor_sdd.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py
async def test_check_banned_imports_missing_ruff_names_the_install(tmp_path, monkeypatch):
    """issue:e6118efc7c50: one "ruff: not installed" line naming ruff>=0.4. RED on dev (dev spawns ruff)."""
async def test_check_banned_imports_finds_ruff_next_to_interpreter(tmp_path, monkeypatch):
    """issue:e6118efc7c50: empty PATH, venv ruff still found. RED on dev (bare-name spawn fails); skips without a venv ruff."""
# packages/ai-parrot/tests/self_/test_doctor_sdd.py
def test_ruff_check_reports_missing_ruff_with_fix(ready_repo, monkeypatch) -> None:
    """issue:e6118efc7c50: sdd: ruff fails without ruff and passes with it. RED on dev (no sdd: ruff check)."""
```

---

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6646
- Feature: scripts-finalize-task-fixes
- Implementation SHA: 7765d35cb87bd293f7f962465a9da64172c6aa04
- Closed at (UTC): 2026-12-19T10:18:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 192s · Tokens: 3115823 in / 10582 out |
