# TASK-6251: PR CI job runs the SDD installer contract tests

**Feature**: FEAT-992 — SDD installer asset gates in PR CI
**Spec**: `sdd/specs/sdd-test-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6249
**Discovered-from**: `issue:0faa53a0bf7b`
**Assigned-to**: unassigned

---

## Context

Spec §2 D3, §3 Module 3, AC5. No pull-request workflow runs `packages/ai-parrot/tests/sdd/`. `test-core` collects
the root `tests/` only, and only the scheduled `nightly-tests.yml` runs the ai-parrot suite. So the installer
contract tests (`test_agy_contract_repo_copy_matches_package`, `test_sdd_flow_in_foreign_repo`, …) never gate a PR.
`test_installer.py` takes about 20 s, and TASK-6249 makes it green.

---

## Scope

**Ladder**: R6 · reuses the `install-guide` job (`.github/workflows/ci.yml:230`) · est. 25 LOC (YAML)

- New job `sdd-installer-tests` in `ci.yml`, inserted before `  test-core:`.
- Extend the comment above "Check packaged SDD assets are in sync (FEAT-633)" to name `packaged-twin-diverged`.
- New wiring test `tests/sdd_scripts/test_sdd_installer_ci_job.py`.

**NOT in scope**: running the whole `packages/ai-parrot/tests/sdd/` directory (two unrelated red tests); any other job;
`nightly-tests.yml`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.github/workflows/ci.yml` | MODIFY | new `sdd-installer-tests` job + comment line |
| `tests/sdd_scripts/test_sdd_installer_ci_job.py` | CREATE | wiring tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pathlib import Path                # stdlib
import pytest                           # yaml via pytest.importorskip("yaml"), as tests/sdd_scripts/test_check_ledger_snapshot.py:290 does
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `.github/workflows/ci.yml` | `  install-guide:` | 230 | 1 |
| `.github/workflows/ci.yml` | `    if: ${{ !cancelled() && needs.select-checks.outputs.full_suite != 'false' }}` | 232 (install-guide) | many: use the `install-guide` one as the model only |
| `.github/workflows/ci.yml` | `  test-core:` | 300 | 1 |
| `.github/workflows/ci.yml` | `      - name: Check packaged SDD assets are in sync (FEAT-633)` | 165 | 1 |
| `.github/workflows/ci.yml` | `        run: mkdir -p env/dev && touch env/dev/.env` | 253 (install-guide) | several: copy the step |

`install-guide` steps (model): `actions/checkout@v6`; `actions/setup-python@v6` with `python-version: "3.12"`;
`astral-sh/setup-uv@v10.2.0` with `version: "latest"`; `Scaffold NavConfig environment`; then
`uv run pytest packages/ai-parrot/tests/docs/ -q`.

### Does NOT Exist
- ~~a PR job that runs `packages/ai-parrot/tests/sdd/`~~ before this task.
- ~~`uv sync --all-packages` in `install-guide`~~: it relies on `uv run`'s default sync. Do the same.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".github/workflows/ci.yml", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_sdd_installer_ci_job.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Resolve `ci.yml` from `__file__`, never the CWD (see `TestCiWiring` in `tests/sdd_scripts/test_check_ledger_snapshot.py`).
- If a local `uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q` from a clean environment shows a missing
  import, add `uv sync --package ai-parrot` before the test step. Never `--all-packages`.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the job before `  test-core:`, because the spec fixes its name, gate and command (D3).
2. Add one line to the FEAT-633 comment block naming `packaged-twin-diverged` (TASK-6250's new kind).
3. Write the wiring test.

### `.github/workflows/ci.yml` (MODIFY)
```yaml
  # INSERT before `  test-core:` (verified: ci.yml:300, occurrences 1)
  # FEAT-992: the installer contract tests are the only check of what `parrot sdd install` writes into a
  # foreign repository (twin equality, `parrot sdd <noun> <verb>` resolution, autopilot agents). test-core
  # collects the root tests/ tree only, so without this job they ran nightly at best.
  sdd-installer-tests:
    needs: select-checks
    if: ${{ !cancelled() && needs.select-checks.outputs.full_suite != 'false' }}
    name: SDD installer contract tests
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6

      - name: Set up Python
        uses: actions/setup-python@v6
        with:
          python-version: "3.12"

      - name: Install uv
        uses: astral-sh/setup-uv@v10.2.0
        with:
          version: "latest"

      - name: Scaffold NavConfig environment
        run: mkdir -p env/dev && touch env/dev/.env

      - name: SDD installer contract tests (FEAT-992)
        run: uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q

```
- FILL IN: one comment line above `- name: Check packaged SDD assets are in sync (FEAT-633)` (ci.yml:165): a
  `PACKAGED_ONLY` asset whose repo twin differs fails as `packaged-twin-diverged` — bounded by: comment only.

### `tests/sdd_scripts/test_sdd_installer_ci_job.py` (CREATE)
```python
"""FEAT-992: a pull-request job runs the SDD installer contract tests."""

from __future__ import annotations

from pathlib import Path

import pytest

_CI = Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"
_JOB = "sdd-installer-tests"
_COMMAND = "pytest packages/ai-parrot/tests/sdd/test_installer.py"


def _jobs() -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(_CI.read_text(encoding="utf-8"))["jobs"]


def test_job_runs_installer_tests() -> None:
    steps = _jobs()[_JOB]["steps"]
    assert any(_COMMAND in str(step.get("run", "")) for step in steps)


def test_job_is_gated_like_install_guide() -> None:
    jobs = _jobs()
    assert jobs[_JOB]["needs"] == "select-checks"
    assert jobs[_JOB]["if"] == jobs["install-guide"]["if"]


def test_job_scaffolds_navconfig_env_before_pytest() -> None:
    # FILL IN: index of the step whose run contains "mkdir -p env/dev" < index of the step whose run contains _COMMAND.
    ...
```

### FILL IN checklist
- [ ] The ordering test body.
- [ ] The FEAT-633 comment line.

---

## Acceptance Criteria

- [ ] `ci.yml` has `sdd-installer-tests`, gated like `install-guide`, scaffolding `env/dev` and running
      `uv run pytest packages/ai-parrot/tests/sdd/test_installer.py -q` (spec AC5).
- [ ] The workflow still parses (`yaml.safe_load`), and the wiring tests pass.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_installer_ci_job.py -q`

---

## Test Specification

See the blueprint test module (three tests).

---

## Agent Instructions

1. Work inside the FEAT-992 feature worktree, never on `dev`.
2. Mark the task `in-progress` in `sdd/tasks/index/sdd-test-installer-fixes.json`.
3. Follow the blueprint. Run the Validation Commands from the worktree root, and commit only the two listed files:
   `feat(sdd-test-installer-fixes): TASK-6251 — PR CI job for the SDD installer tests`.
4. Close with the worktree-safe close script and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6251
- Feature: sdd-test-installer-fixes
- Implementation SHA: c2b12c0ad0985b103102c5a7737bfe6d34b2f3b2
- Closed at (UTC): 2026-12-08T16:21:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 89.9s · Tokens: 435204 in / 2484 out |
