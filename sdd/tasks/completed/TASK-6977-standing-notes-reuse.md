# TASK-6977: Migrate project notes for reuse and dependency selection

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6969, TASK-6967, TASK-6964
**Assigned-to**: unassigned

## Context

§3 M12 · ai-parrot migration. Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

TASK-6969 supplies render_conventions inputs and the preview planner for the reuse notes. TASK-6967 supplies standing lint and ADR resolution. TASK-6964 supplies marker filtering for the preview.

## Scope

**Ladder**: R7 · reuses the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) · est. ~0 LOC

- navconfig for settings and environment.
- navigator-auth for authentication, authorization and sessions.
- asyncdb for databases and navigator-eventbus for events.
- HTTPService and AbstractClient for HTTP and LLM calls with original paths.
- @tool, AbstractTool and AbstractToolkit by use case with all three paths.
- AgentCrew and its orchestration path.
- Repository helpers, stdlib and existing dependencies before a substantial new dependency.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/standing/notes/reuse-config.md` | CREATE | navconfig for settings and environment |
| `sdd/standing/notes/reuse-auth.md` | CREATE | navigator-auth for authentication, authorization and sessions |
| `sdd/standing/notes/reuse-infrastructure.md` | CREATE | asyncdb for databases and navigator-eventbus for events |
| `sdd/standing/notes/reuse-services.md` | CREATE | HTTPService and AbstractClient for HTTP and LLM calls with original paths |
| `sdd/standing/notes/reuse-tools.md` | CREATE | @tool, AbstractTool and AbstractToolkit by use case with all three paths |
| `sdd/standing/notes/reuse-orchestration.md` | CREATE | AgentCrew and its orchestration path |
| `sdd/standing/notes/reuse-order.md` | CREATE | Repository helpers, stdlib and existing dependencies before a substantial new dependency |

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
      "path": "sdd/standing/notes/reuse-config.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/reuse-auth.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/reuse-infrastructure.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/reuse-services.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/reuse-tools.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/reuse-orchestration.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/reuse-order.md",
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

### `sdd/standing/notes/reuse-config.md` (CREATE)

```markdown
---
id: reuse-config
section: "Reuse first — check these before writing new code"
source: "adr:ADR-SEED-0005"
applies_to: []
rule: "FILL IN: navconfig for settings and environment"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/reuse-auth.md` (CREATE)

```markdown
---
id: reuse-auth
section: "Reuse first — check these before writing new code"
source: "adr:ADR-SEED-0006"
applies_to: []
rule: "FILL IN: navigator-auth for authentication, authorization and sessions"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/reuse-infrastructure.md` (CREATE)

```markdown
---
id: reuse-infrastructure
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "FILL IN: asyncdb for databases and navigator-eventbus for events"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/reuse-services.md` (CREATE)

```markdown
---
id: reuse-services
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "FILL IN: HTTPService and AbstractClient for HTTP and LLM calls with original paths"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/reuse-tools.md` (CREATE)

```markdown
---
id: reuse-tools
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "FILL IN: @tool, AbstractTool and AbstractToolkit by use case with all three paths"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/reuse-orchestration.md` (CREATE)

```markdown
---
id: reuse-orchestration
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "FILL IN: AgentCrew and its orchestration path"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/reuse-order.md` (CREATE)

```markdown
---
id: reuse-order
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "FILL IN: Repository helpers, stdlib and existing dependencies before a substantial new dependency"
---
FILL IN: Preserve remaining details from Reuse first — check these before writing new code in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### FILL IN checklist

- [ ] `reuse-config.md` — navconfig for settings and environment. Follow M12 and the criteria below.
- [ ] `reuse-auth.md` — navigator-auth for authentication, authorization and sessions. Follow M12 and the criteria below.
- [ ] `reuse-infrastructure.md` — asyncdb for databases and navigator-eventbus for events. Follow M12 and the criteria below.
- [ ] `reuse-services.md` — HTTPService and AbstractClient for HTTP and LLM calls with original paths. Follow M12 and the criteria below.
- [ ] `reuse-tools.md` — @tool, AbstractTool and AbstractToolkit by use case with all three paths. Follow M12 and the criteria below.
- [ ] `reuse-orchestration.md` — AgentCrew and its orchestration path. Follow M12 and the criteria below.
- [ ] `reuse-order.md` — Repository helpers, stdlib and existing dependencies before a substantial new dependency. Follow M12 and the criteria below.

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

- Task: TASK-6977
- Feature: memory-design-standing
- Implementation SHA: 36d07c7e05a421903ce9fccf8d5139090ed8b0fc
- Closed at (UTC): 2026-12-31T20:47:36+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 113s · Tokens: n/a |
