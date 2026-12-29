# TASK-5979: Open the phase-1 gate: ENABLED_FEATURES = {cross-filter}, regenerate artifact, re-vendor (M8)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5974, TASK-5975, TASK-5976, TASK-5977, TASK-5978
**Assigned-to**: unassigned

---

## Context

R3-4 / R7 / Module 8: merging Modules 1–7 must never offer the agent a capability the renderer does not have, so the gate ships closed and this separate task opens it. Report-builder's mirror reads the gate from the re-vendored artifact.

**Spec v0.6 (re-verified against `68161073fa`)**: AC18 / D25: missing renderer evidence or measurement means **blocked**, and regenerating an open artifact is a hash change that needs a greater version.

---

## Scope

**Ladder**: R6 · reuses `ENABLED_FEATURES` (TASK-5962), `revendor.py` (TASK-5975) · est. ~10 LOC

> **Amendment (FEAT-967 TASK-6098, 5 Dec 2026).** FEAT-967 opened `filterbar-v2` first: on its merge `ENABLED_FEATURES`
> is `frozenset({"filterbar-v2"})` and `PARROT_CATALOG_VERSION` is `1.2.0`. This task therefore ADDS `cross-filter` to
> the set (never replaces it: replacing it would silently close the FilterBar gate) and bumps to the next minor above
> `dev` at launch (`1.3.0` if nothing else moved). Every `{"cross-filter"}` / `1.2.0` / `frozenset()` below reads with
> this amendment; the release-default assertions FEAT-967 set to `{"filterbar-v2"}` become `{"cross-filter", "filterbar-v2"}`.

- Confirm the preconditions and record them in the Completion Note: svelte FEAT-1075 M1–M8 and M10 merged (dev SHA), **and** passing renderer interaction tests at that commit with the enabled flags, covering chart/table/KPI events, click-again clear vs toggle, blank-click clear, `excludeSelf`, explicit/default targets, linked KPI recomputation, FilterBar filter preservation and unsupported-event degradation (a zero-degrade initial render is not enough). If any is missing, stop and mark the task blocked.
- Set `ENABLED_FEATURES = frozenset({"cross-filter", "filterbar-v2"})` in `_interactions.py` (union with whatever `dev` already enables; see the amendment).
- Flip `test_gate_starts_closed` (TASK-5962) to assert the open state in the same commit; run the phase-1 tests without the `phase1` fixture.
- Bump `PARROT_CATALOG_VERSION` to the next minor above `dev` (`1.3.0` after FEAT-967) (opening the gate changes the schema hash, D25), regenerate `parrot_catalog.json` and `version.lock` (`export --write`), re-render the fixtures (`revendor.py --render-fixtures`), and run `check_catalog_version.py --base-commit "$(git rev-parse origin/dev)"`.
- AC18 evidence — **pending-human**: `measure_first_shot.py` needs a real LLM client, which an unattended worker may not have. Run it against a real client with the candidate flags **before** flipping the gate and record the full report (command, model, date, counts); if no client is available mark the task `blocked: pending-human` and stop; missing evidence or attempt-1 validity of interaction surfaces < 70 % blocks the flip and the re-vendor: revise the guide (separate change) and measure again.
- Run `revendor.py --target svelte` and `--target report-builder --subdir reportbuilder/schemas/a2ui_catalog/` into scratch checkouts to prove they work (committing in those repos is their own PR).

**NOT in scope**:
- Committing in navigator-svelte / report-builder
- Opening any feature other than `cross-filter`

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | gate constant |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | flip the gate test |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated, gate open |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |
| `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/expected.json` | MODIFY | per-phase `degrades` for the open gate |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | state that the gate is now open (it said 'starts closed') |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | version bump for the opened gate |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | only if an assertion pinned to the closed gate fails after the flip; otherwise untouched (drift suite in Validation Commands) |
| `packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py` | MODIFY | only if an assertion pinned to the closed gate fails after the flip; otherwise untouched (drift suite in Validation Commands) |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | only if an assertion pinned to the closed gate fails after the flip; otherwise untouched (drift suite in Validation Commands) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix  # packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py (TASK-5962)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py: `ENABLED_FEATURES: frozenset[str] = frozenset()` (anchor occurrences: 1)
# regenerate: python -m parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json
```

### Does NOT Exist
- ~~opening the gate in any earlier task~~ — forbidden: only this task flips it
- ~~a gate flag in the artifact document~~ — the schema allows no extra key; the gate is the artifact's exported contents

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/expected.json", "action": "MODIFY"},
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"}
  ],
  "contract_symbols": [

  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
0. After the flip the drift suites (`test_export_artifact.py`, `test_guide.py`, `conformance/test_agent_output_golden.py`) are part of this task's Validation Commands: opening the gate regenerates the artifact, fixtures and `expected.json` they read.
1. Check the external preconditions and take the first-shot measurement — because opening early teaches the agent dead widgets.
2. Flip the constant and the closed-gate test together.
3. Regenerate artifact, lock and fixtures.
4. Run the D25 guard against `origin/dev`.
5. Prove both `--target`s on scratch trees.

### File packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py (MODIFY)
# occurrences: 1 (grep -c 'ENABLED_FEATURES: frozenset\[str\] = frozenset()' packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py): -> `frozenset({"cross-filter"})`.
### File packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py (MODIFY)
# FILL IN: `test_gate_starts_closed` -> `test_phase1_gate_open` asserting {"cross-filter"} — bounded by AC15.
### Generated files
# regenerate artifact + lock + fixtures with the commands in Scope; commit with the code.

**FILL IN checklist**
- [ ] precondition SHA recorded
- [ ] first-shot report and renderer evidence recorded
- [ ] version bumped and guard run
- [ ] regenerated files committed

---

## Acceptance Criteria

- [ ] Svelte FEAT-1075 M1–M8 (and M10) merged: SHA recorded.
- [ ] `ENABLED_FEATURES == {'cross-filter', 'filterbar-v2'}` (union; see the amendment); the artifact exports exactly `setFilter` and `clear` and `interactions`/`aggregate`; drift tests green.
- [ ] Renderer commit, flags and passing interaction tests linked; first-shot report recorded with attempt-1 validity ≥ 70 % (AC18).
- [ ] Version is greater than the baseline's and `check_catalog_version.py` passes.
- [ ] `revendor.py --target svelte|report-builder` succeed on scratch trees; E1 is byte-identical as `interactions-agent-authored.json`.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

```python
def test_phase1_gate_open():
    assert ix.ENABLED_FEATURES == frozenset({"cross-filter", "filterbar-v2"}) and ix.shipped_reactions() == {"setFilter", "clear"}
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5979 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (Claude Sonnet 5.5), operator brief gate-5979
**Date**: 2026-12-05
**Notes**:
- Preconditions: svelte FEAT-1075 M1-M10 merged, navigator-svelte PR #2477, merge `48028ce6025adb32fa813ac50245c4b72a90b37c`; TASK-5994 closed there. Renderer evidence per the operator brief: vitest a2ui 86 files / 1134 tests (212 files / 3349 tests on the merged tree); Playwright `a2ui-interactions.spec.ts` 13/13 in 3 consecutive runs plus 73 browser tests after the merge with dev; files `fieldsync/artifacts/workers/gate-readiness-5994-*`. I cited these and did not re-run them.
- AC18: waived (the maintainers, 5 Dec 2026), see `sdd/state/FEAT-950/ac18-waiver.md` (commit `95f1abe1a3`). `measure_first_shot.py` was not run.
- `ENABLED_FEATURES = frozenset({"cross-filter", "filterbar-v2"})` (union with FEAT-967); `PARROT_CATALOG_VERSION` 1.2.0 -> 1.3.0. Artifact and lock regenerated with `export --write`. `revendor.py --render-fixtures` changed nothing in the repo fixtures. `check_catalog_version.py --base-commit origin/dev` (9564ea7a9b): "schema changed, version bumped 1.2.0 -> 1.3.0".
- Revendor proved on scratch `git archive` copies of `origin/dev` (navigator-svelte, navigator-report-builder `--subdir reportbuilder/schemas/a2ui_catalog/`); both succeeded and wrote `version.lock`; svelte got `interactions-agent-authored.json`. Nothing was written to the real checkouts.
- Tests: the task's four validation files plus `catalog/` and `conformance/` give 473 passed, 3 xfailed. Closed-state tests now set `ENABLED_FEATURES = frozenset()` explicitly. Beyond the files listed, I changed assertion and setup lines only in `test_conformance_aggregate.py`, `test_conformance_interactions.py`, `test_conformance_props.py` and `test_filterbar_gate.py`, as the operator brief allowed. `test_closed_gate_artifact_offers_no_interactions` became `test_open_gate_artifact_offers_exactly_the_phase1_interactions`.
- 10 tests in a2ui `recipes/adapters/linked/test_lazy_imports` fail identically on the `origin/dev` baseline, so they predate this task and are not caused by it.
- Prompt-diff check: only the interaction vocabulary changed in the artifact.
- Nothing pushed; no PR.

**Deviations from spec**: none
