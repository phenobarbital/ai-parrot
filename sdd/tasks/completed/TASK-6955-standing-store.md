# TASK-6955: Parse standing notes and read the store

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M1 · Standing models and store. Safe YAML and closed metadata prevent executable tags and silently ignored fields.

Independent work on packages/ai-parrot/src/parrot/memory/standing/models.py using the approved M1 contract.

## Scope

**Ladder**: R7 · reuses `yaml` (PyYAML) — `packages/ai-parrot/pyproject.toml:58`; `_strip_frontmatter` shape — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:31`. Nothing reads a note: Does NOT Exist `parrot.memory.standing` (query: `ls packages/ai-parrot/src/parrot/memory`) · est. ~150 LOC

- Validate standing note metadata and body.
- Read project notes from a standing directory.
- Contract tests for parse note valid.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/standing/models.py` | CREATE | Validate standing note metadata and body |
| `packages/ai-parrot/src/parrot/memory/standing/store.py` | CREATE | Read project notes from a standing directory |
| `packages/ai-parrot/tests/memory/standing/test_store.py` | CREATE | Contract tests for parse note valid |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from datetime import date
from typing import Literal
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pathlib import Path
import re
from .models import NOTE_ID_PATTERN, StandingNote, StandingNoteError, parse_note
import pytest
from parrot.memory.standing.models import StandingNote, StandingNoteError, parse_note
from parrot.memory.standing.store import StandingStore
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/conventions.py:31` · `_strip_frontmatter` · `def _strip_frontmatter(text: str) -> str:`

### Does NOT Exist

- No standing package or mapping parser exists. _strip_frontmatter discards metadata. Proposal writes belong to Spec 2.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/standing/models.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/memory/standing/store.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/memory/standing/test_store.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#_strip_frontmatter"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Parse only a fenced YAML mapping with safe_load and preserve the Markdown body so unsafe tags and bad fields yield path-bearing StandingNoteError.
2. Implement notes_dir and index_path as properties of root. Separate file errors, including stem mismatches and unreadable notes, from valid notes so lint sees every failure.
3. Test active ordering, missing directories and invalid ids before any open. Use the module imports directly until the lint task assembles the package exports.
4. Use the implicit namespace while creating the leaf modules. The M3 task creates the declared __init__.py when all six exports exist.

### `packages/ai-parrot/src/parrot/memory/standing/models.py` (CREATE)

```python
"""Validate standing note metadata and body."""

from datetime import date
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


NOTE_ID_PATTERN: str = r"^[a-z][a-z0-9-]{0,63}$"
MAX_RULE_CHARS: int = 160

class StandingNote(BaseModel):
    """One validated standing note."""
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=NOTE_ID_PATTERN)                    # ^[a-z][a-z0-9-]{0,63}$
    rule: str = Field(max_length=MAX_RULE_CHARS)                  # one line, at most 160 characters
    kind: Literal["rule", "preference", "pitfall", "pointer"] = "rule"
    section: str | None = None
    applies_to: list[str] = []
    status: Literal["active", "retired"] = "active"
    source: str = "human"      # human | reflect | promoted:<id> | pack:<name>@<version> | adr:<id>
    approved_by: str | None = None
    created: date | None = None
    probe: str | None = None
    overrides: str | None = None
    body: str = ""
    # FILL IN: reject line breaks and invalid sources per §2.


class StandingNoteError(ValueError):
    """A note file that cannot be parsed or validated. Carries the path."""

def parse_note(text: str, *, path: str = "") -> StandingNote:
    """Parse a markdown note: a YAML frontmatter block (`yaml.safe_load`) and a body.

    Raises:
        StandingNoteError: no frontmatter, frontmatter that is not a mapping, or a field that
            fails validation. Untrusted input: never evaluates anything but safe YAML.
    """
    # FILL IN: preserve body text, reject malformed metadata and report path-bound failures (AC1).
```

**Why** — Safe YAML and closed metadata prevent executable tags and silently ignored fields.

### `packages/ai-parrot/src/parrot/memory/standing/store.py` (CREATE)

```python
"""Read project notes from a standing directory."""

from pathlib import Path
import re

from .models import NOTE_ID_PATTERN, StandingNote, StandingNoteError, parse_note


class StandingStore:
    """Read-only view of `<root>/notes/*.md`. Sync file I/O; never writes a note."""

    def __init__(self, root: Path) -> None:
        """`root` is the standing directory, e.g. `<repo>/sdd/standing`."""

    @property
    def notes_dir(self) -> Path:
        """Return the notes directory."""
    @property
    def index_path(self) -> Path:
        """Return the generated index path."""

    def load(self) -> tuple[list[StandingNote], list[StandingNoteError]]:
        """Every note under `notes_dir`, sorted by id, plus the files that failed to parse.
        A missing directory yields two empty lists. The file stem must equal the note id."""

    def notes(self) -> list[StandingNote]:
        """Active, valid notes sorted by (kind, id). Invalid files are left to `lint`."""

    def read(self, note_id: str) -> StandingNote | None:
        """One note by id, or None. `note_id` is checked against NOTE_ID_PATTERN before any
        path is built, so it cannot traverse out of `notes_dir`."""
        # FILL IN: validate before opening and enforce the filename/id invariant (AC2).
```

**Why** — Checking the id before path construction keeps reads inside the note directory.

### `packages/ai-parrot/tests/memory/standing/test_store.py` (CREATE)

```python
"""Contract tests for parse note valid."""

from pathlib import Path

import pytest
from parrot.memory.standing.models import StandingNote, StandingNoteError, parse_note
from parrot.memory.standing.store import StandingStore


# FILL IN: local standing_root fixture under tmp_path with valid and invalid Markdown files.

def test_parse_note_valid(tmp_path: Path) -> None:
    """Parse note valid."""
    # FILL IN: frontmatter and body become a `StandingNote`


def test_parse_note_rejects_bad_id_long_rule_and_extra_key(tmp_path: Path) -> None:
    """Parse note rejects bad id long rule and extra key."""
    # FILL IN: each raises `StandingNoteError`


def test_parse_note_rejects_unsafe_yaml(tmp_path: Path) -> None:
    """Parse note rejects unsafe yaml."""
    # FILL IN: a `!!python/object` tag does not execute and raises


def test_store_load_separates_valid_and_invalid(tmp_path: Path) -> None:
    """Store load separates valid and invalid."""
    # FILL IN: bad files are returned as errors, good ones as notes


def test_store_read_rejects_traversal_id(tmp_path: Path) -> None:
    """Store read rejects traversal id."""
    # FILL IN: `read("../x")` returns None and opens no file


def test_store_missing_directory_is_empty(tmp_path: Path) -> None:
    """Store missing directory is empty."""
    # FILL IN: no directory, no error
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `models.py` — Validate standing note metadata and body. Follow M1 and the criteria below.
- [ ] `store.py` — Read project notes from a standing directory. Follow M1 and the criteria below.
- [ ] `test_store.py` — Contract tests for parse note valid. Follow M1 and the criteria below.

## Acceptance Criteria

Covers: AC1, AC2

- [ ] A note file with valid frontmatter loads as a `StandingNote`; a file with an invalid id, a rule longer than 160 characters, an unknown key or unsafe YAML is reported as an error and never loaded.
- [ ] `StandingStore.read` returns None for an id that does not match the id pattern, without opening a file.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/standing/test_store.py -q`

## Test Specification

- `test_parse_note_valid` — frontmatter and body become a `StandingNote`
- `test_parse_note_rejects_bad_id_long_rule_and_extra_key` — each raises `StandingNoteError`
- `test_parse_note_rejects_unsafe_yaml` — a `!!python/object` tag does not execute and raises
- `test_store_load_separates_valid_and_invalid` — bad files are returned as errors, good ones as notes
- `test_store_read_rejects_traversal_id` — `read("../x")` returns None and opens no file
- `test_store_missing_directory_is_empty` — no directory, no error

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6955
- Feature: memory-design-standing
- Implementation SHA: 563c76a4a973fae5fe443ce65947b9b078fe8ddc
- Closed at (UTC): 2026-12-31T19:49:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: unknown · Tokens: n/a |
