# TASK-6975: Migrate project notes for stack and service boundaries

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6969, TASK-6967, TASK-6964
**Assigned-to**: unassigned

## Context

§3 M12 · ai-parrot migration. Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

TASK-6969 supplies render_conventions inputs and the preview planner for the stack notes. TASK-6967 supplies standing lint and ADR resolution. TASK-6964 supplies marker filtering for the preview.

## Scope

**Ladder**: R7 · reuses the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) · est. ~0 LOC

- aiohttp, navigator-api and gunicorn with no ASGI stack.
- Async-first I/O and nonblocking HTTP, database and sleep behavior.
- AbstractClient, protected base path and provider SDK boundary.
- Pydantic v2 models and logger convention.
- @tool, AbstractToolkit and LLM-facing descriptions.
- Structured charts, A2UI, altair exception and disallowed plotters.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/standing/notes/http-stack.md` | CREATE | aiohttp, navigator-api and gunicorn with no ASGI stack |
| `sdd/standing/notes/async-io.md` | CREATE | Async-first I/O and nonblocking HTTP, database and sleep behavior |
| `sdd/standing/notes/client-boundary.md` | CREATE | AbstractClient, protected base path and provider SDK boundary |
| `sdd/standing/notes/models-logging.md` | CREATE | Pydantic v2 models and logger convention |
| `sdd/standing/notes/tool-registration.md` | CREATE | @tool, AbstractToolkit and LLM-facing descriptions |
| `sdd/standing/notes/structured-charts.md` | CREATE | Structured charts, A2UI, altair exception and disallowed plotters |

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
      "path": "sdd/standing/notes/http-stack.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/async-io.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/client-boundary.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/models-logging.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/tool-registration.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/structured-charts.md",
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

### `sdd/standing/notes/http-stack.md` (CREATE)

```markdown
---
id: http-stack
section: "Stack"
source: "adr:ADR-SEED-0004"
applies_to: []
rule: "FILL IN: aiohttp, navigator-api and gunicorn with no ASGI stack"
---
FILL IN: Preserve remaining details from Stack in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/async-io.md` (CREATE)

```markdown
---
id: async-io
section: "Stack"
source: "adr:ADR-SEED-0003"
applies_to: []
rule: "FILL IN: Async-first I/O and nonblocking HTTP, database and sleep behavior"
---
FILL IN: Preserve remaining details from Stack in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/client-boundary.md` (CREATE)

```markdown
---
id: client-boundary
section: "Stack"
source: "adr:ADR-SEED-0009"
applies_to: []
rule: "FILL IN: AbstractClient, protected base path and provider SDK boundary"
---
FILL IN: Preserve remaining details from Stack in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/models-logging.md` (CREATE)

```markdown
---
id: models-logging
section: "Stack"
source: "human"
applies_to: []
rule: "FILL IN: Pydantic v2 models and logger convention"
---
FILL IN: Preserve remaining details from Stack in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/tool-registration.md` (CREATE)

```markdown
---
id: tool-registration
section: "Stack"
source: "human"
applies_to: []
rule: "FILL IN: @tool, AbstractToolkit and LLM-facing descriptions"
---
FILL IN: Preserve remaining details from Stack in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/structured-charts.md` (CREATE)

```markdown
---
id: structured-charts
section: "Stack"
source: "human"
applies_to: []
rule: "FILL IN: Structured charts, A2UI, altair exception and disallowed plotters"
---
FILL IN: Preserve remaining details from Stack in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### FILL IN checklist

- [ ] `http-stack.md` — aiohttp, navigator-api and gunicorn with no ASGI stack. Follow M12 and the criteria below.
- [ ] `async-io.md` — Async-first I/O and nonblocking HTTP, database and sleep behavior. Follow M12 and the criteria below.
- [ ] `client-boundary.md` — AbstractClient, protected base path and provider SDK boundary. Follow M12 and the criteria below.
- [ ] `models-logging.md` — Pydantic v2 models and logger convention. Follow M12 and the criteria below.
- [ ] `tool-registration.md` — @tool, AbstractToolkit and LLM-facing descriptions. Follow M12 and the criteria below.
- [ ] `structured-charts.md` — Structured charts, A2UI, altair exception and disallowed plotters. Follow M12 and the criteria below.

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

- Task: TASK-6975
- Feature: memory-design-standing
- Implementation SHA: 563c409f63c5945f4111d27479fcd3d32644b763
- Closed at (UTC): 2026-12-31T20:37:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 103s · Tokens: n/a |
