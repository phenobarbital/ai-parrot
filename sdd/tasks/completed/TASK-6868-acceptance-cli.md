# TASK-6868: Mount acceptance commands and exercise installed-wheel dispatch

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6862, TASK-6866, TASK-6867
**Assigned-to**: unassigned

---

## Context

The SDD wheel must expose every documented noun and verb with the same argument and exit semantics as local development. See §2 and §3 M5 of the approved spec.

## Scope

**Ladder**: R7 · reuses Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) · est. 190 LOC for M5 across all its tasks.

- Register spec criteria and converge verbs.
- Register installed command scenarios.

**NOT in scope** — No change to the generic dispatcher, manifest or installed helper implementations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Register spec criteria and converge verbs. |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Register installed command scenarios. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new Python imports required for these edits.

### Existing Signatures to Use

- `VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]` — `packages/ai-parrot/src/parrot/sdd/cli.py:299`.
- `class Scenario — prepare, placeholders, stdin, expect_exit and expect_stdout` — `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:387`.
- `SCENARIOS: dict[str, Scenario]` — `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:439`.
- `def _seed_feature(clone: Path) -> None` — `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:134`.

Follow `packages/ai-parrot/src/parrot/sdd/cli.py:445-461` and `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:798-823` for prefix dispatch and invocation enumeration. Exercise the seed at lines 134-163 only in private clones.

### Does NOT Exist

- No registered criteria or converge helper scenarios exist. Keep the existing dispatcher.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#_seed_feature",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#Scenario",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SCENARIOS"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Needs check_spec_criteria.main for spec criteria from TASK-6862. Needs converge.main for read-only check from TASK-6866. Needs the wired apply command and validated request from TASK-6867.

### Key Constraints

Preserve the §3 interface names, §7 dependency boundary and §5 exclusions. Use temporary data for mutable test inputs.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:369` and §6. Base checked at `ecbe0f8d46`.
- `packages/ai-parrot/src/parrot/sdd/cli.py:299` — one exact anchor.
- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:464` — one exact anchor.

## Implementation Blueprint

### Steps (in order)

1. Extend the existing registry entries using the exact module names and prefixes from §3 M5. Preserve the lazy mount mechanism so help and error handling work uniformly.
2. Add both helper keys to the foreign-repository scenario mapping. Seed bounded inputs for the documented invocations and isolate all effects in private clones. For missing input exercise controlled refusals and require no traceback.
3. Confirm help and exit propagation for all three verbs. Run the existing installed-wheel scenario at merge tier once the host procedures document these invocations.

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)

```python
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/cli.py:299)
# occurrences: 1 (verified: grep -Fxc -- 'VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {' packages/ai-parrot/src/parrot/sdd/cli.py)
# VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {
# In the existing "spec" mapping add this verb.
"criteria": ("check_spec_criteria", (), "Validate numbered acceptance criteria in a spec."),
# In the top-level VERBS mapping add a peer noun.
"converge": {
    "check": ("converge", ("check",), "Report evidence for each acceptance criterion."),
    "apply": ("converge", ("apply",), "Apply a current blocked acceptance plan on the host."),
},
```

**Why** — The existing registry injects the prefix into main and propagates the exit code. Keep one spec noun.

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)

```python
# Anchor (verified: packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:464)
# occurrences: 1 (verified: grep -Fxc -- '    "check_spec_ladder": Scenario(prepare=_seed_feature, placeholders={"<feature-name>": SLUG}),' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py)
#     "check_spec_ladder": Scenario(prepare=_seed_feature, placeholders={"<feature-name>": SLUG}),
# Insert sibling SCENARIOS entries beside the ladder helper.
"check_spec_criteria": Scenario(
    prepare=_seed_numbered_feature,
    placeholders={"<spec>": f"sdd/specs/{SLUG}.spec.md", "<feature-name>": SLUG},
),
"converge": Scenario(
    prepare=_seed_feature,
    stdin=lambda clone: "{}",
    expect_exit=(2,),
    placeholders={"<FEAT>": FEAT, "<digest>": "0" * 64, "<worktree>": "<repo>", "<base-checkout>": "<repo>"},
),
# Add this private fixture above SCENARIOS. Match the actual documented argv for each invocation.
def _seed_numbered_feature(clone: Path) -> None:
    """Prepare a fresh numbered feature with a private origin."""
    _seed_feature(clone)
    # FILL IN: append valid §5 to the example spec and verify the rendered path — bounded by AC1 and AC16
```

**Why** — The installed-wheel harness selects one stdin callback per module. Both converge commands must reject the empty object without a traceback. Prove successful check and stale apply separately in the workflow tests.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/cli.py` — Check help, argument order, clean JSON and unchanged neighboring entries (AC16).
- [ ] `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` — Exercise real installed invocations with private temporary data and explicit expected exits (AC16).

## Acceptance Criteria

Covers: AC1, AC8, AC9, AC16

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC1** The criteria CLI reads only §5, emits ordered IDs, text, checked state and source lines, and returns 0/1/2 for the documented cases.
- [ ] **AC8** Same inputs yield the same report. Invalid, stale or unsafe inputs return 2 or 3 without tasks or completion. A changed HEAD, mapping or evidence invalidates prior confirmation.
- [ ] **AC9** A dry run and the check verb perform no acceptance mutations, reservations, issue writes or retry increments. No extra reviewer, provider or worker check runs.
- [ ] **AC16** All three source and installed workflows agree on the new contracts. CLI help, §4 tests and the isolated wheel scenario pass with no added dependency or undeclared public surface.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py::test_sdd_cli_mounts_every_helper -q`

## Test Specification

Use the test cases and fixtures in the file blocks above. Confirm help and exit propagation for all three verbs. Run the existing installed-wheel scenario at merge tier once the host procedures document these invocations.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6868
- Feature: sdd-acceptance
- Implementation SHA: 3956d55a8802b7b157c42f7b7cc921990b5be51d
- Closed at (UTC): 2026-12-29T14:45:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=package index access for uv build |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 215s · Tokens: 112022 |
