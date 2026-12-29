# TASK-6151: Release `parrot-catalog@1.5.0` and prove the re-vendor (M8)

**Feature**: FEAT-977 — A2UI catalog — the legacy-report author fidelity round 3 (catalog vocabulary)
**Spec**: `sdd/specs/a2ui-catalog-report-fidelity.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6150
**Assigned-to**: unassigned

Paths: `CAT` = `packages/ai-parrot/src/parrot/outputs/a2ui/catalog`, `T` = `packages/ai-parrot/tests/outputs/a2ui`.

---

## Context

Spec M8 and D9: one 1.5.0 release. TASK-6143 bumped the version and every schema task refreshed the artifact; this task
proves the whole set is consistent and that the two renderer repos can take it.

## Scope

- `python -m parrot.outputs.a2ui.catalog.export --check CAT/parrot/spec/parrot_catalog.json` → 0; if it drifts, run
  `--write` once and record why in the Completion Note (a drift here means an earlier task forgot to write).
- `python scripts/a2ui/check_catalog_version.py` (against `origin/dev`) → 0.
- Re-vendor proof on **scratch copies** (never the real checkouts): copy the vendored catalog directory of
  navigator-svelte and of report-builder into a temporary directory and run
  `python scripts/a2ui/revendor.py --target svelte --path <scratch>` and
  `--target report-builder --path <scratch> --subdir reportbuilder/schemas/a2ui_catalog`. Record in the Completion Note:
  the files it wrote, that every example (fixture-only included) landed in `valid/` with its `requires`, and that no
  `invalid` entry of `expected.json` changed.
- A regression test in `T/catalog/test_export_artifact.py`: the artifact has the 1.5.0 vocabulary (DataTable measure
  `ratio`, KPICard `notation`, Chart `valueFormat`/`pointLabels`, InfoCard `banner`, `$defs.MapLayer.sizeField`,
  DataTable `formats` `indicator`). Mutation: remove one of them from the schema → red.

**NOT in scope**: opening `ratio-subtotals` or `grouped-interactions`; the re-vendor PRs themselves (operator, in
navigator-svelte and report-builder).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | 1.5.0 vocabulary test |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# T/catalog/test_export_artifact.py already defines ARTIFACT and LOCK and imports PARROT_CATALOG_VERSION (see :40-55)
```

### Existing Signatures to Use
```python
# CAT/export.py:381-411  main(argv): --write PATH | --check PATH (mutually exclusive)
# scripts/a2ui/revendor.py:217-223 main(argv): --target {svelte,report-builder} --path <checkout> [--subdir ...]
# scripts/a2ui/check_catalog_version.py  strictly-greater semver guard
# T/catalog/test_export_artifact.py:40-41 test_committed_artifact_is_fresh ; :44-49 version test
```

### Does NOT Exist
- ~~`revendor.py --dry-run`~~ — not verified; use scratch copies.
- ~~a 1.5.0~~ — one release (D9).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)
1. `export --check`, `check_catalog_version.py` — *why*: the two release guards.
2. Scratch re-vendor for both targets — *why*: AC "re-vendor proven"; real checkouts are the operator's.
3. Vocabulary regression test; mutation-check.

### `T/catalog/test_export_artifact.py` (MODIFY)
```python
def test_artifact_carries_the_1_5_0_vocabulary():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    # FILL IN: locate each component schema inside `document` (follow how the existing tests read it) and assert the
    # six facts listed in Scope — bounded by: read the artifact, never the Python constants.
```

## Acceptance Criteria
- [ ] `export --check` and `check_catalog_version.py` exit 0; title `parrot-catalog@1.5.0`.
- [ ] Scratch re-vendor for svelte and report-builder succeeds; Completion Note lists the written files.

## Validation Commands
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

## Agent Instructions
Never touch the real navigator-svelte or report-builder checkouts. Close with
`parrot sdd task close TASK-6151 a2ui-catalog-report-fidelity verified`.

## Completion Note

Done. export --check: 0 (no drift, nothing rewritten). check_catalog_version.py needs a full SHA, not a ref: ran with --base-commit $(git rev-parse origin/dev) = df3a661c7a… -> 'schema changed, version bumped 1.4.0 -> 1.5.0', exit 0. Title parrot-catalog@1.5.0.

Re-vendor proof (scratch copies only, under the session scratchpad; the real navigator-svelte and navigator-report-builder checkouts were only READ to make the copies). svelte (--target svelte) and report-builder (--subdir reportbuilder/schemas/a2ui_catalog) both exit 0. Per target the run wrote/changed: schema/parrot_catalog.json, version.lock, SOURCE.md, __fixtures__/agent-output/expected.json, and added valid/{chart_styling,compact_notation,grouped_indicator_click,map_bubbles,ratio_subtotals,section_banner}.json (report-builder also adds valid/filterbar_derived.json, which its copy did not have yet). Nothing removed. expected.json: every new example is under 'valid' with its requires (ratio_subtotals [ratio-subtotals]; grouped_indicator_click [cross-filter, grouped-interactions]; the other four []), including the fixture-only ones; the 'invalid' block is byte-equal to the real checkouts' in both targets. Re-vendor PRs themselves stay with the operator.

Finding: the exported artifact carries the OFFERED (closed-gate) schema, so DataTable ratio/numerator/denominator and the indicator format are NOT in it while their gates are closed (the task text expected the full contract). The vocabulary test therefore asserts the four ungated facts (KPICard notation/signDisplay, Chart valueFormat + styling props, InfoCard banner, MapLayer sizeField/colorField) and asserts the two gated ones are absent. Mutation (remove 'banner' from the InfoCard enum, re-export) turned the vocabulary test red; restored and re-exported, artifact back to the committed bytes. export_artifact/export/guide/filterbar_gate: 115 passed.
