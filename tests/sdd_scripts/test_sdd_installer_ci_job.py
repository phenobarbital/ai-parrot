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
    steps = _jobs()[_JOB]["steps"]
    scaffold_idx = None
    pytest_idx = None
    for i, step in enumerate(steps):
        run = step.get("run", "")
        if "mkdir -p env/dev" in run:
            scaffold_idx = i
        if _COMMAND in run:
            pytest_idx = i
    assert scaffold_idx is not None, "NavConfig scaffold step not found"
    assert pytest_idx is not None, "pytest step not found"
    assert scaffold_idx < pytest_idx, "NavConfig scaffold must run before pytest"
