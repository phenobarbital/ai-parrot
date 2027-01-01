"""Read project notes from a standing directory."""

from pathlib import Path
import re

from .models import NOTE_ID_PATTERN, StandingNote, StandingNoteError, parse_note


class StandingStore:
    """Read-only view of `<root>/notes/*.md`. Sync file I/O; never writes a note."""

    def __init__(self, root: Path) -> None:
        """`root` is the standing directory, e.g. `<repo>/sdd/standing`."""
        self._root: Path = Path(root)

    @property
    def notes_dir(self) -> Path:
        """Return the notes directory."""
        return self._root / "notes"

    @property
    def index_path(self) -> Path:
        """Return the generated index path."""
        return self._root / "INDEX.md"

    def _parse_file(self, path: Path) -> tuple[StandingNote | None, StandingNoteError | None]:
        """Read and validate one note file, checking that its stem equals the note id.

        Args:
            path: The note file to read.

        Returns:
            A tuple of (note, None) for a valid note, or (None, error) for a file that cannot be
            read, parsed or validated.
        """
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return None, StandingNoteError(f"unreadable note: {exc}", path=str(path))
        try:
            note = parse_note(text, path=str(path))
        except StandingNoteError as exc:
            return None, exc
        if note.id != path.stem:
            return None, StandingNoteError(f"file name must match the note id {note.id!r}", path=str(path))
        return note, None

    def load(self) -> tuple[list[StandingNote], list[StandingNoteError]]:
        """Every note under `notes_dir`, sorted by id, plus the files that failed to parse.
        A missing directory yields two empty lists, while any other non-directory at that path is an
        error, so it is never mistaken for an empty store. The file stem must equal the note id."""
        if not self.notes_dir.is_dir():
            if self.notes_dir.exists() or self.notes_dir.is_symlink():
                return [], [StandingNoteError("notes path is not a directory", path=str(self.notes_dir))]
            return [], []
        notes: list[StandingNote] = []
        errors: list[StandingNoteError] = []
        for path in sorted(self.notes_dir.glob("*.md")):
            if not path.is_file():
                continue
            note, error = self._parse_file(path)
            if note is not None:
                notes.append(note)
            elif error is not None:
                errors.append(error)
        notes.sort(key=lambda item: item.id)
        return notes, errors

    def notes(self) -> list[StandingNote]:
        """Active, valid notes sorted by (kind, id). Invalid files are left to `lint`."""
        valid, _ = self.load()
        active = [note for note in valid if note.status == "active"]
        return sorted(active, key=lambda item: (item.kind, item.id))

    def read(self, note_id: str) -> StandingNote | None:
        """One note by id, or None. `note_id` is checked against NOTE_ID_PATTERN before any
        path is built, so it cannot traverse out of `notes_dir`."""
        if not re.fullmatch(NOTE_ID_PATTERN, note_id):
            return None
        path = self.notes_dir / f"{note_id}.md"
        if not path.is_file():
            return None
        note, _ = self._parse_file(path)
        return note
