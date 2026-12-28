"""Private, per-worker report directories under ``static_dir/reports/repl_sessions`` (FEAT-1066).

Both the turn-scope tool (one directory per instance) and the agent-scope registry (one directory per pool
generation) create their areas here, so the location, the permissions and the exclusivity stay the same.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
from pathlib import Path

logger = logging.getLogger(__name__)

#: Directory names of turn-scope tool instances; registry generations use bare hex names and are never swept.
_TOOL_AREA_NAME = re.compile(r"pythonrepl-[0-9a-f]{32}")


def output_parent(static_dir: Path) -> Path:
    """Return the resolved parent of every private output area under ``static_dir``."""
    return (Path(static_dir).resolve() / "reports" / "repl_sessions").resolve()


def create_output_area(static_dir: Path, name: str) -> Path:
    """Create the exclusive, owner-only output area ``name`` under ``static_dir``.

    Args:
        static_dir: The served static root.
        name: A single path component, unique per owner.

    Returns:
        The newly created, resolved directory.

    Raises:
        ValueError: The area would leave ``static_dir``.
        OSError: The directory cannot be created, or already exists.
    """
    static = Path(static_dir).resolve()
    parent = output_parent(static)
    target = (parent / name).resolve()
    if target.parent != parent or not str(parent).startswith(str(static) + os.sep):
        raise ValueError(f"private REPL output directory escapes static_dir: {target}")
    parent.mkdir(parents=True, exist_ok=True)
    target.mkdir(mode=0o700, exist_ok=False)
    return target


def sweep_expired_areas(static_dir: Path, retention_days: int) -> int:
    """Delete tool-instance areas not used for ``retention_days``, together with the reports inside them.

    An area's age is its directory modification time, which its owner refreshes on every worker use.
    Symlinks and directories that do not carry a tool-instance name are left alone.

    Args:
        static_dir: The served static root.
        retention_days: Age in days after which an area expires; ``0`` or less keeps everything.

    Returns:
        The number of areas removed.
    """
    if retention_days <= 0:
        return 0
    limit = time.time() - retention_days * 86400
    removed = 0
    try:
        with os.scandir(output_parent(static_dir)) as entries:
            for entry in entries:
                try:
                    if not _TOOL_AREA_NAME.fullmatch(entry.name) or not entry.is_dir(follow_symlinks=False):
                        continue
                    if entry.stat(follow_symlinks=False).st_mtime >= limit:
                        continue
                    shutil.rmtree(entry.path)
                    removed += 1
                except OSError as exc:
                    logger.warning("cannot remove expired REPL output area %s: %s", entry.path, exc)
    except OSError as exc:
        logger.debug("no REPL output areas to sweep: %s", exc)
    return removed
