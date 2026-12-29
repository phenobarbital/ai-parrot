# TASK-6870: Integrate spec and task planning across hosts

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6865, TASK-6868, TASK-6869
**Assigned-to**: unassigned

---

## Context

New feature decompositions must retain stable criteria and reject silent changes to approved statements across all installed hosts. See §2 and §3 M5 of the approved spec.

## Scope

**Ladder**: R7 · reuses Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) · est. 190 LOC for M5 across all its tasks.

- Ship the Claude spec authoring contract.
- Ship Claude task ownership guidance.
- Update Antigravity spec validation.
- Ship the Antigravity spec change.
- Update Antigravity mapping instructions.
- Ship the Antigravity mapping change.
- Update Codex spec validation.
- Ship Codex spec validation.
- Update Codex decomposition.
- Ship Codex coverage rules.

**NOT in scope** — No delegated writes to protected Claude files. No changes to closeout or actual feature indexes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` | MODIFY | Ship the Claude spec authoring contract. |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` | MODIFY | Ship Claude task ownership guidance. |
| `.agent/workflows/sdd-spec.md` | MODIFY | Update Antigravity spec validation. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` | MODIFY | Ship the Antigravity spec change. |
| `.agent/workflows/sdd-task.md` | MODIFY | Update Antigravity mapping instructions. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` | MODIFY | Ship the Antigravity mapping change. |
| `.agents/skills/sdd-spec/SKILL.md` | MODIFY | Update Codex spec validation. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` | MODIFY | Ship Codex spec validation. |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY | Update Codex decomposition. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` | MODIFY | Ship Codex coverage rules. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new Python imports required for these edits.

### Existing Signatures to Use

- `def check_graph(index_path: Path, root: Path) -> GraphReport` — `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:591`.
- `def is_protected_agent_config(path: str) -> bool` — `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22`.

Preserve the planning steps in `.claude/commands/sdd-task.md:474-481,528-536` and `.claude/commands/sdd-spec.md:683-710`. Host-protected verification is specified by `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:752-762`.

### Does NOT Exist

- No planning enforcement for §5 ownership currently exists. Do not overload the validation contract.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-spec/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py#is_protected_agent_config"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs test_mapping_matrix to check the authoring examples from TASK-6865. Needs registered spec criteria invocation and wheel scenarios from TASK-6868. Needs new numbered §5, Covers line and index schema from TASK-6869.

### Key Constraints

Preserve unrelated instructions and host-specific differences. Match installed behavior and avoid overwriting whole procedures from another host.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:369` and §6. Base checked at `ecbe0f8d46`.
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md:683` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md:531` — one exact anchor.
- `.agent/workflows/sdd-spec.md:687` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md:687` — one exact anchor.
- `.agent/workflows/sdd-task.md:527` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md:527` — one exact anchor.
- `.agents/skills/sdd-spec/SKILL.md:159` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md:159` — one exact anchor.
- `.agents/skills/sdd-task/SKILL.md:213` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md:213` — one exact anchor.

## Implementation Blueprint

### Steps (in order)

1. Update each source and packaged procedure at the verified anchor. Require the criteria command before new-spec approval and make its three exit outcomes explicit so invalid text cannot pass.
2. Describe task decomposition from the current criteria report, writing one Covers line, canonical acceptance_criteria and reviewed digest. Enable the required header only for new ordinary feature indexes when the complete capability ships.
3. Keep existing indexes and unrelated keys intact, preserve validation_contract and test_contract generation, and require graph success before commit. Explain how to review revisions rather than silently restamping them.
4. Verify host-owned Claude changes against the paired assets and check each source/installed pair for the same behavior. Use existing host syntax and preserve unrelated procedure instructions.
5. Exercise the authoring examples with the test_mapping_matrix cases and inspect the resulting canonical lists so host handoffs cannot silently diverge.

### Host-applied verification only

The host owns the protected sources. Do not write, stage or claim them as coder targets. Before dispatch the host must apply the corresponding contract from the paired block below. Verify each anchor and compare the affected behavior after application. Record missing host work as outstanding.

- `.claude/commands/sdd-spec.md:683` — anchor `parrot sdd spec ladder sdd/specs/<feature-name>.spec.md` (one exact occurrence). Verify against `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md`.
- `.claude/commands/sdd-task.md:531` — anchor `parrot sdd task graph sdd/tasks/index/<feature-slug>.json` (one exact occurrence). Verify against `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md`.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md:683)
# occurrences: 1 (verified: grep -Fxc -- 'parrot sdd spec ladder sdd/specs/<feature-name>.spec.md' packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md)
parrot sdd spec ladder sdd/specs/<feature-name>.spec.md
Run `parrot sdd spec criteria <spec> --json` on new features before approval. Keep numbered IDs stable across edits and retire removed IDs. Show line-specific findings. Exit 1 requires fixing §5 and exit 2 requires correcting the input. Preserve the ladder, consequence and publication checks.
# FILL IN: Align the host approval instructions and distinguish legacy specs — bounded by AC1
```

**Why** — Spec validation must catch missing IDs at authoring time.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md:531)
# occurrences: 1 (verified: grep -Fxc -- 'parrot sdd task graph sdd/tasks/index/<feature-slug>.json' packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md)
parrot sdd task graph sdd/tasks/index/<feature-slug>.json
For new ordinary features, write one Covers line per task and copy its canonical IDs into acceptance_criteria. Use acceptance_contract required and the validated acceptance_contract_sha. Recheck both directions with the task graph. Review changed statements before refreshing the digest. Preserve legacy headers and independent validation contracts. Skip brief and hotfix indexes.
# FILL IN: Place the header and task rules alongside decomposition and graph checks — bounded by AC3
```

**Why** — Make assignment review explicit before the graph is committed.

### `.agent/workflows/sdd-spec.md` (MODIFY)

```text
# Anchor (verified: .agent/workflows/sdd-spec.md:687)
# occurrences: 1 (verified: grep -Fxc -- 'parrot sdd spec ladder sdd/specs/<feature-name>.spec.md' .agent/workflows/sdd-spec.md)
parrot sdd spec ladder sdd/specs/<feature-name>.spec.md
Run `parrot sdd spec criteria <spec> --json` on new features before approval. Keep numbered IDs stable across edits and retire removed IDs. Show line-specific findings. Exit 1 requires fixing §5 and exit 2 requires correcting the input. Preserve the ladder, consequence and publication checks.
# FILL IN: Align the host approval instructions and distinguish legacy specs — bounded by AC1
```

**Why** — Spec validation must catch missing IDs at authoring time.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md:687)
# occurrences: 1 (verified: grep -Fxc -- 'parrot sdd spec ladder sdd/specs/<feature-name>.spec.md' packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md)
parrot sdd spec ladder sdd/specs/<feature-name>.spec.md
Run `parrot sdd spec criteria <spec> --json` on new features before approval. Keep numbered IDs stable across edits and retire removed IDs. Show line-specific findings. Exit 1 requires fixing §5 and exit 2 requires correcting the input. Preserve the ladder, consequence and publication checks.
# FILL IN: Align the host approval instructions and distinguish legacy specs — bounded by AC1
```

**Why** — Spec validation must catch missing IDs at authoring time.

### `.agent/workflows/sdd-task.md` (MODIFY)

```text
# Anchor (verified: .agent/workflows/sdd-task.md:527)
# occurrences: 1 (verified: grep -Fxc -- 'parrot sdd task graph sdd/tasks/index/<feature-slug>.json' .agent/workflows/sdd-task.md)
parrot sdd task graph sdd/tasks/index/<feature-slug>.json
For new ordinary features, write one Covers line per task and copy its canonical IDs into acceptance_criteria. Use acceptance_contract required and the validated acceptance_contract_sha. Recheck both directions with the task graph. Review changed statements before refreshing the digest. Preserve legacy headers and independent validation contracts. Skip brief and hotfix indexes.
# FILL IN: Place the header and task rules alongside decomposition and graph checks — bounded by AC3
```

**Why** — Make assignment review explicit before the graph is committed.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md:527)
# occurrences: 1 (verified: grep -Fxc -- 'parrot sdd task graph sdd/tasks/index/<feature-slug>.json' packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md)
parrot sdd task graph sdd/tasks/index/<feature-slug>.json
For new ordinary features, write one Covers line per task and copy its canonical IDs into acceptance_criteria. Use acceptance_contract required and the validated acceptance_contract_sha. Recheck both directions with the task graph. Review changed statements before refreshing the digest. Preserve legacy headers and independent validation contracts. Skip brief and hotfix indexes.
# FILL IN: Place the header and task rules alongside decomposition and graph checks — bounded by AC3
```

**Why** — Make assignment review explicit before the graph is committed.

### `.agents/skills/sdd-spec/SKILL.md` (MODIFY)

```text
# Anchor (verified: .agents/skills/sdd-spec/SKILL.md:159)
# occurrences: 1 (verified: grep -Fxc -- '   - tests and acceptance criteria' .agents/skills/sdd-spec/SKILL.md)
   - tests and acceptance criteria
Run `parrot sdd spec criteria <spec> --json` on new features before approval. Keep numbered IDs stable across edits and retire removed IDs. Show line-specific findings. Exit 1 requires fixing §5 and exit 2 requires correcting the input. Preserve the ladder, consequence and publication checks.
# FILL IN: Align the host approval instructions and distinguish legacy specs — bounded by AC1
```

**Why** — Spec validation must catch missing IDs at authoring time.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md:159)
# occurrences: 1 (verified: grep -Fxc -- '   - tests and acceptance criteria' packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md)
   - tests and acceptance criteria
Run `parrot sdd spec criteria <spec> --json` on new features before approval. Keep numbered IDs stable across edits and retire removed IDs. Show line-specific findings. Exit 1 requires fixing §5 and exit 2 requires correcting the input. Preserve the ladder, consequence and publication checks.
# FILL IN: Align the host approval instructions and distinguish legacy specs — bounded by AC1
```

**Why** — Spec validation must catch missing IDs at authoring time.

### `.agents/skills/sdd-task/SKILL.md` (MODIFY)

```text
# Anchor (verified: .agents/skills/sdd-task/SKILL.md:213)
# occurrences: 1 (verified: grep -Fxc -- '7. Validate the task graph and report complexity:' .agents/skills/sdd-task/SKILL.md)
7. Validate the task graph and report complexity:
For new ordinary features, write one Covers line per task and copy its canonical IDs into acceptance_criteria. Use acceptance_contract required and the validated acceptance_contract_sha. Recheck both directions with the task graph. Review changed statements before refreshing the digest. Preserve legacy headers and independent validation contracts. Skip brief and hotfix indexes.
# FILL IN: Place the header and task rules alongside decomposition and graph checks — bounded by AC3
```

**Why** — Make assignment review explicit before the graph is committed.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md:213)
# occurrences: 1 (verified: grep -Fxc -- '7. Validate the task graph and report complexity:' packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md)
7. Validate the task graph and report complexity:
For new ordinary features, write one Covers line per task and copy its canonical IDs into acceptance_criteria. Use acceptance_contract required and the validated acceptance_contract_sha. Recheck both directions with the task graph. Review changed statements before refreshing the digest. Preserve legacy headers and independent validation contracts. Skip brief and hotfix indexes.
# FILL IN: Place the header and task rules alongside decomposition and graph checks — bounded by AC3
```

**Why** — Make assignment review explicit before the graph is committed.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md` — Align the host approval instructions and distinguish legacy specs (AC1).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` — Place the header and task rules alongside decomposition and graph checks (AC3).
- [ ] `.agent/workflows/sdd-spec.md` — Align the host approval instructions and distinguish legacy specs (AC1).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-spec.md` — Align the host approval instructions and distinguish legacy specs (AC1).
- [ ] `.agent/workflows/sdd-task.md` — Place the header and task rules alongside decomposition and graph checks (AC3).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` — Place the header and task rules alongside decomposition and graph checks (AC3).
- [ ] `.agents/skills/sdd-spec/SKILL.md` — Align the host approval instructions and distinguish legacy specs (AC1).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-spec/SKILL.md` — Align the host approval instructions and distinguish legacy specs (AC1).
- [ ] `.agents/skills/sdd-task/SKILL.md` — Place the header and task rules alongside decomposition and graph checks (AC3).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` — Place the header and task rules alongside decomposition and graph checks (AC3).

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC16

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC1** The criteria CLI reads only §5, emits ordered IDs, text, checked state and source lines, and returns 0/1/2 for the documented cases.
- [ ] **AC2** AC1, AC-1 and AC01 canonicalize identically. Collisions, zero, malformed IDs, unnumbered criteria, empty sections and placeholders fail. Formatting and checked state leave the digest stable. Changed text invalidates it.
- [ ] **AC3** New ordinary feature indexes and tasks agree on stable IDs. Graph checking rejects uncovered, unknown, missing, duplicate, inconsistent and stale ownership with actionable diagnostics.
- [ ] **AC4** Legacy acceptance checks only warn. No automatic migration or repair occurs. Existing validation, brief and hotfix paths retain behavior.
- [ ] **AC16** All three source and installed workflows agree on the new contracts. CLI help, §4 tests and the isolated wheel scenario pass with no added dependency or undeclared public surface.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_task_graph.py::test_host_protected_verification_reference_passes_graph -q`
- `pytest tests/sdd_scripts/test_check_task_graph.py::test_missing_validation_commands_error_when_required -q`

## Test Specification

Exercise the targeted regression commands and the following observable case. Exercise the authoring examples with the test_mapping_matrix cases and inspect the resulting canonical lists so host handoffs cannot silently diverge.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6870
- Feature: sdd-acceptance
- Implementation SHA: dd08ce2b1c12839d3d9e261f1dbe26d474fc6577
- Closed at (UTC): 2026-12-29T15:09:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | host copy of packaged sdd-spec.md and sdd-task.md into .claude/commands, then tests/sdd_scripts/test_check_asset_sync.py and test_necessity_ladder_contract.py::TestNecessityLadderContract::test_sdd_spec_twins_carry_the_gate |
| known_red | test_spec_template_has_ladder_sections fails: TASK-6869 removed a line from sdd/templates/spec.md (still on origin/dev) |
| seat | host session (sdd-start), self-reviewed |
