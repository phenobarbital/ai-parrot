"""FEAT-912: pytest-xdist workers start from the invocation directory (issue:14262fe241fd).

Importing ``navconfig.conf`` changes the controller's working directory to the main checkout while the
conftests load. pytest-xdist then starts its workers from there, so in a worktree they collected the
main checkout's test files. ``tests/xdist_invocation_dir.py`` restores the invocation directory first.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

_HELPER = Path(__file__).resolve().parent / "xdist_invocation_dir.py"
_REPO_ROOT = _HELPER.parent.parent


def _load_helper() -> ModuleType:
    """Load a private instance of the helper by path (the root conftest owns the shared one)."""
    spec = importlib.util.spec_from_file_location("feat912_xdist_invocation_dir_under_test", _HELPER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _PluginManager:
    """The one ``PytestPluginManager`` method the helper calls."""

    def __init__(self, names: tuple[str, ...]) -> None:
        self._names = set(names)

    def has_plugin(self, name: str) -> bool:
        return name in self._names


def _config(invocation_dir: Path, *, plugins: tuple[str, ...] = ("dsession",)) -> SimpleNamespace:
    return SimpleNamespace(
        pluginmanager=_PluginManager(plugins),
        invocation_params=SimpleNamespace(dir=invocation_dir),
    )


@pytest.fixture
def checkouts(tmp_path: Path) -> tuple[Path, Path]:
    """A ``main`` and a ``wt`` directory standing in for the main checkout and a worktree."""
    main = tmp_path / "main"
    worktree = tmp_path / "wt"
    main.mkdir()
    worktree.mkdir()
    return main.resolve(), worktree.resolve()


def test_controller_returns_to_invocation_dir(checkouts, monkeypatch) -> None:
    main, worktree = checkouts
    monkeypatch.chdir(main)

    assert _load_helper().restore_invocation_dir(_config(worktree)) is True
    assert Path.cwd() == worktree


def test_plain_run_is_left_alone(checkouts, monkeypatch) -> None:
    """No xdist controller (plain run, worker, ``-n 0``): the cwd navconfig chose is kept."""
    main, worktree = checkouts
    monkeypatch.chdir(main)

    assert _load_helper().restore_invocation_dir(_config(worktree, plugins=())) is False
    assert Path.cwd() == main


def test_already_in_invocation_dir_is_noop(checkouts, monkeypatch) -> None:
    _main, worktree = checkouts
    monkeypatch.chdir(worktree)

    assert _load_helper().restore_invocation_dir(_config(worktree)) is False
    assert Path.cwd() == worktree


def test_hook_runs_before_xdist_spawns_workers() -> None:
    """xdist spawns in a ``trylast`` ``pytest_sessionstart``; ours must be ``tryfirst``."""
    hook = _load_helper().pytest_sessionstart
    assert getattr(hook, "pytest_impl", {}).get("tryfirst") is True


def test_root_conftest_registers_the_hook(request) -> None:
    root_conftest = str(_REPO_ROOT / "conftest.py")
    plugins = [
        plugin
        for plugin in request.config.pluginmanager.get_plugins()
        if getattr(plugin, "__file__", None) == root_conftest
    ]
    assert plugins, "the repository root conftest.py is not loaded in this session"
    shared = sys.modules["parrot_xdist_invocation_dir"]
    assert plugins[0].pytest_sessionstart is shared.pytest_sessionstart


# ---------------------------------------------------------------------------
# End to end: a real ``pytest -n 2`` run whose conftest moves the cwd at import time
# ---------------------------------------------------------------------------

_CHDIR_CONFTEST = """\
import os

os.chdir({main!r})  # what ``import navconfig.conf`` does to the xdist controller
"""

_HOOK_CONFTEST = """\
import importlib.util

_spec = importlib.util.spec_from_file_location("xdist_invocation_dir_e2e", {helper!r})
_helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helper)
pytest_sessionstart = _helper.pytest_sessionstart
"""


def _build_tree(main: Path, worktree: Path, *, with_hook: bool) -> None:
    """Write the same test file in both checkouts: failing in ``main``, passing in ``wt``."""
    for checkout, outcome in ((main, "False"), (worktree, "True")):
        (checkout / "pytest.ini").write_text("[pytest]\n")
        (checkout / "tests").mkdir()
        (checkout / "tests" / "test_probe.py").write_text(f"def test_probe():\n    assert {outcome}\n")
    conftest = _CHDIR_CONFTEST.format(main=str(main))
    if with_hook:
        conftest += "\n" + _HOOK_CONFTEST.format(helper=str(_HELPER))
    (worktree / "conftest.py").write_text(textwrap.dedent(conftest))


def _run_xdist(worktree: Path, junit: Path) -> tuple[subprocess.CompletedProcess[str], list[dict[str, str]]]:
    """Run ``pytest -n 2`` from the worktree the way the SDD validation runner does."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PYTEST_ADDOPTS", "PYTEST_XDIST"))}
    env.pop("PYTEST_CURRENT_TEST", None)
    argv = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-n",
        "2",
        "-o",
        "junit_family=xunit1",
        f"--junitxml={junit}",
        "--confcutdir",
        str(worktree),
        "--rootdir",
        str(worktree),
        "tests/test_probe.py",
    ]
    proc = subprocess.run(argv, cwd=worktree, env=env, capture_output=True, text=True, timeout=180, check=False)
    cases = [dict(node.attrib) for node in ET.parse(junit).getroot().iter("testcase")] if junit.exists() else []
    return proc, cases


def test_xdist_workers_collect_the_invocation_dirs_tests(checkouts, tmp_path) -> None:
    pytest.importorskip("xdist")
    main, worktree = checkouts
    _build_tree(main, worktree, with_hook=True)

    proc, cases = _run_xdist(worktree, tmp_path / "junit.xml")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [(case["file"], case["classname"]) for case in cases] == [("tests/test_probe.py", "tests.test_probe")]


def test_without_the_hook_workers_collect_the_other_checkout(checkouts, tmp_path) -> None:
    """Control: the simulated chdir really reproduces issue:14262fe241fd without the hook."""
    pytest.importorskip("xdist")
    main, worktree = checkouts
    _build_tree(main, worktree, with_hook=False)

    proc, cases = _run_xdist(worktree, tmp_path / "junit.xml")

    assert proc.returncode != 0, "the main checkout's failing probe should have run"
    assert len(cases) == 1
    assert cases[0]["file"].startswith("../"), cases
