# TASK-6978: Migrate project notes for repository layout and language-specific policy

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6969, TASK-6967, TASK-6964
**Assigned-to**: unassigned

## Context

§3 M12 · ai-parrot migration. Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

TASK-6969 supplies render_conventions inputs and the preview planner for the layout notes. TASK-6967 supplies standing lint and ADR resolution. TASK-6964 supplies marker filtering for the preview.

## Scope

**Ladder**: R7 · reuses the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) · est. ~0 LOC

- uv packages layout, no root parrot, core path, PEP 420 and satellite roots.
- Concrete tool package, import prefix and base machinery location.
- Distribution test paths and admin UI stack and location.
- Secret handling, complete working files, minimal diffs and task scope.
- Shared reactive state, $lib and $app shims, generated types and schema paths.
- Tailwind and icon policy, pnpm, vitest, testing-library, build and formatting rules.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/standing/notes/workspace-layout.md` | CREATE | uv packages layout, no root parrot, core path, PEP 420 and satellite roots |
| `sdd/standing/notes/concrete-tools.md` | CREATE | Concrete tool package, import prefix and base machinery location |
| `sdd/standing/notes/tests-and-ui.md` | CREATE | Distribution test paths and admin UI stack and location |
| `sdd/standing/notes/python-discipline.md` | CREATE | Secret handling, complete working files, minimal diffs and task scope |
| `sdd/standing/notes/ui-sources.md` | CREATE | Shared reactive state, $lib and $app shims, generated types and schema paths |
| `sdd/standing/notes/ui-tooling.md` | CREATE | Tailwind and icon policy, pnpm, vitest, testing-library, build and formatting rules |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.memory.standing import StandingNote, StandingStore, parse_note
from parrot.sdd.conventions.generate import plan_conventions
from parrot.flows.conventions import _scope_sections
```

### Existing Signatures to Use

No existing Python declaration needs an edit. Use the §3 interfaces and the dependencies listed above.

### Does NOT Exist

- No standing notes are checked in at the planning baseline. Exclude all three banned-import rows, private information and generic language-pack material.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/standing/notes/workspace-layout.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/concrete-tools.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/tests-and-ui.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/python-discipline.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/ui-sources.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/ui-tooling.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": ["sym:packages/ai-parrot/src/parrot/flows/conventions.py#_scope_sections"]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

### Steps (in order)

1. Map only the indicated material from .agent/rules/codebase-conventions.md to the declared note ids. Match the original section titles so grouping survives regeneration.
2. Use a single-line rule of at most 160 characters, concise enough for the shared cap. Preserve source fingerprints in the body. Confirm accepted ADR ids against docs/decisions and use literal dollars in project prose.
3. Read each new path through StandingStore, check id and status and run wikitoolkit standing lint in an isolated copy. Allow only expected index-drift. Preview with plan_conventions using packaged packs only and check _scope_sections on the render for the declared globs. Verify existing source rules below remain intact. Leave the index and projections to the exclusive migration so concurrent note groups never overwrite one another.

### `sdd/standing/notes/workspace-layout.md` (CREATE)

```markdown
---
id: workspace-layout
section: "Repository layout"
source: "human"
applies_to: []
rule: "FILL IN: uv packages layout, no root parrot, core path, PEP 420 and satellite roots"
---
FILL IN: Preserve remaining details from Repository layout in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/concrete-tools.md` (CREATE)

```markdown
---
id: concrete-tools
section: "Repository layout"
source: "adr:ADR-SEED-0007"
applies_to: []
rule: "FILL IN: Concrete tool package, import prefix and base machinery location"
---
FILL IN: Preserve remaining details from Repository layout in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/tests-and-ui.md` (CREATE)

```markdown
---
id: tests-and-ui
section: "Repository layout"
source: "human"
applies_to: []
rule: "FILL IN: Distribution test paths and admin UI stack and location"
---
FILL IN: Preserve remaining details from Repository layout in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/python-discipline.md` (CREATE)

```markdown
---
id: python-discipline
section: "Python"
source: "human"
applies_to: ["**/*.py"]
rule: "FILL IN: Secret handling, complete working files, minimal diffs and task scope"
---
FILL IN: Preserve remaining details from Python in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/ui-sources.md` (CREATE)

```markdown
---
id: ui-sources
section: "TypeScript + Svelte (admin UI)"
source: "human"
applies_to: ["**/*.ts", "**/*.svelte"]
rule: "FILL IN: Shared reactive state, $lib and $app shims, generated types and schema paths"
---
FILL IN: Preserve remaining details from TypeScript + Svelte (admin UI) in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/ui-tooling.md` (CREATE)

```markdown
---
id: ui-tooling
section: "TypeScript + Svelte (admin UI)"
source: "human"
applies_to: ["**/*.ts", "**/*.svelte"]
rule: "FILL IN: Tailwind and icon policy, pnpm, vitest, testing-library, build and formatting rules"
---
FILL IN: Preserve remaining details from TypeScript + Svelte (admin UI) in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### FILL IN checklist

- [ ] `workspace-layout.md` — uv packages layout, no root parrot, core path, PEP 420 and satellite roots. Follow M12 and the criteria below.
- [ ] `concrete-tools.md` — Concrete tool package, import prefix and base machinery location. Follow M12 and the criteria below.
- [ ] `tests-and-ui.md` — Distribution test paths and admin UI stack and location. Follow M12 and the criteria below.
- [ ] `python-discipline.md` — Secret handling, complete working files, minimal diffs and task scope. Follow M12 and the criteria below.
- [ ] `ui-sources.md` — Shared reactive state, $lib and $app shims, generated types and schema paths. Follow M12 and the criteria below.
- [ ] `ui-tooling.md` — Tailwind and icon policy, pnpm, vitest, testing-library, build and formatting rules. Follow M12 and the criteria below.

## Acceptance Criteria

Covers: AC29, AC30

- [ ] All listed notes parse with matching ids and original headings. Each mapped rule retains its distinctive wording, commands and paths.
- [ ] Sources match accepted ADRs where applicable. No import-ban row, generic pack duplicate, private data or generated projection is included.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/test_conventions.py::test_conventions_strip_frontmatter_and_join -q`

## Test Specification

Read each new path through StandingStore, check id and status and run wikitoolkit standing lint in an isolated copy. Allow only expected index-drift. Preview with plan_conventions using packaged packs only and check _scope_sections on the render for the declared globs. Verify existing source rules below remain intact. Leave the index and projections to the exclusive migration so concurrent note groups never overwrite one another.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6978
- Feature: memory-design-standing
- Implementation SHA: d691a027bfa5b94f76f4da63a8a9588a19a3a101
- Closed at (UTC): 2026-12-31T20:58:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 181s · Tokens: n/a |
