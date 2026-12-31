# TASK-6903: Repair active task and spec references

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Existing work still relies on private files. The two affected feature indexes are legacy and have no stored acceptance digest.

## Scope

**Ladder**: R6 · reuses existing `--cases` option and inline evidence · est. ~5 LOC

- Update the evidence source, tracked deliverables and private output defaults together. Preserve manual_followups, task statuses and legacy indexes.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/tasks/active/TASK-4375-helixdb-docker-infra.md` | MODIFY | Separate the private spike note from its public result |
| `sdd/tasks/active/TASK-4376-helix-wiki-store-core.md` | MODIFY | Read the observed class from the upstream completion note |
| `sdd/tasks/active/TASK-4397-helix-live-suites-docs.md` | MODIFY | Point live-suite evidence to the same completion note |
| `sdd/specs/helixdb-provider.spec.md` | MODIFY | Align the spike contract, AC13 and design audit |
| `sdd/tasks/active/TASK-4701-semantic-rust-proposal.md` | MODIFY | Keep the manual follow-up active and its three inputs local |
| `sdd/tasks/active/TASK-5222-pilot-case-matrix-models.md` | MODIFY | Correct matrix template targets and validation |
| `sdd/tasks/active/TASK-5223-pilot-cli-commands.md` | MODIFY | Correct pilot output defaults |
| `sdd/tasks/active/TASK-5228-contracts-pilot-wiki-update.md` | MODIFY | Use the tracked template and private working copy |
| `sdd/specs/contracts-pilot-signoff-e2e.spec.md` | MODIFY | Align pilot scope, acceptance and edit sites |
| `packages/ai-parrot/tests/sdd/test_state_tracking.py` | MODIFY | Enforce the active-task citation boundary |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing pathlib.Path and ROOT in test_state_tracking.py. Edits to other tasks are documentation only.

### Existing Signatures to Use

- `packages/ai-parrot/tests/sdd/test_state_tracking.py:12` — `ROOT`

### Does NOT Exist

- No acceptance_contract exists in helixdb-provider.json or contracts-pilot-signoff-e2e.json at baseline. Neither index is a write target.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/tasks/active/TASK-4375-helixdb-docker-infra.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/tasks/active/TASK-4376-helix-wiki-store-core.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/tasks/active/TASK-4397-helix-live-suites-docs.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/specs/helixdb-provider.spec.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/tasks/active/TASK-4701-semantic-rust-proposal.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/tasks/active/TASK-5222-pilot-case-matrix-models.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/tasks/active/TASK-5223-pilot-cli-commands.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/tasks/active/TASK-5228-contracts-pilot-wiki-update.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/specs/contracts-pilot-signoff-e2e.spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_state_tracking.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#ROOT"
  ]
}
```

## Implementation Notes

Owns the seven cited active documents, two matching specs and the initial active-file assertion in test_state_tracking.py.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Update the evidence source, tracked deliverables and private output defaults together. Preserve manual_followups, task statuses and legacy indexes.
2. Reconcile each affected file table and complexity block so no private output is treated as a staged deliverable. Check whether each target is still active before editing.
3. Scan every active task. Recheck both legacy graphs and review the revised Helix AC13 statement without introducing a digest into either index.

### `sdd/tasks/active/TASK-4375-helixdb-docker-infra.md` (MODIFY)

```text
# sdd/tasks/active/TASK-4375-helixdb-docker-infra.md:35 · occurrences: 1 (grep -Fc)
# Anchor: Run the two-writer spike
# FILL IN: Move the two-writer spike note to the primary .parrot/research/FEAT-670/ directory.
Keep the exact observed error class in the completion note of TASK-4375.
Remove forced staging and any requirement to commit a private note. Align scope, target table, complexity contract, blueprint and acceptance.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Separate the private spike note from its public result so the reader can proceed from tracked material alone.

### `sdd/tasks/active/TASK-4376-helix-wiki-store-core.md` (MODIFY)

```text
# sdd/tasks/active/TASK-4376-helix-wiki-store-core.md:298 · occurrences: 1 (grep -Fc)
# Anchor: # FILL IN: quote the native error class recorded in
# FILL IN: Use the class reported in TASK-4375 to define the refusal mapping. Never guess its name.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Read the observed class from the upstream completion note so the reader can proceed from tracked material alone.

### `sdd/tasks/active/TASK-4397-helix-live-suites-docs.md` (MODIFY)

```text
# sdd/tasks/active/TASK-4397-helix-live-suites-docs.md:20 · occurrences: 1 (grep -Fc)
# Anchor: 670/spike-embedded-two-writers.md`) and the `wikitoolkit migrate` reference, plus
# FILL IN: Use the tracked TASK-4375 result in the migration and testing instructions.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Point live-suite evidence to the same completion note so the reader can proceed from tracked material alone.

### `sdd/specs/helixdb-provider.spec.md` (MODIFY)

```text
# sdd/specs/helixdb-provider.spec.md:428 · occurrences: 1 (grep -Fc)
# Anchor: Spike output:
# FILL IN: Move the two-writer spike note to the primary .parrot/research/FEAT-670/ directory.
Keep the exact observed error class in the completion note of TASK-4375.
Remove forced staging and any requirement to commit a private note. Preserve the lock refusal and all other acceptance semantics.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Align the spike contract, AC13 and design audit so the reader can proceed from tracked material alone.

### `sdd/tasks/active/TASK-4701-semantic-rust-proposal.md` (MODIFY)

```text
# sdd/tasks/active/TASK-4701-semantic-rust-proposal.md:25 · occurrences: 1 (grep -Fc)
# Anchor: ## Files to Create / Modify
# FILL IN: Route source.md, findings.md and synthesis.json under primary .parrot/research/FEAT-742/. Keep only the proposal public. Align table, JSON targets, blueprint and acceptance without changing status.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep the manual follow-up active and its three inputs local so the reader can proceed from tracked material alone.

### `sdd/tasks/active/TASK-5222-pilot-case-matrix-models.md` (MODIFY)

```text
# sdd/tasks/active/TASK-5222-pilot-case-matrix-models.md:32 · occurrences: 1 (grep -Fc)
# Anchor: 12 placeholder cases
# FILL IN: Use examples/contracts_pilot/case_matrix_template.yaml for twelve synthetic placeholders.
Keep filled questions, dispositions and signoff private under primary .parrot/research/FEAT-815/. Align complexity JSON, blueprint and example loader.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Correct matrix template targets and validation so the reader can proceed from tracked material alone.

### `sdd/tasks/active/TASK-5223-pilot-cli-commands.md` (MODIFY)

```text
# sdd/tasks/active/TASK-5223-pilot-cli-commands.md:129 · occurrences: 1 (grep -Fc)
# Anchor: STATE_DIR = Path(
# FILL IN: Use examples/contracts_pilot/case_matrix_template.yaml for twelve synthetic placeholders.
Keep filled questions, dispositions and signoff private under primary .parrot/research/FEAT-815/. Update the STATE_DIR blueprint and both CLI descriptions. Resolve primary from the Git common directory.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Correct pilot output defaults so the reader can proceed from tracked material alone.

### `sdd/tasks/active/TASK-5228-contracts-pilot-wiki-update.md` (MODIFY)

```text
# sdd/tasks/active/TASK-5228-contracts-pilot-wiki-update.md:90 · occurrences: 1 (grep -Fc)
# Anchor: case_matrix_template.yaml
# FILL IN: Use examples/contracts_pilot/case_matrix_template.yaml for twelve synthetic placeholders.
Keep filled questions, dispositions and signoff private under primary .parrot/research/FEAT-815/. Use role names and synthetic examples only.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Use the tracked template and private working copy so the reader can proceed from tracked material alone.

### `sdd/specs/contracts-pilot-signoff-e2e.spec.md` (MODIFY)

```text
# sdd/specs/contracts-pilot-signoff-e2e.spec.md:88 · occurrences: 1 (grep -Fc)
# Anchor: structured signoff artifact
# FILL IN: Use examples/contracts_pilot/case_matrix_template.yaml for twelve synthetic placeholders.
Keep filled questions, dispositions and signoff private under primary .parrot/research/FEAT-815/. Keep signoff requirements unchanged.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Align pilot scope, acceptance and edit sites so the reader can proceed from tracked material alone.

### `packages/ai-parrot/tests/sdd/test_state_tracking.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_state_tracking.py:12 · occurrences: 1 (grep -Fc)
# Anchor: ROOT = Path(__file__).resolve().parents[4]
def test_active_tasks_do_not_cite_state() -> None:
    """Active tasks must be readable from a fresh clone."""
    prefix = "sdd/state/" + "FEAT-"
    # FILL IN: AC13 scan all active task Markdown including nested paths and report
    # offending filenames only. Exclude historical completed files.
```

**Why** — Construct the search operand in parts so this active task also passes the check.

### FILL IN checklist

- [ ] `TASK-4375-helixdb-docker-infra.md` — Separate the private spike note from its public result. Check AC13, AC17 as applicable.
- [ ] `TASK-4376-helix-wiki-store-core.md` — Read the observed class from the upstream completion note. Check AC13, AC17 as applicable.
- [ ] `TASK-4397-helix-live-suites-docs.md` — Point live-suite evidence to the same completion note. Check AC13, AC17 as applicable.
- [ ] `helixdb-provider.spec.md` — Align the spike contract, AC13 and design audit. Check AC13, AC17 as applicable.
- [ ] `TASK-4701-semantic-rust-proposal.md` — Keep the manual follow-up active and its three inputs local. Check AC13, AC17 as applicable.
- [ ] `TASK-5222-pilot-case-matrix-models.md` — Correct matrix template targets and validation. Check AC13, AC17 as applicable.
- [ ] `TASK-5223-pilot-cli-commands.md` — Correct pilot output defaults. Check AC13, AC17 as applicable.
- [ ] `TASK-5228-contracts-pilot-wiki-update.md` — Use the tracked template and private working copy. Check AC13, AC17 as applicable.
- [ ] `contracts-pilot-signoff-e2e.spec.md` — Align pilot scope, acceptance and edit sites. Check AC13, AC17 as applicable.
- [ ] `test_state_tracking.py` — Enforce the active-task citation boundary. Check AC13, AC17 as applicable.

## Acceptance Criteria

Covers: AC13, AC17

- [ ] No active task cites the old feature-state prefix. Producer and consumers agree on the tracked error class.
- [ ] Only the placeholder matrix is public. Filled pilot outputs and the three research inputs stay local.
- [ ] TASK-4701 remains an active owner-requested follow-up. Closed documents and indexes are unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_state_tracking.py::test_active_tasks_do_not_cite_state -q`

## Test Specification

Scan every active task. Recheck both legacy graphs and review the revised Helix AC13 statement without introducing a digest into either index. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

Implemented by the orchestrator (owner-approved): coders may not edit sdd/tasks/active files.
Implementation commit 0be08440be. merge-tier validation exit 0 (10 passed). No independent task review; the
feature code review covers it. Seat: orchestrator.
