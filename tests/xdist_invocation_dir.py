"""Start pytest-xdist workers from the invocation directory (FEAT-912, issue:14262fe241fd).

Importing ``navconfig.conf`` -- which every conftest that imports ``parrot`` pulls in -- runs
``os.chdir(BASE_DIR)``, and ``BASE_DIR`` is the main checkout that owns the shared virtualenv. That
happens while pytest loads the initial conftests, so by ``pytest_sessionstart`` the controller's working
directory is no longer the directory pytest was invoked from.

pytest-xdist starts its workers from the controller's *current* directory, in its own ``trylast``
``pytest_sessionstart``. Each worker fixes its ``invocation_params.dir`` from that start directory and
resolves relative test operands against it. In a linked worktree every worker therefore collected the
MAIN checkout's copy of the selected test files: junit reported ``file="../../../packages/..."`` and the
module part of each node id was empty, so the SDD validation gate saw only unmapped testcases.

``pytest_sessionstart`` below runs ``tryfirst`` and changes back to the invocation directory before the
workers are spawned. It acts only in an xdist controller: a plain run collects in-process from
``config.invocation_params.dir`` already, and is left exactly as it was. Workers still import ``parrot``
and move to ``BASE_DIR`` while their conftests load, which no longer matters -- their invocation
directory is fixed before that.

Loaded by absolute path from the root ``conftest.py``, like ``tests/mock_fspath_guard.py``.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

#: Name pytest-xdist registers its controller session under (``xdist.plugin.pytest_configure``). It is
#: registered only when this process will start workers -- never in a worker or a plain run.
XDIST_CONTROLLER_PLUGIN = "dsession"


def restore_invocation_dir(config: pytest.Config) -> bool:
    """Change back to ``config.invocation_params.dir`` when this process will start xdist workers.

    Args:
        config: The pytest config of the current process.

    Returns:
        True when the working directory was changed; False when this is not an xdist controller or the
        working directory already is the invocation directory.
    """
    if not config.pluginmanager.has_plugin(XDIST_CONTROLLER_PLUGIN):
        return False
    invocation_dir = Path(config.invocation_params.dir)
    if Path.cwd() == invocation_dir:
        return False
    os.chdir(invocation_dir)
    return True


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Restore the invocation directory before pytest-xdist starts its workers.

    Args:
        session: The pytest session being started.
    """
    restore_invocation_dir(session.config)
