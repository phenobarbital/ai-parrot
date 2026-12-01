# TASK-5791: `wikitoolkit glossary` noun group — term verbs and repository write-through

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5790, TASK-5784, TASK-5786
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 9. Curators manage terms from the CLI. The group is registered lazily on the `wiki` click group
(same pattern as `decisions` / `entity`). On the **repository plane** (no `--dir`), every write also updates
the tracked term files under `glossary_source`, because `.parrot/` is git-ignored and those files are the
shared source (spec §8 Q2). With `--dir`, the same verbs curate a deployment plane (bots) with no file side
effects.

---

## Scope

- Create `glossary/cli.py` with the `glossary` click group and the verbs `add`, `show`, `list`, `edit`,
  `deprecate`, `remove`, `resolve`, `rebuild-bank`, plus the helper `_open_service`.
- Register the group in `parrot/knowledge/wiki/cli.py` with `LazyGroup`.
- Regenerate `golden/cli_surface.json`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py`.

**NOT in scope**: `import`, `export` and the `gaps` subgroup (TASK-5792); `wikitoolkit query` / `build`
changes (TASK-5793).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/cli.py` | CREATE | Click group + term verbs |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | Lazy registration of `glossary` |
| `packages/ai-parrot/tests/knowledge/wiki/golden/cli_surface.json` | MODIFY | Regenerated golden |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py` | CREATE | CLI tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import click
from parrot.knowledge.wiki.lazy_commands import LazyGroup           # verified: parrot/knowledge/wiki/cli.py:2700
from parrot.knowledge.wiki.project import find_shared_root          # verified: project.py:1568
from parrot.knowledge.wiki.glossary.service import GlossaryService  # TASK-5783
from parrot.knowledge.wiki.glossary.models import GlossaryTerm, GlossaryBudget, TermStatus   # TASK-5780
from parrot.knowledge.wiki.glossary.view import GlossaryView        # TASK-5784
from parrot.knowledge.wiki.glossary.markdown import remove_source_file, term_file_name, write_through   # TASK-5786
from parrot.knowledge.wiki.glossary.locations import DB_NAME        # TASK-5782
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py — the lazy registration to copy (lines 2734-2741):
wiki.add_command(
    LazyGroup(
        name="decisions",
        import_path="parrot.knowledge.wiki.decisions.spec_cli",
        attr="decisions",
        help="Publish approved decision batches into the decision plane.",   # line 2739 (occurrences: 1)
    )
)
# _run(coro) at cli.py:591 is just asyncio.run(coro); glossary/cli.py uses asyncio.run directly.

# GlossaryService (TASK-5783): from_root(root), from_dir(plane_dir, *, layer, read_only), plane_dir, source_dir,
#   add_term(term, *, asserted_by=None, source_file=None), get_term(ref), list_terms(*, status=None),
#   remove_term(term_id), deprecate_term(term_id, *, replaced_by=None), rebuild_bank()
# GlossaryView(layers, *, fuzzy=True, refresh_seconds=30.0).resolve(text) / .render(matches, budget, tool_hint=...)
# markdown (TASK-5786): term_file_name(term), write_through(term, source_dir), remove_source_file(term_id, source_dir)
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary.cli`~~ — created here.
- ~~A `--remote` mode for glossary verbs~~ — out of scope (spec Non-Goals); do not add `remote_cli.remote_aware`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/cli.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/cli_surface.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/lazy_commands.py#LazyGroup",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#find_shared_root"
  ]
}
```

---

## Implementation Notes

### Decided behaviour
- `_open_service(dir_opt, *, create)`: with `--dir`, `GlossaryService.from_dir(Path(dir_opt), read_only=not create)`;
  without it, the repository plane: when `create`, `GlossaryService.from_root(Path.cwd())`; when not, raise
  `click.ClickException("no glossary yet — add a term with `wikitoolkit glossary add`")` if
  `<shared root>/.parrot/glossary/glossary.db` does not exist (read verbs never create a plane).
- **Write-through** (repository plane only, i.e. no `--dir` and `service.source_dir` is set): `add` / `edit` /
  `deprecate` call `write_through(term, source_dir)` and store `source_file=term_file_name(term)`; `remove` calls
  `remove_source_file(term_id, source_dir)`. Print one line naming the file written or removed.
- Verbs (spec §3 Module 9):
  - `add NAME --definition TEXT [--alias A]... [--sense S] [--body-file F] [--language L] [--case-sensitive]`
  - `show REF` — full term (name, id, aliases, status, definition, body, related)
  - `list [--status active|deprecated] [--json]`
  - `edit REF [--definition TEXT] [--add-alias A]... [--remove-alias A]... [--body-file F]`
  - `deprecate REF [--replaced-by REF]`
  - `remove REF`
  - `resolve TEXT` — prints the block the matcher would inject for TEXT (single-layer view of this plane,
    `refresh_seconds=0`), or `no glossary terms found`
  - `rebuild-bank` — recompile `bank.json`
- Every verb takes `--dir PATH`. Errors from the service (`ValueError`, unknown ref) become `click.ClickException`.
- `asserted_by`: the `USER` environment value when set, else `None`.

---

## Implementation Blueprint

### Steps (in order)
1. Create `glossary/cli.py` with the group, `_open_service`, `_write_through` and the eight verbs — *why*:
   one curation entry point for every plane.
2. Register the group lazily in `wiki` — *why*: no import cost for other `wikitoolkit` commands.
3. Regenerate the CLI golden; confirm the diff adds only `wiki glossary …` entries.
4. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/cli.py` (CREATE)
```python
"""`wikitoolkit glossary` — curate glossary planes (FEAT-917)."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import click

from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.markdown import remove_source_file, term_file_name, write_through
from parrot.knowledge.wiki.glossary.models import GlossaryBudget, GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.knowledge.wiki.project import find_shared_root

_DIR_OPTION = click.option("--dir", "dir_opt", type=click.Path(file_okay=False), default=None,
                           help="Plane directory (default: the repository plane).")


def _open_service(dir_opt: str | None, *, create: bool) -> GlossaryService:
    """Open the plane at --dir, or the repository plane; read verbs never create one."""
    raise NotImplementedError  # FILL IN: Decided behaviour


def _write_through(service: GlossaryService, term: GlossaryTerm, dir_opt: str | None) -> None:
    """Repository plane only: update the tracked term file and report it."""
    raise NotImplementedError  # FILL IN


@click.group(name="glossary")
def glossary() -> None:
    """Manage the glossary of internal terms."""


@glossary.command("add")
@click.argument("name")
@click.option("--definition", required=True, help="Short definition (one or two sentences).")
@click.option("--alias", "aliases", multiple=True, help="Alias (repeatable).")
@click.option("--sense", default=None, help="Kebab-case sense key when the name has several senses.")
@click.option("--body-file", type=click.Path(dir_okay=False, exists=True), default=None, help="Long body (markdown).")
@click.option("--language", default=None, help="BCP-47 tag of the definition.")
@click.option("--case-sensitive", is_flag=True, help="Match exactly, keeping case (acronyms).")
@_DIR_OPTION
def add(name, definition, aliases, sense, body_file, language, case_sensitive, dir_opt) -> None:
    """Add or update a term."""
    raise NotImplementedError  # FILL IN: build GlossaryTerm; add_term(source_file=... on repo plane); _write_through

# FILL IN: show REF, list [--status] [--json], edit REF [...], deprecate REF [--replaced-by],
#   remove REF, resolve TEXT, rebuild-bank — each with @_DIR_OPTION, per Decided behaviour
```
**Why this shape**: verbs and options are fixed by spec §3 Module 9 (minus `import`/`export`/`gaps`, which
TASK-5792 adds to this same group).

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)
```python
# Anchor (3 lines, unique): the end of the `decisions` registration —
#         help="Publish approved decision batches into the decision plane.",   (verified: cli.py:2739, occurrences: 1)
#     )
# )
# AFTER that closing `)` insert:
wiki.add_command(
    LazyGroup(
        name="glossary",
        import_path="parrot.knowledge.wiki.glossary.cli",
        attr="glossary",
        help="Manage the glossary of internal terms.",
    )
)
```
Then: `UPDATE_GOLDEN=1 pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py`; the diff must add
only `wiki glossary` and its eight verbs.

### FILL IN checklist
- [ ] `_open_service`, `_write_through`
- [ ] eight verbs with their options exactly as listed
- [ ] golden regenerated (only glossary entries added)
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `wikitoolkit glossary add/show/list/edit/deprecate/remove/resolve/rebuild-bank` work against `--dir`.
- [ ] On the repository plane, `add` writes `wiki/glossary/<slug>.md` and records `source_file`; `remove` deletes it.
- [ ] Read verbs on a repository with no plane fail with a clear message and create nothing.
- [ ] `resolve` prints the `<glossary>` block for a known term.
- [ ] `test_cli_surface.py` passes with the regenerated golden.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py
import subprocess

from click.testing import CliRunner

from parrot.knowledge.wiki.cli import wiki


def _cli(*args):
    return CliRunner().invoke(wiki, ["glossary", *args], catch_exceptions=False)


def test_cli_glossary_verbs(tmp_path):
    plane = str(tmp_path / "plane")
    assert _cli("add", "Sábana", "--definition", "Weekly report.", "--alias", "weekly sheet", "--dir", plane).exit_code == 0
    assert "Weekly report." in _cli("show", "weekly sheet", "--dir", plane).output
    assert "term:sabana" in _cli("list", "--dir", plane).output
    assert _cli("edit", "sabana", "--add-alias", "la sabana", "--dir", plane).exit_code == 0
    assert "<glossary>" in _cli("resolve", "send la sabana", "--dir", plane).output
    assert _cli("deprecate", "sabana", "--dir", plane).exit_code == 0
    assert _cli("remove", "term:sabana", "--dir", plane).exit_code == 0


def test_repo_plane_write_through(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert CliRunner().invoke(wiki, ["glossary", "list"]).exit_code != 0     # no plane yet, nothing created
    assert not (tmp_path / ".parrot" / "glossary").exists()
    assert _cli("add", "Fast Lane", "--definition", "Quick path.").exit_code == 0
    assert (tmp_path / "wiki" / "glossary" / "fast-lane.md").exists()
    _cli("remove", "fast lane")
    assert not (tmp_path / "wiki" / "glossary" / "fast-lane.md").exists()
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5790, TASK-5784 and TASK-5786 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract (re-run the anchor `grep -c`); set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5791 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 481s · Tokens: n/a. Review fix 59d2cd4046: edit re-validates; only add creates a plane.

**Deviations from spec**: none
