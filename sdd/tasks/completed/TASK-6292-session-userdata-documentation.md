# TASK-6292: Documentation — session userdata, toolkits, migration and updated reference pages

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6284, TASK-6285, TASK-6286, TASK-6287, TASK-6288, TASK-6289, TASK-6290, TASK-6291
**Assigned-to**: unassigned

## Context

Implement spec §10 Documentation for FEAT-999.


## Scope

Documentation deliverable required by spec §10; no implementation module or public API added.

Create three pages and update three pages, exactly as spec §10 lists, using sdd/templates/techwiki-page.md. This is the single documentation task and it runs after every documented implementation/removal task. Do not add generated API files or edit wiki/_index.yaml unless a revised spec explicitly declares them.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. Documents employee_id from TASK-6284, USERDATA_LAYER from TASK-6285, EmployeeHierarchyService/EmployeeRecord from TASK-6286, SessionProfileResolver/UserdataConfig from TASK-6287, bot config entry points from TASK-6288, UserToolkit from TASK-6289, EmployeeToolkit/AccessScope from TASK-6290, and the final removals/examples from TASK-6291.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/security/session-userdata.md` | CREATE | Document programmatic, DB and YAML switches, allowlist/escaping, trusted identity order, task snapshots, Postgres defaults/index recommendations and fail-soft behavior. Explain that non-HTTP ids must map to Navigator profiles, hierarchy queries add DB load, and returned tool data persists in per-user history. |
| `wiki/tools/user-employee-toolkits.md` | CREATE | Document both constructors and ten tool names, argument bounds, result/error/truncation semantics, default ALL/SUBORDINATES/SELF rules, custom scope_groups including DEPARTMENT, and a PBAC tool-name policy example. Include ref:parrot.tools.user_toolkit and state that name-based core-toolkit discovery is deferred. |
| `wiki/migration/feat-999-session-userdata-hard-cut.md` | CREATE | Map every removed class/module/registry entry to userdata, UserToolkit, EmployeeToolkit or EmployeeHierarchyService as applicable. Explicitly cover SessionStateKB removal and application-owned session state, UserPreferences preservation, Arango import-job removal and the major-version breaking change. |
| `wiki/prompts/layers-reference.md` | MODIFY | Describe the new opt-in prompt layer and assembled order. |
| `wiki/security/pbac-guardrails.md` | MODIFY | Replace the coexistence claim with the shared profile source and target authorization boundary. |
| `wiki/tools/hierarchy_tool.md` | MODIFY | Keep the old documentation URL useful while removing the obsolete API instructions. |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
# Documentation only; all executable examples must use these dependency-defined APIs.
from parrot.auth.userinfo import EmployeeProfile
from parrot.auth.session_profile import UserdataConfig, SessionProfileResolver
from parrot.auth.hierarchy import EmployeeHierarchyService
from parrot.tools.user_toolkit import UserToolkit
from parrot.tools.employee_toolkit import EmployeeToolkit, AccessScope
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`sdd/templates/techwiki-page.md`: title/summary frontmatter, Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related. Existing anchors: layers-reference.md:132/540, pbac-guardrails.md:243, hierarchy_tool.md:5. New module signatures are fixed by prerequisite task blueprints and must be checked against their implementation before writing examples.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile`

### Does NOT Exist

- The three new §10 pages are absent before this task.
- No DB migration, hierarchy cache, shipped new PBAC policy file or core-toolkit name registry is part of FEAT-999.
- The removed legacy APIs do not remain supported; examples must not import them.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/security/session-userdata.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/tools/user-employee-toolkits.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/migration/feat-999-session-userdata-hard-cut.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/prompts/layers-reference.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/security/pbac-guardrails.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/tools/hierarchy_tool.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/userinfo.py#EmployeeProfile"
  ]
}
```

## Implementation Notes

Use the shared virtualenv from the main checkout. In the implementation worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-server/src`
so tests import the worktree. Keep logs under `artifacts/logs/FEAT-999/`.
Use black (120 columns), ruff on changed Python files, strict type hints, Google docstrings,
and async I/O. Blueprint gaps are planning markers: remove all unfinished placeholders
from completed implementation files. Do not copy ellipses or FILL IN markers into a final commit.
No Delegation Contract is signed: the remaining test bodies and behavior checks need implementation judgment.

## Implementation Blueprint

### Steps (in order)

1. Read the completed APIs and migration diff — because docs must describe delivered behavior.
2. Create the three requested pages from the template — because setup, toolkit scope and migration need distinct guidance.
3. Update the three existing references — because old coexistence and Arango instructions become wrong.
4. Run the techwiki checker — because API references, frontmatter and declared pages must validate.

### `wiki/security/session-userdata.md` (CREATE)



```markdown
---
title: "Session userdata"
summary: "FEAT-999 configuration, APIs and operational behavior."
---

# Session userdata

## Purpose

FILL IN: Document programmatic, DB and YAML switches, allowlist/escaping, trusted identity order, task snapshots, Postgres defaults/index recommendations and fail-soft behavior. Explain that non-HTTP ids must map to Navigator profiles, hierarchy queries add DB load, and returned tool data persists in per-user history.

## Public API

- [Public API](ref:parrot.auth.session_profile)

## Configuration & Parameters

FILL IN: exact implemented parameters/defaults from FEAT-999; no invented configuration.

## Usage Examples

FILL IN: working examples with trusted caller context; follow §10 and verify imports after dependencies land.

## Gotchas

FILL IN: the applicable identity, authorization, history and database limitations from §7.

## Related

FILL IN: relative wiki links and ref: links; commit-pin repository links outside the wiki bundle.
```

**Why**: Document programmatic, DB and YAML switches, allowlist/escaping, trusted identity order, task snapshots, Postgres defaults/index recommendations and fail-soft behavior. Explain that non-HTTP ids must map to Navigator profiles, hierarchy queries add DB load, and returned tool data persists in per-user history.

### `wiki/tools/user-employee-toolkits.md` (CREATE)



```markdown
---
title: "User and employee toolkits"
summary: "FEAT-999 configuration, APIs and operational behavior."
---

# User and employee toolkits

## Purpose

FILL IN: Document both constructors and ten tool names, argument bounds, result/error/truncation semantics, default ALL/SUBORDINATES/SELF rules, custom scope_groups including DEPARTMENT, and a PBAC tool-name policy example. Include ref:parrot.tools.user_toolkit and state that name-based core-toolkit discovery is deferred.

## Public API

- [Public API](ref:parrot.tools.employee_toolkit)

## Configuration & Parameters

FILL IN: exact implemented parameters/defaults from FEAT-999; no invented configuration.

## Usage Examples

FILL IN: working examples with trusted caller context; follow §10 and verify imports after dependencies land.

## Gotchas

FILL IN: the applicable identity, authorization, history and database limitations from §7.

## Related

FILL IN: relative wiki links and ref: links; commit-pin repository links outside the wiki bundle.
```

**Why**: Document both constructors and ten tool names, argument bounds, result/error/truncation semantics, default ALL/SUBORDINATES/SELF rules, custom scope_groups including DEPARTMENT, and a PBAC tool-name policy example. Include ref:parrot.tools.user_toolkit and state that name-based core-toolkit discovery is deferred.

### `wiki/migration/feat-999-session-userdata-hard-cut.md` (CREATE)



```markdown
---
title: "FEAT-999 session userdata migration"
summary: "FEAT-999 configuration, APIs and operational behavior."
---

# FEAT-999 session userdata migration

## Purpose

FILL IN: Map every removed class/module/registry entry to userdata, UserToolkit, EmployeeToolkit or EmployeeHierarchyService as applicable. Explicitly cover SessionStateKB removal and application-owned session state, UserPreferences preservation, Arango import-job removal and the major-version breaking change.

## Public API

- [Public API](ref:parrot.auth.hierarchy)

## Configuration & Parameters

FILL IN: exact implemented parameters/defaults from FEAT-999; no invented configuration.

## Usage Examples

FILL IN: working examples with trusted caller context; follow §10 and verify imports after dependencies land.

## Gotchas

FILL IN: the applicable identity, authorization, history and database limitations from §7.

## Related

FILL IN: relative wiki links and ref: links; commit-pin repository links outside the wiki bundle.
```

**Why**: Map every removed class/module/registry entry to userdata, UserToolkit, EmployeeToolkit or EmployeeHierarchyService as applicable. Explicitly cover SessionStateKB removal and application-owned session state, UserPreferences preservation, Arango import-job removal and the major-version breaking change.

### `wiki/prompts/layers-reference.md` (MODIFY)

Anchor `### `USER_SESSION_LAYER`` — occurrences: 1; verified at `wiki/prompts/layers-reference.md:132` (literal line search; re-check before editing).

Anchor `## Assembled Prompt Order` — occurrences: 1; verified at `wiki/prompts/layers-reference.md:540` (literal line search; re-check before editing).

```text
BEFORE ### `USER_SESSION_LAYER`, add ### `USERDATA_LAYER` using the existing table/template style.
Name: userdata; priority: 35; phase: REQUEST; cacheable: False; variable: $userdata.
Condition: non-empty text; opt-in: userdata configuration; add the exact data-only notice/template.
FILL IN: update the assembled-order section to place userdata between knowledge and user_session.
Preserve the static SECURITY_LAYER and describe the separate user_context pipeline.
```

**Why**: Describe the new opt-in prompt layer and assembled order.

### `wiki/security/pbac-guardrails.md` (MODIFY)

Anchor `## `UserInfo`/`UserProfileKB` coexistence` — occurrences: 1; verified at `wiki/security/pbac-guardrails.md:243` (literal line search; re-check before editing).

```text
REPLACE ## `UserInfo`/`UserProfileKB` coexistence and its obsolete paragraph with:
## Session profile single source
FILL IN: UserInfoService supplies the EmployeeProfile used by PBAC and SessionProfileResolver.
Link to session-userdata and user-employee-toolkits; explain tool-name gates plus per-target checks.
Preserve the documented evaluator enrichment limitations and failure behavior above this section.
```

**Why**: Replace the coexistence claim with the shared profile source and target authorization boundary.

### `wiki/tools/hierarchy_tool.md` (MODIFY)

Anchor `# EmployeesTool - Employee Hierarchy Tool for AI-Parrot` — occurrences: 1; verified at `wiki/tools/hierarchy_tool.md:5` (literal line search; re-check before editing).

```text
REPLACE the legacy EmployeesTool page with a concise migration-oriented page using techwiki-page.md.
Frontmatter: title and summary identifying EmployeeToolkit and the Postgres hierarchy backend.
FILL IN: Purpose, Public API (ref:parrot.tools.employee_toolkit, ref:parrot.auth.hierarchy),
Configuration & Parameters, Usage Examples, Gotchas and Related sections.
Explain that EmployeesTool and EmployeeHierarchyManager were removed in the FEAT-999 hard cut.
Link to the new toolkit and migration pages; remove obsolete action-enum/Arango examples.
```

**Why**: Keep the old documentation URL useful while removing the obsolete API instructions.

### FILL IN checklist

- [ ] Replace all prose FILL IN markers with complete documentation.
- [ ] Verify examples, API refs, migration coverage and techwiki output.

## Acceptance Criteria

- [ ] AC19: every removed symbol has an explicit migration disposition, including UserPreferences preservation.
- [ ] All six §10 pages exist with accurate configuration, examples, constraints and links.
- [ ] Document core toolkits, default scopes/custom mapping and PBAC tool-name policies without claiming argument-level PBAC.
- [ ] Document trusted identity, non-HTTP fallback, per-request snapshots, history persistence and recommended DB indexes.
- [ ] parrot sdd techwiki check succeeds for the spec.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/session-userdata-layer.spec.md --root .`

## Test Specification

Run the exact techwiki command, inspect rendered/reference link targets and check every migration-table entry against TASK-6291. Check example import paths against completed implementation; no live service calls are needed.

## Agent Instructions

1. Use `$sdd-start TASK-6292` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6292
- Feature: session-userdata-layer
- Implementation SHA: 3dd41fa79f22eca93e68975e3872b2b7dec95dba
- Closed at (UTC): 2026-12-09T18:04:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 571.7s · Tokens: n/a |
