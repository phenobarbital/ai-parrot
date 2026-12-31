"""Contract tests for render orders sections and notes."""

from parrot.memory.standing import StandingNote
from parrot.sdd.conventions.packs import PackDetect, RulePack
from parrot.sdd.conventions.detect import StackProfile
from parrot.sdd.conventions.render import (
    MAX_CONVENTIONS_BYTES,
    ConventionsTooLarge,
    render_conventions,
)


def _note(note_id: str, rule: str, **fields: object) -> StandingNote:
    """Build a project note with an isolated id and rule text."""
    return StandingNote(id=note_id, rule=rule, **fields)


def _pack(name: str, title: str, notes: list[StandingNote], params: dict[str, str] | None = None) -> RulePack:
    """Build a minimal valid pack around the given notes."""
    return RulePack(
        name=name,
        version=1,
        title=title,
        detect=PackDetect(signals=["python"]),
        applies_to=["**/*.py"],
        params=params or {},
        notes=notes,
    )


def _profile(params: dict[str, str] | None = None) -> StackProfile:
    """Build an isolated stack profile."""
    return StackProfile(signals=["python"], params=params or {})


def test_render_orders_sections_and_notes() -> None:
    """Render orders sections and notes."""
    project = [
        _note("zulu-rule", "Zulu rule", section="Zulu"),
        _note("alpha-rule", "Alpha rule", section="Alpha"),
        _note("alpha-pref", "Alpha pref", section="Alpha", kind="preference"),
        _note("beta-rule", "Beta rule", section="Beta"),
    ]
    packs = [
        _pack("zz-pack", "Zed pack", [_note("zz-note", "Zed note")]),
        _pack("aa-pack", "Aye pack", [_note("aa-note", "Aye note")]),
    ]
    text = render_conventions(project, packs, _profile())
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == ["## Alpha", "## Beta", "## Zulu", "## Aye pack", "## Zed pack"]
    alpha = text.index("## Alpha")
    assert text.index("- Alpha pref") < text.index("- Alpha rule")  # sorted by (kind, id): preference first
    assert alpha < text.index("## Beta")


def test_render_marker_only_when_all_notes_scoped() -> None:
    """Render marker only when all notes scoped."""
    project = [
        _note("scoped-a", "Scoped a", section="Scoped", applies_to=["**/*.pyx"]),
        _note("scoped-b", "Scoped b", section="Scoped", applies_to=["**/*.pxd", "**/*.pyx"]),
        _note("mixed-a", "Mixed a", section="Mixed", applies_to=["**/*.pyx"]),
        _note("mixed-b", "Mixed b", section="Mixed"),
    ]
    text = render_conventions(project, [], _profile())
    lines = text.splitlines()
    marker = '<!-- standing:section applies_to="**/*.pxd,**/*.pyx" -->'
    assert lines[lines.index("## Scoped") - 1] == marker
    assert lines.count(marker) == 1
    assert lines[lines.index("## Mixed") - 1] != marker
    assert "standing:section" not in lines[lines.index("## Mixed") - 1]


def test_render_overrides_drop_pack_note() -> None:
    """Render overrides drop pack note."""
    pack = _pack("py", "Python", [_note("py-line", "Pack line"), _note("py-keep", "Kept line")])
    project = [_note("local-line", "Local line", section="Local", overrides="py-line")]
    text = render_conventions(project, [pack], _profile())
    assert "Pack line" not in text
    assert "Kept line" in text
    assert "Local line" in text

    retired = [_note("local-line", "Local line", section="Local", overrides="py-line", status="retired")]
    kept = render_conventions(retired, [pack], _profile())
    assert "Pack line" in kept
    assert "## Local" not in kept


def test_render_substitutes_params() -> None:
    """Render substitutes params."""
    pack = _pack(
        "py",
        "Python",
        [_note("py-width", "Wrap at $line_length columns", body="Format with ${tool}.")],
        params={"line_length": "80", "tool": "black"},
    )
    text = render_conventions([], [pack], _profile({"line_length": "120"}))
    assert "Wrap at 120 columns" in text
    assert "Format with black." in text
    assert "$line_length" not in text


def test_render_empty_is_empty_string() -> None:
    """Render empty is empty string."""
    assert render_conventions([], [], _profile()) == ""
    retired = [_note("gone", "Gone rule", status="retired")]
    assert render_conventions(retired, [], _profile()) == ""
    blank = [_note("blank", "   ")]
    assert render_conventions(blank, [], _profile()) == ""


def _sized_render(pad: int) -> str:
    """Render a single project note whose body adds exactly `pad` characters on one line."""
    body = "x" * pad
    return render_conventions([_note("big-note", "Big rule", section="Big", body=body)], [], _profile())


def _base_size() -> int:
    """Return the UTF-8 size of a render with an empty body."""
    return len(render_conventions([_note("big-note", "Big rule", section="Big")], [], _profile()).encode("utf-8"))


def test_render_too_large_raises() -> None:
    """Render too large raises."""
    # One body line adds a two-space indent, the body bytes and one newline.
    pad = MAX_CONVENTIONS_BYTES - _base_size() - 3
    exact = _sized_render(pad)
    assert len(exact.encode("utf-8")) == MAX_CONVENTIONS_BYTES
    try:
        _sized_render(pad + 1)
    except ConventionsTooLarge as error:
        assert error.size == MAX_CONVENTIONS_BYTES + 1
    else:
        raise AssertionError("expected ConventionsTooLarge for a 8,001-byte render")


def test_render_too_large_counts_utf8_bytes() -> None:
    """Multibyte text is counted in bytes, so a code-point count under the limit still refuses."""
    base = _base_size()
    # Each "é" is two bytes but one code point: 4,000 of them make 8,000 bytes plus the frame.
    room = MAX_CONVENTIONS_BYTES + 1 - base - 3
    pairs = room // 2
    body = "é" * pairs + ("x" * (room - 2 * pairs))
    project = [_note("big-note", "Big rule", section="Big", body=body)]
    assert len(body) < MAX_CONVENTIONS_BYTES
    try:
        render_conventions(project, [], _profile())
    except ConventionsTooLarge as error:
        assert error.size > MAX_CONVENTIONS_BYTES
    else:
        raise AssertionError("expected ConventionsTooLarge for multibyte overage")


def test_pack_escaped_dollars() -> None:
    """Pack escaped dollars."""
    pack = _pack(
        "svelte",
        "Svelte",
        [
            _note(
                "svelte-runes",
                "Use $$state, $$derived, $$props, $$effect, $$lib, $$app at $line_length columns",
                body="Runes: $$state and $$derived; aliases: $$lib and $$app; width ${line_length}.",
            )
        ],
        params={"line_length": "80"},
    )
    project = [_note("price", "Costs $5 and $$not-escaped", section="Price")]
    text = render_conventions(project, [pack], _profile({"line_length": "120"}))
    assert "Use $state, $derived, $props, $effect, $lib, $app at 120 columns" in text
    assert "  Runes: $state and $derived; aliases: $lib and $app; width 120." in text
    assert "$$" not in text.split("## Svelte", 1)[1]
    assert "Costs $5 and $$not-escaped" in text


def test_render_is_deterministic_and_order_independent() -> None:
    """Identical inputs give byte-identical output regardless of input order."""
    project = [_note("a-rule", "A rule", section="A"), _note("b-rule", "B rule", section="B")]
    packs = [_pack("p1", "One", [_note("p1-n", "P1")]), _pack("p2", "Two", [_note("p2-n", "P2")])]
    first = render_conventions(project, packs, _profile())
    again = render_conventions(list(reversed(project)), list(reversed(packs)), _profile())
    assert first == again
    assert first.encode("utf-8") == render_conventions(project, packs, _profile()).encode("utf-8")
