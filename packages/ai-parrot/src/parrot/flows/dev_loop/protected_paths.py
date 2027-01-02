"""Host-applied agent configuration a delegated coder must never change (issue:5c75ea61aceb).

The host sandbox denies a worker the agent definitions, slash commands, skills, hooks, workflows and
settings under ``.claude/``. In-process coder seats and the engine merge run outside that sandbox, so the
same list is enforced by the coder file tools and by the merge fidelity gate. The file tools also refuse the standing
store (``sdd/standing/``). Standard library only.
"""

from __future__ import annotations

import os
from pathlib import Path

STANDING_PREFIX: str = "sdd/standing/"

PROTECTED_AGENT_CONFIG_DIRS: tuple[str, ...] = (
    ".claude/agents/",
    ".claude/commands/",
    ".claude/hooks/",
    ".claude/skills/",
    ".claude/workflows/",
)
PROTECTED_AGENT_CONFIG_FILES: tuple[str, ...] = (".claude/settings.json", ".claude/settings.local.json")


def is_protected_agent_config(path: str) -> bool:
    """Return whether the repository-relative ``path`` is host-applied agent configuration."""
    return path in PROTECTED_AGENT_CONFIG_FILES or path.startswith(PROTECTED_AGENT_CONFIG_DIRS)


def refuse_protected_write(cwd: Path, path: Path) -> None:
    """Reject a delegated coder's file-tool write to the standing store or agent configuration.

    The written name, the name with only its parent resolved (a symlink that is itself removed or
    renamed) and the resolved destination are all checked, so an alias into a protected place and a
    symlink pointing out of one are both refused.

    Args:
        cwd: The coder's worktree root.
        path: The file the tool is about to write.

    Raises:
        ValueError: If any of those names is in the standing store or is host-applied agent configuration.
    """
    roots = (cwd.resolve(), Path(os.path.abspath(cwd)))
    names = (Path(os.path.abspath(path)), path.parent.resolve() / path.name, path.resolve())
    for name in names:
        for root in roots:
            if not name.is_relative_to(root):
                continue
            relative = name.relative_to(root).as_posix()
            if f"{relative}/".startswith(STANDING_PREFIX):
                raise ValueError(
                    f"{relative} is part of the standing store ({STANDING_PREFIX}): a delegated coder must not "
                    "change it. Leave it untouched and report it in your final output."
                )
            if is_protected_agent_config(relative):
                raise ValueError(
                    f"{relative} is host-applied agent configuration: a delegated coder must not change it. "
                    "Leave it untouched and report it in your final output."
                )
