# TASK-5828: Glossary term files round-trip losslessly; accent-only names collide; last-file deletion syncs

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5786, TASK-5787, TASK-5793, TASK-5798
**Assigned-to**: unassigned
**Discovered-from**: `issue:41a71fff5fa7`, `issue:a7889a40ab23`

---

## Context

Two deferred FEAT-917 review findings (`review:FEAT-917`), filed through `/sdd-fix`.

`issue:41a71fff5fa7`: definitions with CRLF/CR/NBSP/U+2028/form-feed blank lines pass the single-paragraph
validator and split on re-import; CRLF bodies and leading blank lines change on export/import; a name or alias
containing `\n---\n` yields an unparsable file (the indented `  ---` YAML continuation line closes the
frontmatter); `_spelling_key` strips combining marks, so `Año`/`Ano` and kana voiced marks overwrite each other;
an omitted multi-sense match lists only its first name in the tail; the single-paragraph error reaches tools as
`1 validation error for GlossaryTerm`.

`issue:a7889a40ab23`: git removes the emptied `wiki/glossary/` once the last term file is deleted, the build
skips the sync (`is_dir()` is false) and `sync_from_source` treats a missing directory as a no-op, so the last
term is never removed; two files yielding the same term id are re-upserted on every sync without an error.

**Owner decision (2026-12-01)**: a missing source directory is an empty source — file-backed terms are removed;
terms without a `source_file` stay. The spec's sync docstring is updated to match.

---

## Scope

- `GlossaryTerm`: canonicalize `definition` (`str.splitlines` line ends, trimmed, refuse blank and any blank line
  as the parser sees it) and `body` (`\n` line ends, no leading blank lines, no trailing whitespace) so the model
  holds exactly what a term file reads back. Add `validation_message()` (one-line `field: reason`).
- `parse_term_file`: only an unindented `---` closes the frontmatter; validation errors are one line.
- `sync_from_source`: missing directory = empty source; a non-directory source is an error; duplicate term ids
  are reported and the file named after the id wins (else the first by name), with no re-upsert churn.
- `wikitoolkit build`: sync also when the source directory is gone but the repository plane directory exists.
- `_spelling_key`: keep accents (NFKC + casefold); spacing/hyphenation/case stay insignificant.
- `render_glossary_block`: the tail lists every distinct name of an omitted multi-sense match.
- `_error_result`: a `ValidationError` reaches tools as `validation_message()`.
- Docs gotchas and the spec's `sync_from_source` docstring.

**NOT in scope**: the term-id rule (spec: slug = `normalize_text(name)`, accent-folded) is unchanged; hand-named
term files on edit/remove (`issue:842a1cded1b5`); sync performance (`issue:2c84cdc1fd63`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/models.py` | MODIFY | Canonical definition/body, `validation_message` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py` | MODIFY | Delimiter, one-line errors, sync rules |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` | MODIFY | Accent-sensitive `_spelling_key` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/render.py` | MODIFY | Tail names of multi-sense matches |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/operations.py` | MODIFY | One-line validation reason |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | Build sync condition |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py` | MODIFY | Round-trip, sync tests |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py` | MODIFY | Accent collision tests |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py` | MODIFY | Tool error text |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py` | MODIFY | Tail names |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py` | MODIFY | Build after directory removal |
| `wiki/knowledge/glossary.md` | MODIFY | Gotchas |
| `sdd/specs/wiki-glossary-terms.spec.md` | MODIFY | `sync_from_source` docstring |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.models import TERM_ID_PREFIX, GlossaryTerm, term_id_for  # models.py
from parrot.knowledge.wiki.glossary.service import GlossaryService  # service.py
from pydantic import ValidationError
```

### Existing Signatures
```python
async def sync_from_source(service: GlossaryService, source_dir: Path) -> tuple[int, int, list[str]]  # markdown.py
def parse_term_file(path: Path) -> GlossaryTerm  # markdown.py
def _spelling_key(name: str) -> str  # service.py
def _error_result(exc: Exception) -> OperationResult  # operations.py
def glossary_path(self, root: Path) -> Path  # project.py (config)
```

### Does NOT Exist
- No `GlossaryTerm` validator for `body` before this task.

---

## Acceptance Criteria

- [ ] Every blank line the parser sees (CRLF, CR, NBSP, U+2028, form feed) is refused inside a definition.
- [ ] Definition/body line endings and edge blank lines survive export → import unchanged.
- [ ] A name or alias containing `\n---\n` round-trips.
- [ ] `Año`/`Ano`, `Sábana`/`sabana`, `がき`/`かき` raise "give one a `sense`" instead of overwriting.
- [ ] Deleting the last term file (and its directory) removes the term on the next build.
- [ ] Duplicate term files are reported every sync and do not re-upsert.
- [ ] Tools see `definition: must be a single paragraph; ...`, not `1 validation error ...`.
- [ ] Every omitted name of a multi-sense match appears in the tail.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py -q`

---

## Test Specification

New cases in the files above; each fails on the pre-task source (mutation-checked).

---

## Agent Instructions

1. Work on the FEAT-917 branch; run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
2. Close with `scripts/sdd/close_task.sh TASK-5828 wiki-glossary-terms verified`.

---

## Completion Note

**Completed by**: /sdd-fix (agent:sdd-fix:12586d4e), folded into FEAT-917 at the user's request
**Date**: 2026-12-01
**Implementation**: 4a6bf7b458
**Notes**: Resolves `issue:41a71fff5fa7` and `issue:a7889a40ab23`. Validation command: 87 passed; the full
glossary suite (tests/knowledge/wiki/test_glossary_*.py + tests/unit/bots/test_glossary_*.py) 197 passed; ruff and
black clean. Mutation check: with the source reverted, all 19 new cases fail.
Design choices: the term-id rule stays accent-folded (spec §2); only `_spelling_key` became accent-sensitive, so
`test_respelling_the_same_name_is_an_update` now covers case/spacing/hyphenation and accent respelling goes
through the term file. Owner decision on `issue:a7889a40ab23`: a missing source directory is an empty source; the
build syncs it only when the plane directory (`.parrot/glossary`) exists, so a repository without a glossary
still gets no plane.
