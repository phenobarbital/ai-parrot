"""Validate standing note metadata and body."""

from datetime import date
import re
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

NOTE_ID_PATTERN: str = r"^[a-z][a-z0-9-]{0,63}$"
MAX_RULE_CHARS: int = 160
_SOURCE_PATTERN: re.Pattern[str] = re.compile(
    r"human|reflect|promoted:[A-Za-z0-9][A-Za-z0-9._-]*"
    r"|pack:[A-Za-z0-9][A-Za-z0-9._-]*@[A-Za-z0-9][A-Za-z0-9._-]*"
    r"|adr:[A-Za-z0-9][A-Za-z0-9._-]*"
)
_FENCE: str = "---"


class StandingNote(BaseModel):
    """One standing note. `extra="forbid"`; `id` matches NOTE_ID_PATTERN; `rule` is a single
    line of at most MAX_RULE_CHARS characters. Fields as in §2 Data Models."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=NOTE_ID_PATTERN)
    rule: str = Field(max_length=MAX_RULE_CHARS)
    kind: Literal["rule", "preference", "pitfall", "pointer"] = "rule"
    section: str | None = None
    applies_to: list[str] = []
    status: Literal["active", "retired"] = "active"
    source: str = "human"  # human | reflect | promoted:<id> | pack:<name>@<version> | adr:<id>
    approved_by: str | None = None
    created: date | None = None
    probe: str | None = None
    overrides: str | None = None
    body: str = ""

    @field_validator("rule")
    @classmethod
    def _rule_is_one_line(cls, value: str) -> str:
        """Reject a rule that spans more than one line.

        Args:
            value: The rule text as parsed.

        Returns:
            The unchanged rule text.

        Raises:
            ValueError: The rule contains a line break.
        """
        if "\n" in value or "\r" in value:
            raise ValueError("rule must be a single line")
        return value

    @field_validator("source")
    @classmethod
    def _source_is_known_form(cls, value: str) -> str:
        """Accept only the source forms listed in the spec.

        Args:
            value: The source string as parsed.

        Returns:
            The unchanged source string.

        Raises:
            ValueError: The source is not human, reflect, promoted:<id>, pack:<name>@<version>
                or adr:<id>.
        """
        if not _SOURCE_PATTERN.fullmatch(value):
            raise ValueError("source must be human, reflect, promoted:<id>, pack:<name>@<version> or adr:<id>")
        return value


class StandingNoteError(ValueError):
    """A note file that cannot be parsed or validated. Carries the path."""

    def __init__(self, message: str, *, path: str = "") -> None:
        """Store the message and the file path it refers to.

        Args:
            message: Human-readable failure description.
            path: The note file path, or empty when the input had no path.
        """
        self.path: str = path
        super().__init__(f"{path}: {message}" if path else message)


def _split_frontmatter(text: str, *, path: str) -> tuple[str, str]:
    """Split a note into its raw frontmatter text and its body.

    Args:
        text: The whole note file content.
        path: Path used in error messages.

    Returns:
        A tuple of (frontmatter YAML text, Markdown body).

    Raises:
        StandingNoteError: The note does not open with a closed `---` frontmatter block.
    """
    lines = text.split("\n")
    if not lines or lines[0].strip() != _FENCE:
        raise StandingNoteError("no YAML frontmatter block at the start of the file", path=path)
    for idx in range(1, len(lines)):
        if lines[idx].strip() == _FENCE:
            frontmatter = "\n".join(lines[1:idx])
            body = "\n".join(lines[idx + 1 :]).lstrip("\n")
            return frontmatter, body
    raise StandingNoteError("frontmatter block is not closed", path=path)


def parse_note(text: str, *, path: str = "") -> StandingNote:
    """Parse a markdown note: a YAML frontmatter block (`yaml.safe_load`) and a body.

    Raises:
        StandingNoteError: no frontmatter, frontmatter that is not a mapping, or a field that
            fails validation. Untrusted input: never evaluates anything but safe YAML.
    """
    frontmatter, body = _split_frontmatter(text, path=path)
    try:
        meta = yaml.safe_load(frontmatter)
    except Exception as exc:  # PyYAML constructors also leak ValueError, AttributeError and IndexError
        raise StandingNoteError(f"invalid or unsafe YAML frontmatter: {exc}", path=path) from exc
    if not isinstance(meta, dict):
        raise StandingNoteError("frontmatter must be a YAML mapping", path=path)
    if "body" in meta:
        raise StandingNoteError(
            "`body` is not a frontmatter field; the Markdown after the block is the body", path=path
        )
    try:
        return StandingNote.model_validate({**meta, "body": body})
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in err['loc']) or 'note'}: {err['msg']}" for err in exc.errors()
        )
        raise StandingNoteError(f"invalid note fields: {details}", path=path) from exc
