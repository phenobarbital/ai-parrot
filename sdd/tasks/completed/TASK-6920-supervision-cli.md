# TASK-6920: Mount the four supervision verbs

**Feature**: FEAT-1097 — SDD Worker Supervision (suspend the host when every worker is quiet)
**Spec**: `sdd/specs/sdd-supervision.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6919
**Assigned-to**: unassigned

## Context

M2 exposes the helper using the existing noun registry. Each subcommand passes a single fixed prefix to the helper.

## Scope

**Ladder**: R6 · reuses `VERBS` — verified: `packages/ai-parrot/src/parrot/sdd/cli.py:299` · est. ~8 LOC

- Insert the supervision mapping in VERBS before the coder noun.

**NOT in scope**: Changes to _mount, _UNMOUNTED, imports, tests or other commands.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Insert the supervision mapping in VERBS before the coder noun. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new imports. Use the existing registry and helper discovery.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/cli.py:299` defines `VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]`.
- `packages/ai-parrot/src/parrot/sdd/cli.py:455` defines `_mount(noun: click.Group, verb: str, module: str, prefix: tuple[str, ...], help_: str) -> None`. The registry imports the module lazily and calls `main([*prefix, *args])`.
- `packages/ai-parrot/tests/sdd/test_sdd_cli.py:276` compares mounted modules with all helpers exposing main minus `_UNMOUNTED`.

### Does NOT Exist

- There is no pre-existing supervision noun or alias.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#_mount",
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#_UNMOUNTED",
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#mounted_modules",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_cli.py#test_sdd_cli_mounts_every_helper"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6920",
  "spec_path": "sdd/specs/sdd-supervision.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "modify",
      "expected_sha256": "2d710b0f82d896a2011bf809542acc347de7052a8b9c29701b61a0c9c7a80e73",
      "planned_changes": "Insert the supervision mapping in VERBS before the coder noun.",
      "blocks": [
        "impl-supervision-cli-1"
      ]
    }
  ],
  "references": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "sha256": "2d710b0f82d896a2011bf809542acc347de7052a8b9c29701b61a0c9c7a80e73",
      "start_line": 428,
      "end_line": 435,
      "purpose": "VERBS insertion point"
    }
  ],
  "implementation_blocks": [
    "impl-supervision-cli-1"
  ],
  "acceptance_criteria": [
    "The four verbs use the exact prefixes and descriptions in M2.",
    "Each leaf help returns 0 and the complete mount test passes."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/sdd/test_sdd_cli.py::test_sdd_cli_mounts_every_helper",
      "-q"
    ]
  ]
}
```

## Implementation Notes

TASK-6919 supplies supervision.main, required by the mount test and lazy verb dispatch.

## Implementation Blueprint

### Steps (in order)

1. Insert the exact §3 registry entry immediately before the coder noun to reuse the existing lazy mount path.
2. Check all four help invocations to verify argument forwarding without arming a session.

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)

```python id=impl-supervision-cli-1
# BEFORE `    "coder": {` (packages/ai-parrot/src/parrot/sdd/cli.py:433, occurrences: 1 by `grep -Fxc`)
    "supervision": {
        "arm": ("supervision", ("arm",), "Arm the worker supervisor: suspend the host once every worker is quiet."),
        "status": ("supervision", ("status",), "Show whether the supervisor is armed and each worker's activity."),
        "cancel": ("supervision", ("cancel",), "Disarm the worker supervisor."),
        "watch": ("supervision", ("watch",), "Run the internal watcher for an owned arm launch."),
    },
```

**Why** — The existing wrapper translates argparse exits and keeps help side-effect free.

### FILL IN checklist

- [ ] Recheck the file hash at execution time and refresh a stale packet before delegation.
- [ ] Verify exactly one registry entry and no changes to adjacent nouns.

## Acceptance Criteria

Covers: AC15, AC19, AC20

- [ ] The four verbs use the exact prefixes and descriptions in M2.
- [ ] Each leaf help returns 0 and the complete mount test passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py::test_sdd_cli_mounts_every_helper -q`

## Test Specification

Invoke `parrot sdd supervision` with each of `arm`, `status`, `cancel` and `watch` followed by `--help`. Check exit 0 without running the underlying operation.

## Agent Instructions

1. Use the feature worktree provisioned by `sdd-start`. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-supervision.json`.
2. Recheck imports, anchors and target scope against the implementation checkout. Record the start through the SDD workflow.
3. Apply the blueprint, resolve every marked decision and run the checks above. Stage only declared changes.
4. Commit the implementation. Use `parrot sdd task finalize` with the implementation HEAD and actual completion evidence for closeout.

## Completion Note

- Task: TASK-6920
- Feature: sdd-supervision
- Implementation SHA: d28905ba01077e05a87e9a2578a2e9a265073f9c
- Closed at (UTC): 2026-12-31T02:09:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 114s · Tokens: unknown |
