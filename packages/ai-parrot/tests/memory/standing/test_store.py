"""Contract tests for parse note valid."""

from pathlib import Path

import pytest
from parrot.memory.standing.models import StandingNote, StandingNoteError, parse_note
from parrot.memory.standing.store import StandingStore

VALID_NOTE = """---
id: use-pytest
rule: Run pytest through the project venv.
kind: rule
section: testing
applies_to:
  - "packages/**/*.py"
status: active
source: human
created: 2026-01-15
---
Body text stays as written.

- A second line.
"""


@pytest.fixture
def standing_root(tmp_path: Path) -> Path:
    """A standing directory under tmp_path holding one valid and several invalid notes."""
    root = tmp_path / "standing"
    notes = root / "notes"
    notes.mkdir(parents=True)
    (notes / "use-pytest.md").write_text(VALID_NOTE, encoding="utf-8")
    (notes / "Bad_ID.md").write_text(VALID_NOTE.replace("use-pytest", "Bad_ID"), encoding="utf-8")
    (notes / "mismatch.md").write_text(VALID_NOTE, encoding="utf-8")
    (notes / "retired-one.md").write_text(
        VALID_NOTE.replace("use-pytest", "retired-one").replace("status: active", "status: retired"),
        encoding="utf-8",
    )
    return root


def test_parse_note_valid(tmp_path: Path) -> None:
    """Parse note valid."""
    note = parse_note(VALID_NOTE, path="use-pytest.md")
    assert isinstance(note, StandingNote)
    assert note.id == "use-pytest"
    assert note.rule == "Run pytest through the project venv."
    assert note.kind == "rule"
    assert note.section == "testing"
    assert note.applies_to == ["packages/**/*.py"]
    assert note.body == "Body text stays as written.\n\n- A second line.\n"


def test_parse_note_rejects_bad_id_long_rule_and_extra_key(tmp_path: Path) -> None:
    """Parse note rejects bad id long rule and extra key."""
    bad_id = VALID_NOTE.replace("id: use-pytest", "id: Bad_ID")
    long_rule = VALID_NOTE.replace("Run pytest through the project venv.", "x" * 161)
    extra_key = VALID_NOTE.replace("status: active", "status: active\nunknown_field: 1")
    multiline_rule = VALID_NOTE.replace("rule: Run pytest through the project venv.", 'rule: "one\\ntwo"')
    bad_source = VALID_NOTE.replace("source: human", "source: whatever")
    for text in (bad_id, long_rule, extra_key, multiline_rule, bad_source):
        with pytest.raises(StandingNoteError):
            parse_note(text, path="case.md")


def test_parse_note_rejects_unsafe_yaml(tmp_path: Path) -> None:
    """Parse note rejects unsafe yaml."""
    marker = tmp_path / "executed.txt"
    unsafe = "---\n" f"id: use-pytest\nrule: !!python/object/apply:os.system ['touch {marker}']\n" "---\nbody\n"
    with pytest.raises(StandingNoteError):
        parse_note(unsafe, path="unsafe.md")
    assert not marker.exists()


@pytest.mark.parametrize("value", ["2026-02-30", "!!timestamp nope", "!!int ''"])
def test_parse_note_reports_malformed_yaml_values(value: str) -> None:
    """Values that make PyYAML raise outside its own error type are still note errors."""
    text = f"---\nid: use-pytest\nrule: Use pytest.\ncreated: {value}\n---\nbody\n"
    with pytest.raises(StandingNoteError):
        parse_note(text, path="use-pytest.md")


def test_store_notes_path_that_is_a_file_is_an_error(tmp_path: Path) -> None:
    """A file where the notes directory belongs is reported, not read as an empty store."""
    store = StandingStore(tmp_path)
    store.notes_dir.parent.mkdir(parents=True, exist_ok=True)
    store.notes_dir.write_text("not a directory", encoding="utf-8")
    notes, errors = store.load()
    assert notes == []
    assert len(errors) == 1


def test_store_load_separates_valid_and_invalid(standing_root: Path) -> None:
    """Store load separates valid and invalid."""
    store = StandingStore(standing_root)
    notes, errors = store.load()
    assert [note.id for note in notes] == ["retired-one", "use-pytest"]
    assert len(errors) == 2
    messages = " ".join(str(err) for err in errors)
    assert "Bad_ID.md" in messages
    assert "mismatch.md" in messages
    assert all(err.path for err in errors)
    assert [note.id for note in store.notes()] == ["use-pytest"]


def test_store_read_rejects_traversal_id(tmp_path: Path, standing_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Store read rejects traversal id."""
    outside = standing_root.parent / "x.md"
    outside.write_text(VALID_NOTE, encoding="utf-8")
    opened: list[Path] = []
    original_read_text = Path.read_text

    def tracking_read_text(self: Path, *args: object, **kwargs: object) -> str:
        opened.append(self)
        return original_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", tracking_read_text)
    store = StandingStore(standing_root)
    assert store.read("../x") is None
    assert store.read("use-pytest/../../x") is None
    assert opened == []
    assert store.read("use-pytest") is not None


def test_store_missing_directory_is_empty(tmp_path: Path) -> None:
    """Store missing directory is empty."""
    store = StandingStore(tmp_path / "does-not-exist")
    assert store.load() == ([], [])
    assert store.notes() == []
    assert store.read("use-pytest") is None
