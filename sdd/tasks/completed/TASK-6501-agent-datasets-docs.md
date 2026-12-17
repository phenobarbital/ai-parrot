# TASK-6501: Documentation — wiki/tools/agent-datasets-yaml.md

**Feature**: FEAT-1033 - Per-Agent `datasets.yaml`
**Spec**: `sdd/specs/agent-datasets-yaml.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6497, TASK-6499, TASK-6500
**Assigned-to**: unassigned

## Context

Explain the file contract for operators using the implemented loader and Studio behavior. TASK-6497 defines the linked agent_file API. TASK-6499 supplies tooling_failures and replay behavior. TASK-6500 supplies Studio path and override semantics.

## Scope

**Ladder**: M1 · Loader and merge · R7 · Manifest expansion, DatasetManagerConfig, ToolkitSpec · Read and validate the file, build a compatible merged spec with sanitized diagnostics

- **Policy** `required`
- **Page** `wiki/tools/agent-datasets-yaml.md`
- Cover both file locations, Studio operator provisioning, supported kinds with examples, environment
  references and literal names, precedence, redaction, catalog-scoped sessions, dormant overrides,
  rebuild behavior and eager replay.
- **API module** `parrot.tools.dataset_manager.agent_file`

**NOT in scope**: New datasource kinds, endpoints, hot reload, dependency changes or edits outside the following table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/agent-datasets-yaml.md` | CREATE | Create the operator guide from sdd/templates/techwiki-page.md. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No executable imports. Link TASK-6497 symbols using `ref:parrot.tools.dataset_manager.agent_file`.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:137
class DatasetManagerConfig(BaseModel):
# packages/ai-parrot/src/parrot/tools/spec.py:21
class ToolkitSpec(BaseModel):
```

### Does NOT Exist

No existing per-agent datasets page. Do not edit generated API reference files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/agent-datasets-yaml.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig",
    "sym:packages/ai-parrot/src/parrot/tools/spec.py#ToolkitSpec"
  ]
}
```

## Implementation Notes

Preserve public signatures and typed docstrings. Keep all I/O off the event loop. See §2 for failure semantics and §8 for locked defaults.

## Implementation Blueprint

### Steps (in order)

1. Explain the file contract for operators using the implemented loader and Studio behavior.
2. Copy the techwiki template structure and check examples against the schema and locked precedence.
3. Verify all API links and the required documentation gate.

### `wiki/tools/agent-datasets-yaml.md` (CREATE)

Create the operator guide from sdd/templates/techwiki-page.md.
Use the following complete outline and expand each section using §10.
```markdown
---
title: Per-agent datasets.yaml
summary: Configure agent datasources and diagnose registration failures.
---
# Per-agent datasets.yaml
## Purpose
Describe class, YAML and Studio locations and operator access.
## Public API
- [load_agent_datasets_file](ref:parrot.tools.dataset_manager.agent_file)
- [merge_agent_datasets](ref:parrot.tools.dataset_manager.agent_file)
- [AgentDatasetsFileError](ref:parrot.tools.dataset_manager.agent_file)
## Configuration & Parameters
Describe supported kinds, explicit flags, literal names and environment expansion.
## Usage Examples
Adapt the §2 YAML to show table, SQL and query_slug with environment credentials.
## Gotchas
Explain precedence, rejection, safe failures, rebuilds, eager execution and session ownership.
## Related
Link the verified dataset schema and relevant existing wiki material.
```

### FILL IN checklist

- [ ] `wiki/tools/agent-datasets-yaml.md` — Verify all API links and the required documentation gate.
- [ ] Verify the cases below against the actual public entry points and remove any planning markers.

## Acceptance Criteria

- [ ] All §10 topics and public API links resolve. Run `parrot sdd techwiki check --spec sdd/specs/agent-datasets-yaml.spec.md --root .` and require exit 0.

## Validation Commands

- `pytest -q packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py`

## Test Specification

Run replay regression tests for the documented behavior, then run the techwiki gate in Acceptance Criteria. Check links, schema examples and redaction guidance.

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-datasets-yaml --feature-id FEAT-1033`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/agent-datasets-yaml.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/agent-datasets-yaml.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6501 agent-datasets-yaml verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---


## Completion Note


- Task: TASK-6501
- Feature: agent-datasets-yaml
- Implementation SHA: ed44b3f833a11af342f37a9b95492636410ead2a
- Closed at (UTC): 2026-12-16T02:24:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| docs_check | techwiki check ok; test_replay_datasources 17 passed; page example loads via load_agent_datasets_file |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: ~52s · Tokens: n/a |
