"""``parrot mcp-local`` keeps root logging at WARNING on stderr after its deferred import (issue:54f11dcd290d).

navconfig configures logging once, on the first import of ``navconfig.logging``, and resets the root logger
to its own level and handlers (DEBUG whenever navconfig's ``DEBUG`` is true). ``mcp_local()`` configures
stderr logging *before* the deferred ``parrot.mcp.toolkit_server`` import, so that reset used to undo it and
every parrot DEBUG record reached the server's stderr. Only a fresh interpreter, where navconfig has not
configured logging yet, reproduces the ordering, so the probe runs in a subprocess.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import parrot.mcp.local_cli as local_cli

_PROBE = """
import contextlib
import json
import logging
import sys

from parrot.mcp.local_cli import _configure_stderr_logging

_configure_stderr_logging()
# The deferred import mcp_local() performs after configuring logging, with the same stdout guard.
with contextlib.redirect_stdout(sys.stderr):
    import parrot.mcp.toolkit_server  # noqa: F401

root = logging.getLogger()
print(json.dumps({
    "root_level": root.level,
    "handlers": [type(handler).__name__ for handler in root.handlers],
    "to_stderr": [getattr(handler, "stream", None) is sys.stderr for handler in root.handlers],
    "store_debug": logging.getLogger("parrot.knowledge.wiki.store").isEnabledFor(logging.DEBUG),
}))
"""


def test_root_logging_survives_the_deferred_parrot_import() -> None:
    """After the deferred import the root logger is still WARNING with one stderr handler."""
    src_root = Path(local_cli.__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(src_root), env.get("PYTHONPATH")]))
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    report = json.loads(completed.stdout.strip().splitlines()[-1])
    assert report["root_level"] == logging.WARNING
    assert report["handlers"] == ["StreamHandler"]
    assert report["to_stderr"] == [True]
    assert report["store_debug"] is False
