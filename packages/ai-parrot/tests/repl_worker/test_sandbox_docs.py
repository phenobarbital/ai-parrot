"""Content checks for the REPL worker sandbox docs amended by FEAT-1060 and FEAT-1065.

``wiki/tools/repl-worker-sandbox.md`` (the "What this is not" note, §7.4, §7.10) and AC4 of the FEAT-1046
spec must describe the shipped behaviour: Landlock isolation of agent-scope workers, and retirement of a
worker that ran user code (issue:3c894c96d7d1). Pure text checks: this module imports no ``parrot`` code.
"""

from __future__ import annotations

from pathlib import Path

import pytest

WIKI_PAGE = Path("wiki") / "tools" / "repl-worker-sandbox.md"
FEAT_1046_SPEC = Path("sdd") / "specs" / "repl-worker-pool-lifecycle-redesign.spec.md"
SECTION_7_4 = "### 7.4 Identity requirements (stage B)"
SECTION_7_10 = "### 7.10 Before enabling stage B"
NOTE_START = "> **What this is not.**"


def _repo_root() -> Path:
    """Return the first parent of this file that holds a ``wiki`` directory with the sandbox page.

    Returns:
        The repository root (the main checkout or a worktree).
    """
    for parent in Path(__file__).resolve().parents:
        if (parent / "wiki").is_dir() and (parent / WIKI_PAGE).is_file():
            return parent
    pytest.fail(f"no parent of {__file__} contains {WIKI_PAGE}")


def _section(text: str, heading: str) -> str:
    """Return the body of one section, up to the next level 1-3 heading.

    Args:
        text: The whole markdown page.
        heading: The exact heading line, e.g. ``SECTION_7_10``.

    Returns:
        The lines between ``heading`` and the next ``#``, ``##`` or ``###`` heading.
    """
    lines = text.splitlines()
    assert heading in lines, f"heading not found in {WIKI_PAGE}: {heading!r}"
    body: list[str] = []
    for line in lines[lines.index(heading) + 1 :]:
        if line.startswith(("# ", "## ", "### ")):
            break
        body.append(line)
    return "\n".join(body)


@pytest.fixture(scope="module")
def wiki_text() -> str:
    """Return the sandbox wiki page."""
    return (_repo_root() / WIKI_PAGE).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def ac4_line() -> str:
    """Return the single AC4 line of the FEAT-1046 spec."""
    text = (_repo_root() / FEAT_1046_SPEC).read_text(encoding="utf-8")
    matches = [line for line in text.splitlines() if line.startswith("- [ ] AC4.")]
    assert len(matches) == 1, f"expected one AC4 line in {FEAT_1046_SPEC}, found {len(matches)}"
    return matches[0]


def _note(text: str) -> str:
    """Return the "What this is not" blockquote as one line, without its ``>`` prefixes.

    Args:
        text: The whole markdown page.

    Returns:
        The quoted lines from ``NOTE_START`` to the first unquoted line, joined by spaces.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(NOTE_START)]
    assert len(starts) == 1, f"expected one 'What this is not' note in {WIKI_PAGE}, found {len(starts)}"
    quoted: list[str] = []
    for line in lines[starts[0] :]:
        if not line.startswith(">"):
            break
        quoted.append(line.lstrip(">").strip())
    return " ".join(quoted)


def test_note_separates_agent_and_turn_scope(wiki_text: str) -> None:
    """The "What this is not" note says agent scope is confined by Landlock and turn scope is not."""
    note = _note(wiki_text)
    for phrase in ("Landlock", "agent-scope", "turn-scope", "host's file permissions"):
        assert phrase in note
    assert "network, and filesystem" not in note


def test_section_7_10_names_landlock(wiki_text: str) -> None:
    """§7.10 describes Landlock isolation and cites the code-gate issue."""
    body = " ".join(_section(wiki_text, SECTION_7_10).split())
    for phrase in ("Landlock", "issue:ebb0fe50bccb", "/dev/shm", "96 random bits"):
        assert phrase in body


def test_section_7_10_drops_the_old_bullets(wiki_text: str) -> None:
    """§7.10 no longer says separation is unenforced, and the warm-reuse bullet left it."""
    body = " ".join(_section(wiki_text, SECTION_7_10).split())
    assert "not enforced by the operating system" not in body
    assert "warm reuse" not in body


def test_section_7_4_retires_after_code_by_design(wiki_text: str) -> None:
    """§7.4 says a worker that ran code is retired, by design, and holds the warm-reuse statement."""
    body = " ".join(_section(wiki_text, SECTION_7_4).split())
    for phrase in ("ran code", "by design", "warm reuse"):
        assert phrase in body


def test_ac4_retires_a_worker_that_ran_code(ac4_line: str) -> None:
    """FEAT-1046 AC4 limits PID reuse to turns that ran no user code and keeps its other clauses."""
    for phrase in ("ran no user code", "retires its worker", "issue:3c894c96d7d1"):
        assert phrase in ac4_line
    assert "safe same-identity session" not in ac4_line
    for clause in (
        "Sums match current authorization",
        "never interleave",
        "cannot see variables, files or frames",
        "Revocation kills the child",
    ):
        assert clause in ac4_line


def test_section_7_10_states_the_feat_1065_rules(wiki_text: str) -> None:
    """§7.10 states the FEAT-1065 grants, app-root refusal and thread rules without a known limit."""
    body = " ".join(_section(wiki_text, SECTION_7_10).split())
    for phrase in (
        ".pth",
        "PYTHONPATH",
        "BASE_DIR",
        "/usr/src/app",
        "LANDLOCK_RESTRICT_SELF_TSYNC",
        "ABI 8",
        "NATIVE_THREAD_CAPS",
        "turn scope",
    ):
        assert phrase in body
    assert "Known limit" not in body
