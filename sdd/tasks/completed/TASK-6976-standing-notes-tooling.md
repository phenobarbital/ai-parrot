# TASK-6976: Migrate project notes for tooling and retained prohibitions

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6969, TASK-6967, TASK-6964
**Assigned-to**: unassigned

## Context

§3 M12 · ai-parrot migration. Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

TASK-6969 supplies render_conventions inputs and the preview planner for the tooling notes. TASK-6967 supplies standing lint and ADR resolution. TASK-6964 supplies marker filtering for the preview.

## Scope

**Ladder**: R7 · reuses the generator (M7) and the lint (M9). Does NOT Exist `sdd/standing/` (query: `ls sdd`) · est. ~0 LOC

- Replace print calls with self.logger level methods.
- Replace pip, poetry and requirements.txt with uv commands and pyproject.toml.
- No isort or prettier step, use black and ruff.
- Activation and interactive tool list.
- No shell in in-process seats, host-resolved allowlist and no local venv.
- Shared editable venv, per-package PYTHONPATH and no uv sync in worktrees.
- Black line length, ruff gate and pytest plus pytest-asyncio before commit.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/standing/notes/logger-output.md` | CREATE | Replace print calls with self.logger level methods |
| `sdd/standing/notes/dependency-tools.md` | CREATE | Replace pip, poetry and requirements.txt with uv commands and pyproject.toml |
| `sdd/standing/notes/formatters.md` | CREATE | No isort or prettier step, use black and ruff |
| `sdd/standing/notes/interactive-shell.md` | CREATE | Activation and interactive tool list |
| `sdd/standing/notes/tool-driven-coder.md` | CREATE | No shell in in-process seats, host-resolved allowlist and no local venv |
| `sdd/standing/notes/worktree-imports.md` | CREATE | Shared editable venv, per-package PYTHONPATH and no uv sync in worktrees |
| `sdd/standing/notes/validation-tools.md` | CREATE | Black line length, ruff gate and pytest plus pytest-asyncio before commit |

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
      "path": "sdd/standing/notes/logger-output.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/dependency-tools.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/formatters.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/interactive-shell.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/tool-driven-coder.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/worktree-imports.md",
      "action": "CREATE"
    },
    {
      "path": "sdd/standing/notes/validation-tools.md",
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

### `sdd/standing/notes/logger-output.md` (CREATE)

```markdown
---
id: logger-output
section: "Forbidden — and what to use instead"
source: "human"
applies_to: []
rule: "FILL IN: Replace print calls with self.logger level methods"
---
FILL IN: Preserve remaining details from Forbidden — and what to use instead in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/dependency-tools.md` (CREATE)

```markdown
---
id: dependency-tools
section: "Forbidden — and what to use instead"
source: "human"
applies_to: []
rule: "FILL IN: Replace pip, poetry and requirements.txt with uv commands and pyproject.toml"
---
FILL IN: Preserve remaining details from Forbidden — and what to use instead in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/formatters.md` (CREATE)

```markdown
---
id: formatters
section: "Forbidden — and what to use instead"
source: "human"
applies_to: []
rule: "FILL IN: No isort or prettier step, use black and ruff"
---
FILL IN: Preserve remaining details from Forbidden — and what to use instead in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/interactive-shell.md` (CREATE)

```markdown
---
id: interactive-shell
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "FILL IN: Activation and interactive tool list"
---
FILL IN: Preserve remaining details from Tooling — pick the mode that matches how you run in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/tool-driven-coder.md` (CREATE)

```markdown
---
id: tool-driven-coder
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "FILL IN: No shell in in-process seats, host-resolved allowlist and no local venv"
---
FILL IN: Preserve remaining details from Tooling — pick the mode that matches how you run in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/worktree-imports.md` (CREATE)

```markdown
---
id: worktree-imports
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "FILL IN: Shared editable venv, per-package PYTHONPATH and no uv sync in worktrees"
---
FILL IN: Preserve remaining details from Tooling — pick the mode that matches how you run in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### `sdd/standing/notes/validation-tools.md` (CREATE)

```markdown
---
id: validation-tools
section: "Tooling — pick the mode that matches how you run"
source: "human"
applies_to: []
rule: "FILL IN: Black line length, ruff gate and pytest plus pytest-asyncio before commit"
---
FILL IN: Preserve remaining details from Tooling — pick the mode that matches how you run in the body.
```

**Why** — Keep the lead short so the index can fit 800 tokens. Preserve exact paths, commands and distinctive wording in the body.

### FILL IN checklist

- [ ] `logger-output.md` — Replace print calls with self.logger level methods. Follow M12 and the criteria below.
- [ ] `dependency-tools.md` — Replace pip, poetry and requirements.txt with uv commands and pyproject.toml. Follow M12 and the criteria below.
- [ ] `formatters.md` — No isort or prettier step, use black and ruff. Follow M12 and the criteria below.
- [ ] `interactive-shell.md` — Activation and interactive tool list. Follow M12 and the criteria below.
- [ ] `tool-driven-coder.md` — No shell in in-process seats, host-resolved allowlist and no local venv. Follow M12 and the criteria below.
- [ ] `worktree-imports.md` — Shared editable venv, per-package PYTHONPATH and no uv sync in worktrees. Follow M12 and the criteria below.
- [ ] `validation-tools.md` — Black line length, ruff gate and pytest plus pytest-asyncio before commit. Follow M12 and the criteria below.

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

- Task: TASK-6976
- Feature: memory-design-standing
- Implementation SHA: c0e0dfb5d7301ce5327262ab5f58baf1e05833cf
- Closed at (UTC): 2026-12-31T20:48:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 167s · Tokens: n/a |
