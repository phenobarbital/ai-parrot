# TASK-5829: Glossary write-through and remove honour a hand-named term file

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Discovered-from**: `issue:842a1cded1b5`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5791, TASK-5786
**Assigned-to**: claude

---

## Context

Review finding `issue:842a1cded1b5` (from `review:TASK-5791`). The tracked term files under `glossary_source` may be
hand-named: the sync records the real file name in the term's `source_file` attr (`key-metric.md` for the term
KPI). The repository-plane verbs ignored it. `add` / `edit` / `deprecate` / `gaps promote` (and the
`glossary_add` operation) wrote a second `<slug>.md` (`kpi.md`), and `remove` deleted only `<slug>.md`, so the
hand-named file survived and the next build re-added the term. `remove` could also delete a `<slug>.md` that
defines a *different* term.

---

## Scope

- `load_term_file()` returns the name of the file it loaded the term from (`None` when no file defines it).
- `write_through()` takes an optional `file_name`, the tracked file to rewrite (a plain `.md` name), and
  defaults to `term_file_name(term)`.
- `remove_source_file()` deletes every file under the source directory that defines the term id (plus an
  unreadable `<slug>.md`, as before) and returns the removed paths. A `<slug>.md` that defines another term stays.
- CLI `add`, `edit`, `deprecate`, `gaps promote` and `op_glossary_add` reuse the loaded file name for both the
  `source_file` attr and the write-through. `remove` reports every removed file.

**NOT in scope**: duplicate term files (`issue:a7889a40ab23`), sync/write-through roots from a linked worktree
(`issue:828ab6a0be83`), sync performance (`issue:2c84cdc1fd63`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py` | MODIFY | `load_term_file` return value, `write_through(file_name=)`, `remove_source_file` by term |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/cli.py` | MODIFY | thread the tracked file name through the term verbs; `remove` reports each file |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/operations.py` | MODIFY | `op_glossary_add` reuses the tracked file name |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py` | MODIFY | hand-named write-through and remove tests |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py` | MODIFY | `write_through(file_name=)` and `remove_source_file` matching by term |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py` | MODIFY | `op_glossary_add` on a hand-named file |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.markdown import load_term_file, remove_source_file, sync_from_source, write_through
from parrot.knowledge.wiki.glossary.models import TERM_ID_PREFIX, GlossaryTerm, term_id_for
from parrot.knowledge.wiki.glossary.service import GlossaryService
```

### Existing Signatures to Use
```python
# glossary/markdown.py (at 0b7421f32b)
def write_through(term: GlossaryTerm, source_dir: Path) -> Path
def remove_source_file(term_id: str, source_dir: Path) -> bool
async def load_term_file(service: GlossaryService, term_id: str, source_dir: Path) -> None
def _source_paths(source_dir: Path) -> list[Path] | None
# glossary/service.py
async def GlossaryService.list_term_sources(self) -> dict[str, str]
```

### Does NOT Exist
- No service method returns a single term's `source_file`; the attr is read through `list_term_sources()`.

---

## Implementation Notes

The disk is the source of truth: after `load_term_file` the term's `source_file` attr already names the file
that holds it, so the CLI reuses that name rather than re-deriving `<slug>.md`. `remove_source_file` matches
files by the term id they parse to, because a survivor that still defines the term would re-add it on the
next build.

---

## Acceptance Criteria

- [ ] `add` / `edit` / `deprecate` on a term held in `key-metric.md` rewrite that file; no `kpi.md` is created and
      the `source_file` attr stays `key-metric.md`.
- [ ] `remove` deletes `key-metric.md`, keeps a `kpi.md` that defines another term, and a sync does not re-add KPI.
- [ ] `op_glossary_add` rewrites a hand-named file in place.
- [ ] `write_through` refuses a `file_name` that is not a plain `.md` name.
- [ ] Existing glossary tests still pass; ruff and black are clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py -q`

---

## Test Specification

- `test_glossary_cli.py::test_term_verbs_write_through_to_a_hand_named_term_file`
- `test_glossary_cli.py::test_remove_deletes_the_hand_named_file_and_spares_another_terms_file`
- `test_glossary_markdown.py::test_write_through_reuses_a_named_file_and_remove_matches_by_term`
- `test_glossary_operations.py::test_add_operation_writes_a_hand_named_term_file_in_place`

---

## Completion Note

**Completed by**: claude (/sdd-fix, `agent:sdd-fix:67398471`)
**Date**: 2026-12-01
**Notes**: Implemented in 173a75c9e4 on top of 0b7421f32b. The four new tests failed before the change and pass
after it. 193 tests across `test_glossary_*.py`, `test_glossary_mixin.py`, `test_glossary_toolkit.py`,
`test_wiki_operations.py` and `test_cli_surface.py` pass (`PYTHONPATH` = the tree's `ai-parrot` and
`ai-parrot-tools` sources). ruff and black (120) are clean on the changed files. Resolves `issue:842a1cded1b5`.

**Deviations from spec**: none. Beyond the issue's suggested fix, `op_glossary_add` and `gaps promote` got the
same correction, and `remove` matches files by term id rather than by recorded name, so a stale attr cannot strand
a renamed file.
