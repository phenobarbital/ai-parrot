# TASK-5798: Documentation — wiki/knowledge/glossary.md, per-tenant skills note, techwiki exclude

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5789, TASK-5792, TASK-5793, TASK-5794, TASK-5795, TASK-5797
**Assigned-to**: unassigned

---

## Context

Spec §10 and §3 Module 13 (`docs.policy: required`). Writes the user guide for the glossary, records the neutral
tenant resolver in the per-tenant skills page, and keeps the tracked term files (`wiki/glossary/*.md`) out of
the published tech wiki: the techwiki bundle publishes every `*.md` under `wiki/` unless excluded
(`techwiki/bundle.py:125-128`), and term files are not wiki pages.

---

## Scope

- Create `wiki/knowledge/glossary.md` from `sdd/templates/techwiki-page.md`.
- Update `wiki/skills/per-tenant-skills.md` with the tenant-resolution change.
- Add `"glossary/*.md"` to `techwiki.exclude` in `sdd/config.json`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py`.

**NOT in scope**: code changes. `wiki/_index.yaml` lists sections only, and `knowledge` / `skills` already exist.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/glossary.md` | CREATE | User guide |
| `wiki/skills/per-tenant-skills.md` | MODIFY | Neutral tenant resolver note |
| `sdd/config.json` | MODIFY | `techwiki.exclude` += `"glossary/*.md"` |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py` | CREATE | Page checks |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# test only — symbols the page names (all created by this feature):
from parrot.knowledge.wiki.glossary import GlossaryService, GlossaryView, GlossaryTerm   # TASK-5780 lazy exports
from parrot.bots.mixins import GlossaryMixin                                             # TASK-5796
from parrot.utils.tenancy import resolve_request_tenant                                  # TASK-5779
```

### Existing Signatures to Use
```python
# sdd/config.json — "techwiki": {"source_dir": "wiki", ..., "exclude": [], ...}
#   exclude patterns are globs relative to source_dir (bundle.py:125: source_root.glob(pattern))
# sdd/templates/techwiki-page.md — page template (frontmatter `title:` or a level-1 heading is required,
#   techwiki/check.py:89)
# packages/ai-parrot/tests/experts/test_expert_stages_docs.py — docs-test pattern to copy:
#   test_page_exists_with_frontmatter, test_page_names_a_symbol_that_exists, CLI commands documented
```

### Does NOT Exist
- ~~`wiki/knowledge/glossary.md`~~ — created here.
- ~~A `_index.yaml` entry per page~~ — sections only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/knowledge/glossary.md", "action": "CREATE"},
    {"path": "wiki/skills/per-tenant-skills.md", "action": "MODIFY"},
    {"path": "sdd/config.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Page outline (`wiki/knowledge/glossary.md`)
1. What the glossary is and why matching, not generation (spec §1 Problem Statement, condensed).
2. The term model: senses, aliases, case-sensitive acronyms, deprecation, related terms.
3. Where planes live: repository `.parrot/glossary/` + tracked `wiki/glossary/*.md` synced by `wikitoolkit build`;
   deployments `AGENTS_DIR/_glossary[/tenants/<t>]` and `AGENTS_DIR/<agent>/glossary[/tenants/<t>/glossary]`,
   precedence agent-tenant > agent > shared-tenant > shared.
4. Matching rules: exact longest match, fuzzy for aliases ≥ 6 chars (1 edit up to 9, 2 from 10), on by default.
5. What the agent sees: the `<glossary>` block format and budget (12 terms / ~600 tokens / 3 expansions).
6. Bots: `GlossaryMixin` attributes (`glossary_enabled`, `glossary_fuzzy`, `glossary_tenant_based`,
   `glossary_budget`, `glossary_record_gaps`) and the `define_term` tool.
7. Coding agents: `wiki_query` / `wikitoolkit query` preamble; prompt hooks per host (Claude Code and codex
   `UserPromptSubmit`, agy `PreInvocation`), installed by the wiki integrations; codex needs a trusted project.
8. Curation: `wikitoolkit glossary add|show|list|edit|deprecate|remove|resolve|rebuild-bank|import|export`,
   `gaps list|promote|dismiss|purge`, `--dir` for deployment planes; MCP `glossary_*` tools.
9. Term file format (frontmatter keys) and import / export.

### Per-tenant skills page
Add a short subsection: tenant resolution now goes through `parrot.utils.tenancy.resolve_request_tenant`
(explicit → `ctx.kwargs["tenant"]` → bound → instance default, validated); the skill-named functions in
`parrot.skills.tenancy` remain as aliases with unchanged behaviour; `glossary` / `_glossary` are reserved names.

---

## Implementation Blueprint

### Steps (in order)
1. Write `wiki/knowledge/glossary.md` following the outline and the template — *why*: spec §10 required page.
2. Add the subsection to `wiki/skills/per-tenant-skills.md` (append before its last section) — *why*: M1 changed
   where the chain lives.
3. Edit `sdd/config.json`: `"exclude": ["glossary/*.md"]` — *why*: term files must not be published as pages.
4. Write the docs test; run it.

### `sdd/config.json` (MODIFY)
```json
// occurrences: 1 (verified: grep -c '"exclude": \[\],' sdd/config.json) — inside "techwiki"
"exclude": ["glossary/*.md"],
```

### `packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py` (CREATE)
```python
"""FEAT-917 documentation checks."""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[5]
PAGE = ROOT / "wiki" / "knowledge" / "glossary.md"


def test_page_exists_with_title():
    text = PAGE.read_text(encoding="utf-8")
    assert text.startswith("---") or text.lstrip().startswith("# ")


@pytest.mark.parametrize("module, symbol", [
    ("parrot.knowledge.wiki.glossary", "GlossaryService"),
    ("parrot.bots.mixins", "GlossaryMixin"),
    ("parrot.utils.tenancy", "resolve_request_tenant"),
])
def test_page_names_existing_symbols(module, symbol):
    assert symbol in PAGE.read_text(encoding="utf-8")
    assert getattr(importlib.import_module(module), symbol)


def test_page_documents_cli_and_hooks():
    text = PAGE.read_text(encoding="utf-8")
    for needle in ("wikitoolkit glossary add", "gaps", "UserPromptSubmit", "PreInvocation", "define_term"):
        assert needle in text


def test_term_files_excluded_from_techwiki():
    config = json.loads((ROOT / "sdd" / "config.json").read_text(encoding="utf-8"))
    assert "glossary/*.md" in config["techwiki"]["exclude"]
```
`parents[5]` is the repository root (wiki → knowledge → tests → ai-parrot → packages → root; verified).

### FILL IN checklist
- [ ] page written per outline
- [ ] per-tenant skills subsection
- [ ] `sdd/config.json` exclude
- [ ] docs test passes

---

## Acceptance Criteria

- [ ] `wiki/knowledge/glossary.md` exists with a title and covers every outline item.
- [ ] `wiki/skills/per-tenant-skills.md` documents the neutral resolver.
- [ ] `sdd/config.json` excludes `glossary/*.md` from the techwiki bundle.
- [ ] `parrot sdd techwiki check --spec sdd/specs/wiki-glossary-terms.spec.md --root .` reports no missing page.
- [ ] The docs test passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py -q`

---

## Test Specification

See the CREATE block above (the test file is fully specified there).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm every `Depends-on` task is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Set this task `in-progress`; commit only the index.
4. Write the pages and the test; run the Validation Commands and the techwiki check named in the criteria.
5. Commit only the listed files; close with `parrot sdd task close TASK-5798 wiki-glossary-terms verified`.
6. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder mistral
**Date**: 2026-12-01
**Notes**: Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 123s · Tokens: 449k in / 4k out. Review fix fb162ae214: the user guide was rewritten from the code (invented examples removed, missing sections added). Docs tests 6 passed; techwiki check ok.

**Deviations from spec**: none
