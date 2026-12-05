"""Deterministic scoring of one candidate models.py (FEAT-964)."""

from __future__ import annotations

import difflib
import importlib.util
import os
import shutil
import signal
import stat
import subprocess
import sys
import sysconfig
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from benchmarks.coder_seat_compare.models import Score

_PYTEST_TIMEOUT_S = 300
_RUFF_CONFIG = Path(__file__).resolve().parents[2] / "ruff.toml"
_PYTEST_PACKAGES = ("pytest", "_pytest", "pluggy", "packaging", "iniconfig", "pygments", "py")
_SANDBOX_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
_MAX_JUNIT_BYTES = 4 * 1024 * 1024


def _junit_counts(junit: Path) -> tuple[int, int, int, int] | None:
    """Return JUnit tests, failures, errors and skipped counts, if available."""
    try:
        # Results are untrusted: never follow a candidate-created link onto the host.
        fd = os.open(junit, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_JUNIT_BYTES:
                return None
            root = ET.fromstring(stream.read(_MAX_JUNIT_BYTES + 1))
    except (ET.ParseError, OSError):
        return None
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return None

    def count(name: str) -> int:
        return int(suite.attrib.get(name, "0"))

    try:
        counts = count("tests"), count("failures"), count("errors"), count("skipped")
        if min(counts) < 0 or sum(counts[1:]) > counts[0]:
            return None
        return counts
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


def _sandbox_argv(work: Path, runtime: Path, results: Path) -> list[str]:
    """Build an allowlist sandbox for system CPython and a curated pytest runtime.

    Raises:
        RuntimeError: When Linux, Bubblewrap or the supported system runtime is absent.
    """
    bwrap = shutil.which("bwrap")
    if sys.platform != "linux" or bwrap is None:
        raise RuntimeError("Scoring requires Linux and Bubblewrap (bwrap); host execution is forbidden")
    python = Path(sys.executable).resolve()
    stdlib = Path(sysconfig.get_path("stdlib")).resolve()
    if python.parent != Path("/usr/bin") or stdlib.parent != Path("/usr/lib"):
        raise RuntimeError("Scoring requires system CPython under /usr; refusing an unbounded runtime mount")
    multiarch = sysconfig.get_config_var("MULTIARCH")
    if not multiarch or "/" in multiarch:
        raise RuntimeError("Scoring cannot identify the system shared-library directory")
    libraries = Path("/usr/lib") / multiarch
    if not libraries.is_dir():
        raise RuntimeError("Scoring system shared-library directory is missing")
    for name in _PYTEST_PACKAGES:
        spec = importlib.util.find_spec(name)
        if spec is None or spec.origin is None:
            raise RuntimeError(f"Scoring runtime dependency is missing: {name}")
        if spec.submodule_search_locations is None:
            shutil.copyfile(spec.origin, runtime / f"{name}.py")
        else:
            shutil.copytree(Path(spec.origin).parent, runtime / name, ignore=shutil.ignore_patterns("__pycache__"))
    argv = [
        bwrap,
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--ro-bind",
        str(python),
        str(python),
        "--ro-bind",
        str(stdlib),
        str(stdlib),
        "--ro-bind",
        str(libraries),
        str(libraries),
        "--symlink",
        "usr/lib",
        "/lib",
    ]
    if Path("/usr/lib64").is_dir():
        argv += ["--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/lib64", "/lib64"]
    for name in ("site-packages", "dist-packages"):
        if (stdlib / name).is_dir():
            argv += ["--tmpfs", str(stdlib / name)]
    argv += [
        "--ro-bind",
        str(runtime),
        "/runtime",
        "--ro-bind",
        str(work),
        "/work",
        "--bind",
        str(results),
        "/results",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home/sandbox",
        "--chdir",
        "/work",
        "--setenv",
        "HOME",
        "/home/sandbox",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
        "1",
        "--",
        str(python),
        "-I",
        "-S",
        "-B",
        "-c",
    ]
    return argv


def _run_sandbox(argv: list[str], timeout: float, *, diagnostic: bool = False) -> int:
    """Run with no inherited input, file descriptors or pipes held open by descendants."""
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(
            argv,
            env=_SANDBOX_ENV,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors if diagnostic else subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        ) as process,
    ):
        try:
            returncode = process.wait(timeout=timeout)
        except BaseException:
            # The outer bwrap monitor owns a private PID namespace. Killing its
            # process group also tears down that namespace and all candidate children.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        if diagnostic and returncode:
            errors.seek(0)
            detail = errors.read(2048).decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Scoring sandbox preflight failed: {detail or 'no diagnostic output'}")
        return returncode


def score_candidate(arm: str, candidate: Path, pristine_tests: Path) -> Score:
    """Score a copied candidate exclusively inside Linux/Bubblewrap containment.

    Only the system Python/pytest runtime and immutable scoring inputs are visible.
    The checkout, home, host environment and network are unavailable. Model-generation
    arms are outside this boundary. Candidate-written results are not an integrity proof.

    Raises:
        RuntimeError: When containment cannot be established; never falls back to the host.
    """
    candidate, pristine_tests = candidate.resolve(), pristine_tests.resolve()
    with tempfile.TemporaryDirectory(prefix="coder-seat-score-") as tmp:
        root = Path(tmp)
        work, runtime, results = (root / name for name in ("inputs", "runtime", "results"))
        for directory in (work, runtime, results):
            directory.mkdir()
        shutil.copyfile(candidate, work / "models.py")
        for name in ("test_bedrock_models.py", "conftest.py"):
            shutil.copyfile(pristine_tests / name, work / name)
        argv = _sandbox_argv(work, runtime, results)
        bootstrap = (
            "import sys; sys.path[:0] = ['/runtime', '/work']; import pytest; "
            "raise SystemExit(pytest.main(['-q', '-p', 'no:cacheprovider', "
            "'--rootdir=/work', '--confcutdir=/work', "
            "'--junitxml=/results/junit.xml', 'test_bedrock_models.py']))"
        )
        try:
            if (
                _run_sandbox([*argv, "import sys; sys.path.insert(0, '/runtime'); import pytest"], 15, diagnostic=True)
                != 0
            ):
                raise RuntimeError("Scoring sandbox preflight failed; check Bubblewrap namespaces and system Python")
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("Scoring sandbox is unavailable; host execution is forbidden") from exc
        try:
            returncode = _run_sandbox([*argv, bootstrap], _PYTEST_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            returncode, counts = -1, None
        except OSError as exc:
            raise RuntimeError("Scoring sandbox launch failed; host execution is forbidden") from exc
        else:
            counts = _junit_counts(results / "junit.xml")
        if counts is None:
            tests_passed = tests_total = 0
        else:
            tests, failures, errors, skipped = counts
            tests_total = tests
            tests_passed = tests - failures - errors - skipped

        lint_clean = _run_ruff(work)
        pristine = (pristine_tests / "models.py").read_text(encoding="utf-8").splitlines(keepends=True)
        actual = (work / "models.py").read_text(encoding="utf-8").splitlines(keepends=True)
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
        deterministic_pass=returncode == 0 and tests_total > 0 and tests_passed == tests_total,
    )
