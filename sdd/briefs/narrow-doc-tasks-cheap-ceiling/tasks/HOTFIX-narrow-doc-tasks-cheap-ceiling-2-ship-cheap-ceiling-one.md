# HOTFIX-narrow-doc-tasks-cheap-ceiling-2 — Ship cheap_max_points: 1

**Brief**: `sdd/briefs/narrow-doc-tasks-cheap-ceiling.brief.md`
**Status**: pending
**Depends-on**: none
**Estimated effort**: S

## Scope and implementation steps

1. In `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` and `examples/sdd-coder-mcp.yaml`, inside the
   `complexity:` mapping, change `cheap_max_points: 0` to `cheap_max_points: 1` and replace the comment line above it
   (`# Measure before raising this strict ceiling. Preserve all strong identities.`) with:
   `# One point admits narrow documentation/scaffolding tasks. Measure before raising it further. Preserve all strong identities.`
   Change nothing else in either file: same keys, model ids, order and indentation.
2. In `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`, section "Measured bands and ceiling overrides":
   - replace the sentence "The default ceiling is `cheap_max_points: 0`, meaning cheap seats are only admitted for
     fully measured standard-zero tasks." with: "The code default is `cheap_max_points: 0` (cheap seats only for
     fully measured standard-zero tasks); the shipped template sets `cheap_max_points: 1`, which also admits a
     one-point standard task with no two-point component, such as a narrow documentation task."
   - in the "Example cheap configuration" YAML block, change `cheap_max_points: 0` to `cheap_max_points: 1`, and fix
     the line number in the `sdd-coder.yaml:50` reference above it if step 1 moved it.
   Leave the rest of the page as it is.

Do not change `ComplexityPolicy` or any Python file: the code default stays 0.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY |
| `examples/sdd-coder-mcp.yaml` | MODIFY |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY |

## Codebase Contract

- `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:51` — `        cheap_max_points: 0`
- `examples/sdd-coder-mcp.yaml:113` — `        cheap_max_points: 0`
- `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:356` — `the \`complexity\` block of the YAML. The default ceiling is \`cheap_max_points: 0\`,`
- `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:380` — `  cheap_max_points: 0`
- Does NOT exist: a per-identity `max_points` in either shipped file; do not add one.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml",
      "action": "MODIFY"
    },
    {
      "path": "examples/sdd-coder-mcp.yaml",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Acceptance criteria and test specification

- [ ] Both shipped YAML files set `cheap_max_points: 1` and still load.
- [ ] The wiki page states the code default (0) and the shipped value (1), and its example shows 1.
- [ ] No Python file changes.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_mcp_local.py -q`

## Completion Note

Both shipped YAML files set `cheap_max_points: 1` and the wiki page states the code default (0) and the shipped
value (1). No Python file changed. Merge validation `84a676aa:HF2:merge` passed (exit 0, 2 tests); the coder also
reported 254 passed across `test_mcp_local.py`, `test_roster.py` and `test_toolkit.py`. No review fixes.

Reuse Assessment: edits the existing `complexity.cheap_max_points` key; no new code.

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1
