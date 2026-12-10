"""Body parity between `.claude/commands/<name>.md` and its `.agent/workflows/<name>.md` twin (FEAT-545).

The two may differ ONLY by their leading YAML frontmatter blocks — each side
carries its own host-specific metadata (the command pins a `model:`, the twin
carries a workflow `description:`) — and by exactly
ONE documented per-command host substitution (sdd-task selects the Google
worker and documents its network-policy fallback). Rather than dropping whatever
is in the tolerated block (which would hide unrelated drift appended to it), this test applies
the specific expected substitution to the original and asserts the result
is byte-identical to the twin — any other difference, anywhere, still fails.
Pattern: packages/ai-parrot/tests/flows/dev_loop/test_subagent_parity.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TWINNED = ("sdd-brainstorm", "sdd-next", "sdd-proposal", "sdd-spec", "sdd-status", "sdd-task")

# name -> (exact original substring, exact twin substring). Each pair must
# appear exactly once in its respective file today; see TASK-3098's
# Completion Note for how these were re-verified against a stale assumption.
# A twinned command with no entry here must match its twin byte-for-byte
# (modulo frontmatter). TASK-4089 unified the workflow pointers; FEAT-991 adds
# the Google launch hint and explicit fallback only to the Antigravity sdd-task twin.
_SUBSTITUTIONS: dict[str, tuple[str, str]] = {
    "sdd-task": (
        "  # or, unattended:  parrot sdd launch worker FEAT-<NNN> --tmux --detach",
        "  # or, unattended:  parrot sdd launch worker FEAT-<NNN> --host google --tmux --detach\n"
        "  # refused for network domain restrictions? run it without --host google (Claude worker, enforces them)",
    ),
}


def _strip_frontmatter(text: str) -> str:
    """Drop a leading ``---`` … ``---`` YAML block, if present."""
    if not text.startswith("---\n"):
        return text
    end = text.find("\n---\n", 4)
    return text if end == -1 else text[end + len("\n---\n") :].lstrip("\n")


def _apply_expected_substitution(name: str, original_text: str) -> str:
    """Apply the ONE documented twin-only substitution for `name`, if it has one.

    Asserts the substitution anchor is present exactly once, so a future
    edit that changes or removes that line causes this test to fail loudly
    (pointing at the stale anchor) rather than silently pass. A command with
    no entry in `_SUBSTITUTIONS` is required to match its twin exactly.
    """
    if name not in _SUBSTITUTIONS:
        return original_text
    original_line, twin_line = _SUBSTITUTIONS[name]
    count = original_text.count(original_line)
    assert count == 1, (
        f"{name}: expected exactly one occurrence of the tolerated-delta anchor "
        f"{original_line!r} in .claude/commands/{name}.md, found {count}"
    )
    return original_text.replace(original_line, twin_line)


@pytest.mark.parametrize("name", _TWINNED)
def test_command_twin_parity(name: str) -> None:
    """`.agent/workflows/<name>.md` body == `.claude/commands/<name>.md` body,
    modulo each side's own frontmatter and the one documented substitution."""
    original = _REPO_ROOT / ".claude" / "commands" / f"{name}.md"
    twin = _REPO_ROOT / ".agent" / "workflows" / f"{name}.md"
    if not original.is_file() or not twin.is_file():
        pytest.skip(f"{name}: command or twin missing at this checkout")
    original_text = original.read_text(encoding="utf-8")
    got = _strip_frontmatter(twin.read_text(encoding="utf-8")).strip()
    want = _strip_frontmatter(_apply_expected_substitution(name, original_text)).strip()
    assert got == want, f"{name}.md drifted between .claude/commands/ and .agent/workflows/"
