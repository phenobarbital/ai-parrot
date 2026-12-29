# TASK-6098: Open the `filterbar-v2` gate — version bump, regenerated artifact and lock, re-vendor (M8)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6088, TASK-6089, TASK-6090, TASK-6091, TASK-6092, TASK-6093, TASK-6094, TASK-6095, TASK-6096
**Assigned-to**: operator-launched only

---

## Context

FEAT-950 D16: the catalog offers only what the renderer ships, and a separate, explicit task opens a gate. Until
this task runs, everything FEAT-967 built is merged behind a closed `filterbar-v2` gate and the committed
artifact is unchanged (AC2). This task opens the gate: it adds `filterbar-v2` to `ENABLED_FEATURES`, bumps the
catalog version (D25), regenerates the artifact and lock, flips the one release-default expectation and
re-vendors into navigator-svelte and report-builder. It may start **only** after the renderer half
(navigator-svelte FEAT-1078) has merged with the source normalisation, and after the parity cases P1–P12 pass on
both sides (prerequisites R and R2, spec §2 *Prerequisites and start rule*; Decisions
`filterbar-source-parity-before-activation`). Spec §3 Module 8, AC17.

---

## Scope

**Ladder**: M8 — R6 · reuses `ENABLED_FEATURES` (`_interactions.py:37`), `PARROT_CATALOG_VERSION` (`base.py:56`), `export --write`, `revendor.py` · est. ~5 LOC

- Add `"filterbar-v2"` to `ENABLED_FEATURES`, keeping every feature already enabled on `dev` at that moment (FEAT-950 TASK-5979 may have opened `cross-filter`).
- Bump `PARROT_CATALOG_VERSION` to the next minor above the version on `dev` when this task runs.
- Regenerate `catalog/parrot/spec/parrot_catalog.json` + `version.lock` with `python -m parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json`.
- Update only the production-default expectation in `test_filterbar_release_default`; keep the closed/open fixture tests and the immutable baseline `filterbar_gate_legacy.json` untouched; `test_release_artifact_matches_enabled_features` must pass against the regenerated artifact.
- Update the other release-default assertions that hard-code a closed gate (see *Spec gap* below) — the assertion lines only.
- Run `scripts/a2ui/revendor.py --target svelte --path <svelte checkout>` and `--target report-builder --path <rb checkout> --subdir <dir>`; those repositories commit the result in their own PRs.

**NOT in scope**: any behaviour change; changing `render_instructions` semantics; FEAT-950's own gate.

### Spec gap (reported by `/sdd-task`, not decided here)
Spec M8 names only `test_filterbar_release_default`, but four existing tests assert the production gate is empty
and will fail once `filterbar-v2` is enabled: `catalog/test_interactions.py:24` and `:107`,
`catalog/test_system_a_props.py:170`, `conformance/test_agent_output_golden.py:101`. They are release-default
assertions of the same kind, so this task updates those lines (to the actual production set) and nothing else in
those files. If FEAT-950 TASK-5979 has already rewritten them, update whatever they assert then.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `ENABLED_FEATURES` gains `filterbar-v2` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `PARROT_CATALOG_VERSION` bump |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | regenerated (never hand-edited) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | regenerated |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py` | MODIFY | `test_filterbar_release_default` only |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py` | MODIFY | release-default assertions `:24`, `:107` (spec gap) |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py` | MODIFY | release-default assertion `:170` (spec gap) |
| `packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py` | MODIFY | release-default assertion `:101` (spec gap) |

---

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` @ `b099654e9f` — **re-verify everything at launch time**: FEAT-950 TASK-5979 and other features may have moved these lines.

### Verified Imports
```python
# none new
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset()                       # :37 (TASK-5979 may make it {"cross-filter"})
_GATED_PROSE / render_instructions: `*` means "any feature enabled"   # :332, :344
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/map.py:42 — "⟦*|Map takes no `interactions` in this version. ⟧"
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py
PARROT_CATALOG_VERSION: Final[str] = "1.1.0"                          # :56
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
def main(argv=None) -> int   # :380 — --write PATH (writes the artifact and the sibling version.lock) / --check
# scripts/a2ui/check_catalog_version.py — D25 guard: a schema hash change needs a version bump
# scripts/a2ui/revendor.py — --target svelte|report-builder --path <checkout> [--subdir]; never runs git; refuses a
#   different svelte filterbar-derived.json (TASK-6096)
# tests asserting the production gate today:
#   catalog/test_interactions.py:24  `assert ix.ENABLED_FEATURES == frozenset() and ix.shipped_reactions() == frozenset()`
#   catalog/test_interactions.py:107 `assert ix.ENABLED_FEATURES == frozenset()`
#   catalog/test_system_a_props.py:170 `assert ix.ENABLED_FEATURES == frozenset()`
#   conformance/test_agent_output_golden.py:101 `assert _interactions.ENABLED_FEATURES == frozenset()`
```

### Does NOT Exist
- ~~A `filterbar-v2` entry in `FEATURE_REACTIONS`~~ — it adds no reaction; do not add one.
- ~~A tool that edits `parrot_catalog.json` by hand~~ — regenerate only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py#ENABLED_FEATURES",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#PARROT_CATALOG_VERSION",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#main"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Wildcard prose risk**: `render_instructions` keeps `⟦*|…⟧` when *any* feature is enabled. If `cross-filter` is still closed when this runs, enabling only `filterbar-v2` turns on Map's "Map takes no `interactions` in this version." sentence and may break FEAT-950's closed-gate checks (`test_closed_gate_artifact_offers_no_interactions`, `test_closed_gate_has_no_interaction_section`). Check this first. If it happens, **stop** and report it (Completion Note + operator) as a spec gap — do not change `render_instructions` or Map's prose in this task.
- The immutable baseline test pins its recorded flags/version and must still pass unchanged.
- Version (D25): bump above whatever `dev` has at launch; if FEAT-950's gate opened first, its bump already happened — go one minor higher.

---

## Implementation Blueprint

### Steps (in order)
1. Check the launch rule (Agent Instruction 1) and record the evidence — *why*: R and R2 are the only reason this task exists separately.
2. Run the wildcard-prose check (Key Constraints) — *why*: a silent change to other components' prose would be an unreviewed vocabulary change.
3. Edit `ENABLED_FEATURES` and the version — *why*: D16/D25.
4. Regenerate the artifact and lock; run `scripts/a2ui/check_catalog_version.py` as the D25 guard — *why*: the artifact is generated, never edited.
5. Update the release-default assertions; run the Validation Commands.
6. Re-vendor into the operator-provided svelte and report-builder checkouts; do not commit there.

### `catalog/parrot/_interactions.py` (MODIFY)
```python
# occurrences: 1 (verify: grep -c '^ENABLED_FEATURES: frozenset\[str\] = ' C/parrot/_interactions.py) — :37 at b099654e9f
ENABLED_FEATURES: frozenset[str] = frozenset({"filterbar-v2"})   # FILL IN: union with whatever dev already enables
```
### `catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verify: grep -c '^PARROT_CATALOG_VERSION: Final\[str\] = ' C/base.py) — :56 at b099654e9f
PARROT_CATALOG_VERSION: Final[str] = "1.2.0"   # FILL IN: next minor above dev's value at launch
```
### `tests/outputs/a2ui/catalog/test_filterbar_gate.py` (MODIFY)
```python
def test_filterbar_release_default():
    """Production default: the gate is open since TASK-6098."""
    assert "filterbar-v2" in ix.ENABLED_FEATURES
```

### FILL IN checklist
- [ ] the enabled set and the version; bounded by D25 and "keep FEAT-950's flags".
- [ ] the four spec-gap assertions; bounded by "assertion lines only".

---

## Acceptance Criteria

- [ ] AC17: the task ran only after FEAT-1078 merged and parity evidence satisfied R2; it opened `filterbar-v2`, bumped the version, regenerated artifact and lock, updated only release-default assertions and re-vendored; the immutable baseline and closed-state tests remain and pass; the commit message names the renderer merge SHA, the renderer test files and the parity evidence.
- [ ] AC2 second half: `export --check` (`test_committed_artifact_is_fresh`) passes with the new production configuration; the D25 guard passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_filterbar_gate.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_interactions.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/conformance/test_agent_output_golden.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py -q`

---

## Test Specification

No new tests. `test_filterbar_release_default` flips; `test_release_artifact_matches_enabled_features`,
`test_offered_off_is_byte_identical` and the closed/open fixture tests must pass unchanged.

---

## Agent Instructions

1. **Launch rule (operator, before anything else).** The operator launches this task only after navigator-svelte FEAT-1078 has merged to its dev and source-resolution parity cases pass against that revision; the commit message names the merge SHA, renderer test files and parity evidence. Concretely: FEAT-1078 merged to navigator-svelte `dev` **including the source normalisation with parity tests P1–P5, P10, P11** in `filter-sources.test.ts`; record (a) the svelte merge SHA, (b) that `filter-sources.test.ts`, `filter-state.test.ts`, the `FilterBar` and `filterbar-fixtures` tests and `schema-conformance.test.ts` pass at that SHA, and (c) that this repository's `test_source_resolution_parity` (P1–P12) passes with the same expectations, or that every disagreement is one of the two recorded in TASK-6092 (P11, P12). If any of this is missing, **stop**: leave the task `pending` (never close it `done-with-issues`) and tell the operator what is missing.
2. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`). The base must be a fresh `origin/dev` (other gates may have opened since the feature started).
3. Read the spec (§2 *Prerequisites and start rule*, M8); check TASK-6088 to TASK-6096 are `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
4. Re-verify the Codebase Contract at launch time (`grep -c` every anchor); fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src` for tests; never a full-suite pytest.
5. Mark `in-progress` in the index (set `started_at`), commit only that file.
6. Implement from the blueprint; run the Validation Commands; commit only the files this task lists, with a commit message naming the svelte merge SHA, the renderer test files and the parity evidence.
7. Re-vendor (`revendor.py --target svelte` / `--target report-builder`) into checkouts the operator provides; never run git there.
8. Close with `parrot sdd task close TASK-6098 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note (evidence, version chosen, re-vendor results), commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (operator-launched)
**Date**: 2026-12-05
**Commits**: `f10b41b533` (gate, version, artifact, tests), `6d6a78e587` (revendor.py guard fix + test)

**Launch evidence (Agent Instruction 1)**
- navigator-svelte FEAT-1078 merged: PR #2475, merge commit `f6a26548488ae0cc3238aa7ef2caa16dfd279b44` (2026-12-05); a2ui code identical to branch head `2aaf2ccb0`.
- Svelte parity P1-P5, P10, P11: `src/lib/components/agents/canvas/a2ui/parrot/filter-sources.test.ts` 15/15; vitest a2ui + reportbuilder + routes 268 files / 3863 tests; Playwright FilterBar specs 61 passed.
- ai-parrot P1-P12 (TASK-6092, `test_source_resolution_parity`): passes; P11/P12 divergences are the two recorded in TASK-6092.
- ai-parrot dev merged into the branch by the operator (`bcbf3af8e7`); the 38 a2ui-suite failures are pre-existing on dev `f74aa44732`, none in FEAT-967 areas.

**Result**
- `ENABLED_FEATURES = frozenset({"filterbar-v2"})` (cross-filter stays closed); `PARROT_CATALOG_VERSION` 1.1.0 -> **1.2.0** (dev `1cb42cc` still at 1.1.0).
- Artifact + `version.lock` regenerated with `export --write`; D25 guard passes against merge-base `6ccb279e5e` ("schema changed, version bumped 1.1.0 -> 1.2.0").
- Validation Commands: 109 passed, and 116 passed / 3 xfailed. Immutable baseline and closed/open fixture tests unchanged and green.
- **Wildcard prose**: with only `filterbar-v2` open, Map's `⟦*|Map takes no `interactions` in this version.⟧` switches on in `instructions` / `catalog_instructions`. Everything else in the prompt diff is FilterBar-only. **Accepted by the maintainers (5 Dec 2026).**
- Re-vendor (svelte only, run by the operator from the host with revendor.py at `6d6a78e587`): modified `__fixtures__/agent-output/expected.json`, `schema/SOURCE.md`, `schema/parrot_catalog.json`, `schema/version.lock`; added `__fixtures__/agent-output/valid/filterbar_derived.json` and 14 `lowered/*.json`. Svelte a2ui vitest on those files: 1370 tests, all green except one known load flake (Chart keyboard picker), which passes 3/3 alone. The operator commits it on svelte branch `chore/revendor-catalog-filterbar-v2`. Report-builder is not a target here (FEAT-035 TASK-160 re-vendors after this merges).
- FEAT-950's own gate (TASK-5979) remains pending; its `cross-filter` flag is untouched.

**Deviations from spec**
1. The four spec-gap release-default assertions (`test_interactions.py:24`, `:107`, `test_system_a_props.py:170`, `test_agent_output_golden.py:101`) updated to `frozenset({"filterbar-v2"})`.
2. Widened test file list (operator-approved, assertion/setup lines only): `test_export_artifact.py` (version literal `1.1.0` -> `1.2.0`; bump fixture `1.1.1` -> `1.2.1` at line 86), `test_guide.py` and `test_system_a_props.py` closed-gate tests now `monkeypatch` `ENABLED_FEATURES` to `frozenset()` so they still prove the closed gate offers nothing (they do not tolerate the Map sentence).
3. `scripts/a2ui/revendor.py` (TASK-6096's script, operator-approved) fixed: the shared-golden guard compares the wrapper's `bar` for svelte's `{bar, dataModel}` file and still accepts the bare form, and a verified wrapper is no longer overwritten (dataModel preserved). Test `test_revendor_accepts_the_svelte_wrapper_and_the_bare_golden` added in `test_export_artifact.py`.
4. Re-vendor performed by the operator on the host because the sandbox mounts the svelte checkout read-only.
