# TASK-6896: Make templates self-contained and fixtures synthetic

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6888, TASK-6892
**Assigned-to**: unassigned

## Context

Templates currently require private findings and a compatibility test reads ignored state from the checkout.

## Scope

**Ladder**: R6 · reuses existing command text and the primary-checkout idiom · est. ~0 LOC

- Replace external evidence requirements and update intake promotion so a clean checkout suffices.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/templates/proposal.md` | MODIFY | Replace external findings links and raw-source dependencies |
| `sdd/templates/spec.md` | MODIFY | Put the self-sufficiency rule beside design research |
| `sdd/templates/task.md` | MODIFY | Require inline evidence in task context |
| `sdd/templates/intake.procedure.md` | MODIFY | Move intake staging, promotion and resume together |
| `sdd/templates/intake.schema.json` | MODIFY | Correct the intake description |
| `sdd/templates/state.schema.json` | MODIFY | Correct state and raw_path descriptions |
| `tests/sdd_scripts/test_intake_templates.py` | MODIFY | Replace ignored-file discovery with synthetic compatibility checks |
| `tests/sdd_scripts/test_proposal_parallel.py` | MODIFY | Use synthetic shared source paths in both lane fixtures |
| `tests/sdd_scripts/test_design_research_templates.py` | MODIFY | Pin the rule in all three authoring templates |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Keep the existing jsonschema.Draft7Validator and _old_state_schema helper.

### Existing Signatures to Use

- `tests/sdd_scripts/test_intake_templates.py:83` — `def intake_state_sample() -> dict`
- `tests/sdd_scripts/test_intake_templates.py:197` — `def test_existing_state_files_still_validate(state_schema: dict) -> None`
- `tests/sdd_scripts/test_intake_templates.py:115` — `def _old_state_schema(new: dict) -> dict`
- `tests/sdd_scripts/test_proposal_parallel.py:308` — `def test_state_parallel_optional(schema_validator)`
- `tests/sdd_scripts/test_proposal_parallel.py:381` — `def test_state_lane_record_shape(schema_validator)`
- `tests/sdd_scripts/test_design_research_templates.py:32` — `def sample_suggestions() -> dict`
- `tests/sdd_scripts/test_design_research_templates.py:77` — `def test_task_template_has_blueprint_section() -> None`
- `tests/sdd_scripts/test_design_research_templates.py:84` — `def test_spec_template_has_skeleton_and_section_9() -> None`

### Does NOT Exist

- No tracked historical state samples are required. No new schema version is authorized.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/templates/proposal.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/spec.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/task.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/intake.procedure.md",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/intake.schema.json",
      "action": "MODIFY"
    },
    {
      "path": "sdd/templates/state.schema.json",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_intake_templates.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_proposal_parallel.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_design_research_templates.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:tests/sdd_scripts/test_intake_templates.py#intake_state_sample",
    "sym:tests/sdd_scripts/test_intake_templates.py#test_existing_state_files_still_validate",
    "sym:tests/sdd_scripts/test_intake_templates.py#_old_state_schema",
    "sym:tests/sdd_scripts/test_proposal_parallel.py#test_state_parallel_optional",
    "sym:tests/sdd_scripts/test_proposal_parallel.py#test_state_lane_record_shape",
    "sym:tests/sdd_scripts/test_design_research_templates.py#sample_suggestions",
    "sym:tests/sdd_scripts/test_design_research_templates.py#test_task_template_has_blueprint_section",
    "sym:tests/sdd_scripts/test_design_research_templates.py#test_spec_template_has_skeleton_and_section_9"
  ]
}
```

## Implementation Notes

TASK-6888 fixes the shared path returned by research_root. TASK-6892 sets the .intake directory and pruning contract used in intake instructions.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Replace external evidence requirements and update intake promotion so a clean checkout suffices.
2. Update schema descriptions without changing identifiers or validation rules to preserve backward compatibility.
3. Validate synthetic old and new records without consulting ignored data. Check proposal, spec and task template contracts.

### `sdd/templates/proposal.md` (MODIFY)

```text
# sdd/templates/proposal.md:22 · occurrences: 1 (grep -Fc)
# Anchor: research_state:
Restate each necessary fact inline. Leave out customer names, email addresses and data rows.
A local research path is optional audit information. Readers must be able to proceed without it.

# FILL IN: AC6 rewrite frontmatter, audit links, origin, findings and reproducibility
# table. Keep each claim and its minimal sanitized evidence together.
```

**Why** — A proposal must remain reviewable in a fresh clone.

### `sdd/templates/spec.md` (MODIFY)

```text
# sdd/templates/spec.md:424 · occurrences: 1 (grep -Fc)
# Anchor: > · Transcript: `sdd/state/<FEAT-ID>/design_research/`
Restate each necessary fact inline. Leave out customer names, email addresses and data rows.
A local research path is optional audit information. Readers must be able to proceed without it.
# Replace the transcript citation with an inline disposition and rationale.
```

**Why** — A spec must carry every implementation decision into the public checkout.

### `sdd/templates/task.md` (MODIFY)

```text
# sdd/templates/task.md:13 · occurrences: 1 (grep -Fc)
# Anchor: ## Context
Restate each necessary fact inline. Leave out customer names, email addresses and data rows.
A local research path is optional audit information. Readers must be able to proceed without it.
```

**Why** — The worker may have no access to the author’s local files.

### `sdd/templates/intake.procedure.md` (MODIFY)

```text
# sdd/templates/intake.procedure.md:34 · occurrences: 1 (grep -Fc)
# Anchor: STAGE="sdd/state/.intake/<slug>-${RUN_ID}"
COMMON=$(git rev-parse --path-format=absolute --git-common-dir) || exit 1
PRIMARY=$(cd "$COMMON/.." && pwd -P) || exit 1
RESEARCH="$PRIMARY/.parrot/research"
CHECKOUT=$(git rev-parse --show-toplevel) || exit 1
SCRATCH="$CHECKOUT/artifacts/private"
# FILL IN: AC5 and AC18 reject symlinks before writing. Run git -C at the owning
# checkout with relative paths. Require ignored and untracked destinations.
# Stop on unsafe paths or Git failure. Create disposable run directories exclusively.
# Retain handoff and audit evidence in shared storage from the start.

STAGE="$RESEARCH/.intake/<slug>-$RUN_ID"
# Update source.raw_path and pending rename. Move just this run to the feature intake
# directory without replacement. Preserve both sides on conflict and warn. Resume the
# selected intake without depending on scratch or staging it.
```

**Why** — The pruner and resume protocol must agree on directory ownership.

### `sdd/templates/intake.schema.json` (MODIFY)

```text
# sdd/templates/intake.schema.json:5 · occurrences: 1 (grep -Fc)
# Anchor: "description": "One file per intake run: sdd/state/.intake/<slug>-<RUN_ID>/intake.json, promoted to sdd/state/<FEAT-ID>/intake/intake.json by /sdd-spec §6 (FEAT-577).",
# Update description only. Use .parrot/research/.intake/<slug>-<RUN_ID>/intake.json
# and .parrot/research/<FEAT-ID>/intake/intake.json in the primary checkout.
```

**Why** — Schema identifiers and value constraints stay stable for existing records.

### `sdd/templates/state.schema.json` (MODIFY)

```text
# sdd/templates/state.schema.json:53 · occurrences: 1 (grep -Fc)
# Anchor: "description": "sdd/state/<FEAT-ID>/source.md, or sdd/state/.intake/<slug>-<RUN_ID>/source.md in /sdd-spec intake mode (FEAT-577)"
# Describe .parrot/research/<FEAT-ID>/state.json and source.md in that directory
# or in the selected shared intake run. Preserve $id and the accepted document shape.
```

**Why** — Path examples change without a state schema migration.

### `tests/sdd_scripts/test_intake_templates.py` (MODIFY)

```python
# tests/sdd_scripts/test_intake_templates.py:197 · occurrences: 1 (grep -Fc)
# Anchor: def test_existing_state_files_still_validate(state_schema: dict) -> None:
# Update intake_state_sample.raw_path.
def test_existing_state_files_still_validate(state_schema: dict) -> None:
    """A synthetic record accepted by the prior schema is still accepted."""
    # FILL IN: AC6 build a valid feature-scoped sample in memory. Assert both
    # Draft7Validator(_old_state_schema(state_schema)) and the current validator
    # accept it. Retain null intake coverage. Remove globbing and conditional skips.
```

**Why** — An ignored local file can contain operator data and cannot be a test fixture.

### `tests/sdd_scripts/test_proposal_parallel.py` (MODIFY)

```python
# tests/sdd_scripts/test_proposal_parallel.py:308 · occurrences: 1 (grep -Fc)
# Anchor: def test_state_parallel_optional(
# tests/sdd_scripts/test_proposal_parallel.py:381 · occurrences: 1 (grep -Fc)
# Anchor: def test_state_lane_record_shape(
# Substitute the shared raw_path in both synthetic state records.
"source": {"kind": "inline", "raw_path": ".parrot/research/FEAT-123/source.md"},
```

**Why** — Both branches should exercise the current source layout.

### `tests/sdd_scripts/test_design_research_templates.py` (MODIFY)

```python
# tests/sdd_scripts/test_design_research_templates.py:39 · occurrences: 1 (grep -Fc)
# Anchor: "title": "Stage output under sdd/state",
# Update sample_suggestions to describe shared staging.
# FILL IN: AC6 extend the template checks to require inline evidence and redaction
# while keeping skeleton, section numbering and blueprint assertions.
```

**Why** — The rule must survive future template changes.

### FILL IN checklist

- [ ] `proposal.md` — Replace external findings links and raw-source dependencies. Check AC5, AC6, AC18 as applicable.
- [ ] `intake.procedure.md` — Move intake staging, promotion and resume together. Check AC5, AC6, AC18 as applicable.
- [ ] `test_intake_templates.py` — Replace ignored-file discovery with synthetic compatibility checks. Check AC5, AC6, AC18 as applicable.
- [ ] `test_design_research_templates.py` — Pin the rule in all three authoring templates. Check AC5, AC6, AC18 as applicable.

## Acceptance Criteria

Covers: AC5, AC6, AC18

- [ ] Authoring templates require inline facts and redaction. Findings links and raw transcript dependencies are gone.
- [ ] Intake promotion and resume stay shared, collision safe and independent of scratch.
- [ ] Compatibility tests run without private state or skips.

## Validation Commands

- `pytest tests/sdd_scripts/test_intake_templates.py -q`
- `pytest tests/sdd_scripts/test_proposal_parallel.py -q`
- `pytest tests/sdd_scripts/test_design_research_templates.py -q`

## Test Specification

Validate synthetic old and new records without consulting ignored data. Check proposal, spec and task template contracts. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6896
- Feature: private-sdd-research
- Implementation SHA: 79b2c0f13911ade8c4d11706e6c3dae912785e77
- Closed at (UTC): 2026-12-30T02:30:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 511s · Tokens: n/a |
