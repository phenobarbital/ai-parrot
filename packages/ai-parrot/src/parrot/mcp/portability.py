"""Shared command-form decision for installer emitters."""

from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path
from typing import Literal

from parrot.launcher import managed_launcher_on_path

PortableReason = Literal["explicit", "sticky", "launcher", "project-venv", "baked-fallback"]


@dataclasses.dataclass(frozen=True)
class PortableDecision:
    """Chosen form, provenance and optional fallback explanation."""

    portable: bool
    reason: PortableReason
    note: str | None


BAKED_NOTE_TEMPLATE: str = (
    "note: host config baked to absolute paths ({prefix}); to commit a machine-independent config, re-run with "
    "--portable (with this repository's venv active, or with the global launcher on PATH)"
)


def project_venv_active(root: Path | None) -> bool:
    """Whether the running interpreter's venv (``sys.prefix``) lives inside ``root`` — a repo-only install.

    Args:
        root: Repository root, or ``None`` when the caller has none.

    Returns:
        ``False`` for ``root=None``; never raises (an OSError while resolving paths returns False).
    """
    if root is None:
        return False
    try:
        base = os.path.realpath(root)
        current = os.path.realpath(sys.prefix)
    except OSError:
        return False
    return current == base or current.startswith(base + os.sep)


def resolve_portable_mode(explicit: bool | None, *, current: bool | None, root: Path | None = None) -> PortableDecision:
    """Resolve explicit, sticky, launcher, project-venv and baked-fallback choices in that order."""
    if explicit is not None:
        return PortableDecision(explicit, "explicit", None)
    if current is not None:
        return PortableDecision(current, "sticky", None)
    if managed_launcher_on_path():
        return PortableDecision(True, "launcher", None)
    if project_venv_active(root):
        return PortableDecision(True, "project-venv", None)
    return PortableDecision(False, "baked-fallback", BAKED_NOTE_TEMPLATE.format(prefix=sys.prefix))
