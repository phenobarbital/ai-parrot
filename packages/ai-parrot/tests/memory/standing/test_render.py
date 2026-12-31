"""Contract tests for render index sorted and stable."""

from parrot.memory.standing.models import StandingNote
from parrot.memory.standing.render import INDEX_HEADER, estimate_index_tokens, render_index


def _note(note_id: str, kind: str = "rule", source: str = "human", status: str = "active") -> StandingNote:
    """Build an isolated standing note fixture.

    Args:
        note_id: The note identifier.
        kind: The note kind.
        source: The provenance string.
        status: Either active or retired.

    Returns:
        A validated StandingNote with a one-line rule derived from its id.
    """
    return StandingNote(id=note_id, rule=f"Rule for {note_id}.", kind=kind, source=source, status=status)


def test_render_index_sorted_and_stable() -> None:
    """Render index sorted and stable."""
    notes = [
        _note("zeta", kind="pitfall"),
        _note("alpha", kind="rule"),
        _note("beta", kind="pitfall"),
        _note("gamma", kind="preference"),
    ]
    expected = (
        f"{INDEX_HEADER}\n"
        "- [beta] Rule for beta.\n"
        "- [zeta] Rule for zeta.\n"
        "- [gamma] Rule for gamma.\n"
        "- [alpha] Rule for alpha.\n"
    )
    first = render_index(notes)
    second = render_index(notes)
    assert first == second
    assert first == expected
    # Input order must not change the output, byte for byte.
    assert render_index(list(reversed(notes))) == expected
    assert render_index([notes[2], notes[0], notes[3], notes[1]]) == expected
    assert estimate_index_tokens(first) == len(first) // 4


def test_render_index_skips_retired_and_pack_notes() -> None:
    """Render index skips retired and pack notes."""
    notes = [
        _note("keep-me"),
        _note("retired-one", status="retired"),
        _note("pack-owned", source="pack:core@1.0"),
    ]
    text = render_index(notes)
    assert "[keep-me]" in text
    assert "[retired-one]" not in text
    assert "[pack-owned]" not in text
    assert text == f"{INDEX_HEADER}\n- [keep-me] Rule for keep-me.\n"


def test_render_index_empty_set_is_header_and_newline() -> None:
    """An empty active set renders as the header plus a newline."""
    assert render_index([]) == f"{INDEX_HEADER}\n"
    assert render_index([_note("gone", status="retired")]) == f"{INDEX_HEADER}\n"


def test_estimate_index_tokens_uses_integer_division() -> None:
    """The estimate is len(text) // 4 with no tokenizer dependency."""
    assert estimate_index_tokens("") == 0
    assert estimate_index_tokens("abc") == 0
    assert estimate_index_tokens("abcd") == 1
    assert estimate_index_tokens("abcdefghi") == 2
