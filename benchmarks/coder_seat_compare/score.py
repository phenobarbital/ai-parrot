"""Deterministic scoring of one candidate models.py (FEAT-964)."""

from __future__ import annotations

import difflib
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from benchmarks.coder_seat_compare.models import Score

_PYTEST_TIMEOUT_S = 300
_RUFF_CONFIG = Path(__file__).resolve().parents[2] / "ruff.toml"
# Captured before `import parrot` loads project env files: the pytest subprocess runs model-written code.
_BASE_ENV = dict(os.environ)


def _junit_counts(junit: Path) -> tuple[int, int, int, int] | None:
    """Return JUnit tests, failures, errors and skipped counts, if available."""
    try:
        root = ET.parse(junit).getroot()
    except (ET.ParseError, OSError):
        return None
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return None

    def count(name: str) -> int:
        return int(suite.attrib.get(name, "0"))

    try:
        return count("tests"), count("failures"), count("errors"), count("skipped")
    except ValueError:
        return None


def _run_ruff(work: Path) -> bool:
    """Run ruff against *work* using the configured repository executable."""
    args = ["check", "--no-cache", "--config", str(_RUFF_CONFIG), str(work / "models.py")]
    try:
        result = subprocess.run(
            [sys.executable, "-m", "ruff", *args],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except OSError:
        result = None

    if result is not None and not (result.returncode != 0 and "No module named ruff" in result.stderr):
        return result.returncode == 0

    ruff = shutil.which("ruff")
    if ruff is None:
        return False
    result = subprocess.run(
        [ruff, *args],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    return result.returncode == 0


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
        pytest_args = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(work),
            f"--junitxml={junit}",
            "test_bedrock_models.py",
        ]
        try:
            subprocess.run(
                pytest_args,
                cwd=work,
                env=_BASE_ENV,
                timeout=_PYTEST_TIMEOUT_S,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            counts = None
        else:
            counts = _junit_counts(junit) if junit.is_file() else None

        if counts is None:
            tests_passed = tests_total = 0
        else:
            tests, failures, errors, skipped = counts
            tests_total = tests
            tests_passed = tests - failures - errors - skipped

        lint_clean = _run_ruff(work)
        pristine = (pristine_tests / "models.py").read_text(encoding="utf-8").splitlines(keepends=True)
        actual = candidate.read_text(encoding="utf-8").splitlines(keepends=True)
        changed_lines = sum(
            1
            for line in difflib.unified_diff(pristine, actual)
            if line[:1] in {"+", "-"} and not line.startswith(("+++", "---"))
        )

    return Score(
        arm=arm,
        tests_passed=tests_passed,
        tests_total=tests_total,
        lint_clean=lint_clean,
        changed_lines=changed_lines,
        deterministic_pass=tests_total > 0 and tests_passed == tests_total,
    )
