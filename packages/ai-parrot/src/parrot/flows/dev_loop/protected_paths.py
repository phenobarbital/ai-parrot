"""Host-applied agent configuration a delegated coder must never change (issue:5c75ea61aceb).

The host sandbox denies a worker the agent definitions, slash commands, skills, hooks, workflows and
settings under ``.claude/``. In-process coder seats and the engine merge run outside that sandbox, so the
same list is enforced by the coder file tools and by the merge fidelity gate. Standard library only.
"""

from __future__ import annotations

from pathlib import Path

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
    """Reject a delegated coder's file-tool write to agent configuration, through aliases too.

    Args:
        cwd: The coder's worktree root.
        path: The file the tool is about to write.

    Raises:
        ValueError: If the resolved target is host-applied agent configuration.
    """
    root, target = cwd.resolve(), path.resolve()
    if not target.is_relative_to(root):
        return
    relative = target.relative_to(root).as_posix()
    if is_protected_agent_config(relative):
        raise ValueError(
            f"{relative} is host-applied agent configuration: a delegated coder must not change it. "
            "Leave it untouched and report it in your final output."
        )
