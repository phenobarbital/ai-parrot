# TASK-5786: Glossary Markdown term files — import, export, source sync, write-through

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5783
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 and §8 Q2. One term sense per Markdown file with YAML frontmatter. Two uses:
1. import / export between any plane and a directory;
2. **repository sharing** — `.parrot/` is git-ignored, so tracked term files under `glossary_source`
   (default `wiki/glossary/`) are the shared source; `wikitoolkit build` mirrors them into the local plane
   (`sync_from_source`, wired in TASK-5793) and repository-plane curation writes back to them
   (`write_through` / `remove_source_file`, wired in TASK-5791).

---

## Scope

- Create `glossary/markdown.py` with `parse_term_file`, `render_term_file`, `term_file_name`,
  `import_terms`, `export_terms`, `sync_from_source`, `write_through`, `remove_source_file`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py`.

**NOT in scope**: the CLI verbs that call these (TASK-5791 / TASK-5792) and the build hook (TASK-5793).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py` | CREATE | Term file format and sync |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import yaml                                                                  # pyyaml; used by parrot/knowledge/wiki/entities.py:9
from parrot.knowledge.wiki.glossary.models import GlossaryTerm, TERM_ID_PREFIX, term_id_for   # TASK-5780
from parrot.knowledge.wiki.glossary.service import GlossaryService          # TASK-5783
```

### Existing Signatures to Use
```python
# glossary/service.py (TASK-5783)
class GlossaryService:
    async def add_term(self, term: GlossaryTerm, *, asserted_by: str | None = None, source_file: str | None = None) -> str
    async def get_term(self, ref: str) -> GlossaryTerm | None
    async def list_terms(self, *, status=None) -> list[GlossaryTerm]
    async def list_term_sources(self) -> dict[str, str]       # {term_id: source_file}
    async def remove_term(self, term_id: str) -> bool
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary.markdown`~~ — created here.
- ~~Reusing `entities.normalize_frontmatter`~~ — it validates *entity* attrs (`ATTR_KEYS`); term files have
  their own keys. Parse the frontmatter with `yaml.safe_load` directly.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### File format (spec §3 Module 7 — fixed)
```markdown
---
name: Sábana
aliases: [weekly sheet]
language: es
---
Weekly consolidated sales report by store.

Optional long explanation (markdown) — everything after the first paragraph.
```
- Frontmatter keys: `name` (required), `sense`, `aliases`, `language`, `status`, `case_sensitive`,
  `replaced_by`, `related`, `defines`. Unknown keys → `ValueError` naming the file and the key.
- First paragraph after the frontmatter = `definition`; the rest (stripped) = `body`.
- `render_term_file` omits keys whose value is the model default, so files stay minimal and diffs small.
- File name: `term_file_name(term)` = the term id without `term:` plus `.md` (`term:lane.sdd` → `lane.sdd.md`).

### Sync rules (decided)
- `sync_from_source(service, source_dir)`: for every `*.md` directly under `source_dir` (sorted), parse;
  upsert **only when** the parsed term differs from the stored one or the stored `source_file` differs —
  so a `wikitoolkit build` with no file changes does not bump the plane version. `source_file` is the path
  relative to `source_dir`. Then remove every term whose `source_file` is set and no longer present on disk.
  Terms without `source_file` (added from a bot plane or before sharing) are left alone. A bad file is
  reported in `errors` and skipped. A missing directory returns `(0, 0, [])`.
- `import_terms`: same parse; upserts unconditionally; never removes; does not set `source_file`.
- File reads and writes inside the async functions go through `asyncio.to_thread`.

---

## Implementation Blueprint

### Steps (in order)
1. Write `parse_term_file` / `render_term_file` / `term_file_name` (sync) — *why*: the format is shared by
   every caller.
2. Write `write_through` / `remove_source_file` (sync) — *why*: called by CLI write paths.
3. Write the async `import_terms`, `export_terms`, `sync_from_source`.
4. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py` (CREATE)
```python
"""Markdown term files: one sense per file, YAML frontmatter (FEAT-917)."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import yaml

from parrot.knowledge.wiki.glossary.models import TERM_ID_PREFIX, GlossaryTerm, term_id_for
from parrot.knowledge.wiki.glossary.service import GlossaryService

logger = logging.getLogger(__name__)
FRONTMATTER_DELIMITER = "---"
ALLOWED_KEYS = frozenset(
    {"name", "sense", "aliases", "language", "status", "case_sensitive", "replaced_by", "related", "defines"}
)


def term_file_name(term: GlossaryTerm) -> str:
    """``<slug>[.<sense>].md`` — the term id without the ``term:`` prefix."""
    return term_id_for(term.name, term.sense)[len(TERM_ID_PREFIX):] + ".md"


def parse_term_file(path: Path) -> GlossaryTerm:
    """Parse one term file.

    Raises:
        ValueError: Naming the file and the offending key / missing part.
    """
    # FILL IN: split frontmatter, yaml.safe_load, reject unknown keys, first paragraph = definition
    raise NotImplementedError


def render_term_file(term: GlossaryTerm) -> str:
    """Render ``term`` as a term file, omitting default-valued keys."""
    raise NotImplementedError  # FILL IN: yaml.safe_dump(..., allow_unicode=True, sort_keys=False)


def write_through(term: GlossaryTerm, source_dir: Path) -> Path:
    """Write (or overwrite) the term's file under ``source_dir``; returns its path."""
    raise NotImplementedError  # FILL IN: mkdir(parents=True, exist_ok=True); utf-8


def remove_source_file(term_id: str, source_dir: Path) -> bool:
    """Delete ``<term id without prefix>.md`` under ``source_dir``; True when a file was removed."""
    raise NotImplementedError  # FILL IN


async def import_terms(service: GlossaryService, source: Path, *, asserted_by: str | None = None
                       ) -> tuple[int, list[str]]:
    """Import one file or every ``*.md`` under a directory. Returns (imported, errors); never fatal."""
    raise NotImplementedError  # FILL IN


async def export_terms(service: GlossaryService, target_dir: Path) -> int:
    """Write every term of the plane to ``target_dir``; returns the number of files written."""
    raise NotImplementedError  # FILL IN


async def sync_from_source(service: GlossaryService, source_dir: Path) -> tuple[int, int, list[str]]:
    """Make the plane mirror ``source_dir`` (see Sync rules). Returns (upserted, removed, errors)."""
    raise NotImplementedError  # FILL IN
```
**Why this shape**: names come from spec §3 Module 7; `term_file_name` is a decided helper so the CLI and the
sync agree on file names.

### FILL IN checklist
- [ ] `parse_term_file` / `render_term_file` — format and error messages
- [ ] `write_through` / `remove_source_file`
- [ ] `import_terms` / `export_terms` / `sync_from_source` — Sync rules, `asyncio.to_thread` for file I/O
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] Export → import into an empty plane reproduces every term exactly (lossless).
- [ ] A file with an unknown key or no `name` is reported in `errors` and skipped; the rest import.
- [ ] `sync_from_source` upserts new and changed files, removes terms whose file was deleted, keeps terms
      without `source_file`, and does not bump the plane version when nothing changed.
- [ ] `write_through` + `remove_source_file` create and delete `<slug>[.<sense>].md`.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py
import pytest

from parrot.knowledge.wiki.glossary.markdown import (
    export_terms, import_terms, remove_source_file, sync_from_source, write_through,
)
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService


def _svc(path):
    return GlossaryService.from_dir(path, read_only=False)


async def test_markdown_roundtrip(tmp_path):
    src = _svc(tmp_path / "a")
    await src.add_term(GlossaryTerm(name="Lane", sense="sdd", definition="Path.", body="Long.", aliases=["lanes"]))
    assert await export_terms(src, tmp_path / "files") == 1
    dst = _svc(tmp_path / "b")
    imported, errors = await import_terms(dst, tmp_path / "files")
    assert (imported, errors) == (1, [])
    assert await dst.list_terms() == await src.list_terms()


async def test_import_bad_file_skipped(tmp_path):
    (tmp_path / "bad.md").write_text("---\nnome: x\n---\nDef.\n")
    (tmp_path / "ok.md").write_text("---\nname: Ok\n---\nFine.\n")
    imported, errors = await import_terms(_svc(tmp_path / "p"), tmp_path)
    assert imported == 1 and len(errors) == 1 and "bad.md" in errors[0]


async def test_sync_from_source(tmp_path):
    svc, src = _svc(tmp_path / "p"), tmp_path / "glossary"
    write_through(GlossaryTerm(name="A", definition="a"), src)
    write_through(GlossaryTerm(name="B", definition="b"), src)
    await svc.add_term(GlossaryTerm(name="Local", definition="kept"))
    assert (await sync_from_source(svc, src))[:2] == (2, 0)
    version = await svc.version()
    assert (await sync_from_source(svc, src))[:2] == (0, 0)
    assert await svc.version() == version
    remove_source_file("term:b", src)
    assert (await sync_from_source(svc, src))[:2] == (0, 1)
    assert {t.name for t in await svc.list_terms()} == {"A", "Local"}
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5783 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5786 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 428s · Tokens: n/a. Merge-tier run: 54 passed. Review fix 161204d21e: sync removes a term whose file now yields another id. Feedback: mirror-sync-misses-identity-change.

**Deviations from spec**: none
