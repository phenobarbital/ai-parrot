# TASK-5793: `wikitoolkit query` glossary preamble and `wikitoolkit build` term-file sync

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5791, TASK-5787
**Assigned-to**: unassigned

---

## Context

Spec §3 Modules 7 and 9, §8 Q2. Two edits to the `wiki` CLI:
1. `wikitoolkit query` does not go through `op_query` (it packs results itself), so it needs its own glossary
   preamble to match the MCP `wiki_query` behaviour (TASK-5788).
2. `wikitoolkit build` mirrors the tracked term files under `glossary_source` (default `wiki/glossary/`) into the
   repository plane, so every clone gets the shared glossary without a manual import.

---

## Scope

- In `query`: compute the preamble for the plain-text and "no results" paths (not `--json`, not `--table`, not
  with `--store`), print it first and reduce the packing budget by its size.
- In `build`: after the ADR refresh, run `sync_from_source` when `root / config.glossary_source` is a directory;
  report counts unless `--quiet`; a failure prints a warning and never fails the build.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py`.

**NOT in scope**: the MCP `wiki_query` preamble (TASK-5788).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `query` preamble, `build` sync |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir        # TASK-5782
from parrot.knowledge.wiki.glossary.operations import glossary_preamble    # TASK-5787
from parrot.knowledge.wiki.glossary.render import estimate_tokens          # TASK-5784 (len // 4)
from parrot.knowledge.wiki.glossary.markdown import sync_from_source       # TASK-5786
from parrot.knowledge.wiki.glossary.service import GlossaryService         # TASK-5783
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
def query(question, path_, top_k, budget, category, store_opt, backend_opt, ns_opt, as_table, ...)   # line 2169
    # ... remote branch returns early (server applies its own preamble)
    if as_json: ...; return                                  # lines 2218-2221
    if not rows:                                             # 5 occurrences in file — use the context below
        click.echo(
            f"No wiki results for {question!r}. The wiki may be stale — "    # line 2224 (occurrences: 1)
    ...
    packed = pack_results(rows, budget_tokens=budget)        # line 2233 (occurrences: 1)
def build(path_, name, backend, ..., quiet: bool, ...)       # line 1654
    root, effective = _resolve_project_effective(path_); config = effective.config
        _run(_refresh_adr_plane(_open_store(root, config), root, config))
        push_files = [f.rel_path for f in getattr(scan, "files", [])]          # line 1893 (occurrences: 1)
def _run(coro) -> Any                                        # line 591 — asyncio.run
# Path is imported at cli.py:40.
```

### Does NOT Exist
- ~~`op_query` inside `wikitoolkit query`~~ — the command packs results itself (`cli.py:2233`).
- ~~A glossary sync anywhere in `build` today~~ — added here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#query",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#build"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Insert the preamble block in `query` — *why*: CLI and MCP `wiki_query` show the same definitions.
2. Insert the sync block in `build` — *why*: tracked term files are the shared source (spec §8 Q2).
3. Write the tests; run the CLI surface test (no option is added, so the golden must not change).

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)
```python
# 1) Anchor (2 lines, unique — `    if not rows:` alone has 5 occurrences):
#        if not rows:
#            click.echo(
#                f"No wiki results for {question!r}. The wiki may be stale — "   (verified: cli.py:2224, occurrences: 1)
#    BEFORE that `    if not rows:` (line 2222) insert:
    # FEAT-917: glossary definitions for terms in the question, before the ranked pages.
    preamble = ""
    if not as_table and store_opt is None:
        from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir
        from parrot.knowledge.wiki.glossary.operations import glossary_preamble
        from parrot.knowledge.wiki.glossary.render import estimate_tokens as _glossary_tokens

        start = Path(path_) if path_ else Path.cwd()
        preamble = glossary_preamble(find_repo_plane_dir(start), question, budget_tokens=budget)
        if preamble:
            click.echo(f"{preamble}\n")
            budget = max(budget - _glossary_tokens(preamble), 1)

# 2) occurrences: 1 (verified: grep -c '        push_files = \[f.rel_path for f in getattr(scan, "files", \[\])\]' cli.py)
#    BEFORE `        push_files = [f.rel_path for f in getattr(scan, "files", [])]` (verified: cli.py:1893)
        # FEAT-917: mirror the tracked glossary term files into the repository plane.
        glossary_source = root / config.glossary_source
        if glossary_source.is_dir():
            try:
                from parrot.knowledge.wiki.glossary.markdown import sync_from_source
                from parrot.knowledge.wiki.glossary.service import GlossaryService

                upserted, removed, errors = _run(sync_from_source(GlossaryService.from_root(root), glossary_source))
                if not quiet and (upserted or removed or errors):
                    click.echo(f"Glossary: {upserted} term(s) updated, {removed} removed from {config.glossary_source}.")
                for error in errors:
                    click.echo(f"  - {error}", err=True)
            except Exception as exc:  # noqa: BLE001 — the glossary must never fail a build
                click.echo(f"Glossary sync skipped: {exc}", err=True)
```
**Why**: with no glossary plane or no match the `query` output is byte-identical; `build` keeps its exit status.
The `--json` and remote paths return before this block by construction.

### FILL IN checklist
- [ ] both blocks inserted at the verified anchors; `ruff check` clean
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `wikitoolkit query "fast lane"` in a repository with that term prints the `<glossary>` block before
      `# Wiki results for:`; without a plane, or with `--json` / `--table` / `--store`, output is unchanged.
- [ ] `wikitoolkit build` with `wiki/glossary/*.md` creates or updates the repository plane; deleting a term file
      removes the term on the next build; a sync error is reported on stderr and the build still succeeds.
- [ ] `test_cli_surface.py` passes without regenerating the golden.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py
import subprocess

from click.testing import CliRunner

from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.glossary.markdown import write_through
from parrot.knowledge.wiki.glossary.models import GlossaryTerm


def _repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.py").write_text("def fast_lane():\n    '''Fast lane helper.'''\n")
    write_through(GlossaryTerm(name="Fast Lane", definition="The quick SDD path."), tmp_path / "wiki" / "glossary")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_build_syncs_term_files(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    result = CliRunner().invoke(wiki, ["build"])
    assert result.exit_code == 0, result.output
    assert (repo / ".parrot" / "glossary" / "bank.json").exists()
    (repo / "wiki" / "glossary" / "fast-lane.md").unlink()
    CliRunner().invoke(wiki, ["build"])
    # FILL IN: assert the term is gone from the plane (GlossaryService.from_root(repo).list_terms() is empty)


def test_query_preamble(tmp_path, monkeypatch):
    _repo(tmp_path, monkeypatch)
    CliRunner().invoke(wiki, ["build"])
    out = CliRunner().invoke(wiki, ["query", "fast lane"]).output
    assert out.index("<glossary>") < out.index("# Wiki results for:")
    assert "<glossary>" not in CliRunner().invoke(wiki, ["query", "fast lane", "--json"]).output
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5791 and TASK-5787 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract (re-run the anchor `grep -c`); set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5793 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 475s · Tokens: n/a. Merge-tier run: 69 passed. No corrections.

**Deviations from spec**: none
