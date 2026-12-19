"""Shared fixtures for the repl_worker test suite."""

import importlib
from pathlib import Path

import pytest

abstract_module = importlib.import_module("parrot.tools.abstract")


@pytest.fixture
def repl_output_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a fresh, writable per-test output directory that passes the ``STATIC_DIR`` guards.

    Two path-traversal guards confine tool output to ``STATIC_DIR``:
    ``AbstractTool.__init__`` accepts only ``STATIC_DIR`` or ``OUTPUT_DIR``, and
    ``PythonREPL._setup_environment`` accepts only ``self.static_dir`` (which
    defaults to ``STATIC_DIR``). The configured ``STATIC_DIR`` resolves to the
    primary checkout's ``static/``, which is read-only inside the SDD sandbox
    (issue:43b5b164f696), so the fixture points ``STATIC_DIR`` at the test's own
    ``tmp_path`` instead. Both halves are needed, as in the ``report_dir``
    fixtures of ``test_pool.py`` and ``test_interrupt.py``:

    * ``abstract_module.STATIC_DIR`` is patched for this (pytest) process;
    * the ``STATIC_DIR`` env var is set for spawned worker subprocesses, which
      inherit the environment and re-import ``parrot.conf`` fresh (navconfig
      reads ``os.environ`` before falling back to ``BASE_DIR/static``).

    Args:
        tmp_path: pytest's per-test temporary directory, used as ``STATIC_DIR``.
        monkeypatch: pytest's monkeypatch fixture; undoes both patches after the test.

    Returns:
        Path: an existing, empty directory under the patched ``STATIC_DIR``.
    """
    static_dir = tmp_path.resolve()
    monkeypatch.setattr(abstract_module, "STATIC_DIR", static_dir)
    monkeypatch.setenv("STATIC_DIR", str(static_dir))
    output_dir = static_dir / "repl_output"
    output_dir.mkdir()
    return output_dir
