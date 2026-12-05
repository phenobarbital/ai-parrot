# TASK-6135: KPICard bindable `trend` / `comparisonPeriod` + catalog version bump + regenerated artifact

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6129
**Assigned-to**: unassigned

---

## Context

Spec Module 8 (navigator-report-builder FEAT-37 Q5): a KPI's arrow and comparison label follow its rows. The
catalog schema lets `trend` and `comparisonPeriod` be exactly `{"path": <string>}`; `lower()` never stringifies a
binding that reaches it unbaked; the bake pass treats `{"path": <non-string>}` as a literal (today it raises
`AttributeError`); the bundled renderer narrows resolved values and checks the ORIGINAL prop shape (path-only
binding or literal string). Changing `KPICARD_SCHEMA` changes the artifact hash, so `PARROT_CATALOG_VERSION`
is bumped and the artifact pair regenerated. Independent of M1–M7; depends on TASK-6129 only because both
edit `catalog/base.py` (line 56 here vs. after line 96 there — disjoint hunks, sequential by policy).

---

## Scope

**Ladder (M8)**: R6 · reuses `KPICARD_SCHEMA` (`kpicard.py:27`, `:30`), `lower()` (`:281`, `:301`), `anyOf` → `Any`
(`_model.py:87`), enum check reading `anyOf` (`_conformance.py:149`), `resolveProps` (`a2ui-binding.ts:67`), KPICard
branch (`A2UINode.svelte:220`, `:222`), exporter (`export.py:380`, lock at `:376`), version constant (`base.py:56`) · est. ~32 LOC

- `kpicard.py`: module-private `_PATH_BINDING`; `trend` / `comparisonPeriod` widened to `anyOf`; `defaultPeriod`
  description "(not a binding, like `trend`)" → "(not a binding)"; `KPICARD_INSTRUCTIONS` mentions the bindings;
  `lower()` guards (non-`str` trend → absent for the Text fallback, `parrot_trend`, `parrot_sentiment`; non-`str`
  comparisonPeriod → not emitted).
- `baking.py:83` `_is_path_expr`: also require `isinstance(value["path"], str)`.
- `a2ui-binding.ts`: `export function isPathOnlyBinding(v: unknown): v is Binding` after `isBinding`.
- `A2UINode.svelte`: local `kpiProp(raw, resolvedValue)`; `trend` / `comparison_period` narrowed.
- **Version bump (relative rule)**: set `PARROT_CATALOG_VERSION` to the **next minor of the value `base.py` holds at
  implementation time** (currently `"1.2.0"` → `"1.3.0"`; TASK-5979 of FEAT-967's follow-up also bumps above 1.2.0 —
  make sure the feature branch contains current `origin/dev` and bump from whatever is there). Then regenerate the pair with the export CLI and
  change `test_export_artifact.py:49` to the first equality only.
- Tests: spec §4 M8 rows.

**NOT in scope**: a new runtime JSON-Schema validator (§8 Q9); bindable `Chart.y` (deferred, documented in TASK-6136);
`examples/a2ui/static/linked.js`; re-vendoring consumers (post-release, `scripts/a2ui/revendor.py`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | schema, instructions, `lower()` guards |
| `packages/ai-parrot/src/parrot/outputs/a2ui/baking.py` | MODIFY | `_is_path_expr` string guard (line 83 only) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `PARROT_CATALOG_VERSION` (line 56 only) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY (regenerated) | export CLI |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY (regenerated) | export CLI |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.ts` | MODIFY | `isPathOnlyBinding` |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.svelte` | MODIFY | `kpiProp` + narrowing |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | line 49 |
| `packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py` | MODIFY | KPICard rows |
| `packages/ai-parrot/tests/outputs/a2ui/test_baking_v1.py` | MODIFY | `test_bake_non_string_path_is_literal` |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.test.ts` | MODIFY | bound KPICard row |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.test.ts` | MODIFY | `isPathOnlyBinding` row |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652`. **Drift (location/value only, no behaviour drift)**: FEAT-967 already bumped the
> catalog version — `PARROT_CATALOG_VERSION: Final[str] = "1.1.0"` counts **0**; the line is now
> `PARROT_CATALOG_VERSION: Final[str] = "1.2.0"` (base.py:56, count 1); `version.lock:3` is `"version": "1.2.0"`;
> `test_export_artifact.py:49` ends with `== "parrot-catalog@1.2.0"` (count 1). The spec's "1.1.0 → 1.2.0" and its claim
> that FEAT-967 leaves the artifact pair untouched are stale; the rule (bump one minor from `dev`, regenerate, drop the
> literal) is unchanged. All other M8 anchors count 1 at the spec's lines.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog._model import component_model          # _model.py:152
from parrot.outputs.a2ui.baking import bake_envelope                    # baking.py:36 (__all__)
from parrot.outputs.a2ui.catalog import ProducerOrigin, validate_envelope
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION     # test_export_artifact.py uses it at :49
```
```ts
import type { Binding } from './a2ui-types';      // a2ui-binding.ts:10
import { resolveProps } from './a2ui-binding';    // A2UINode.svelte:8 — add isPathOnlyBinding
```

### Existing Signatures to Use
```python
# kpicard.py
KPICARD_SCHEMA: dict[str, Any] = {…}                                   # 20; trend 27; comparisonPeriod 30-33; defaultPeriod desc 87-88
KPICARD_INSTRUCTIONS = (…)                                             # 152; `comparisonPeriod` line 155
class KPICardComponent:                                                # 227
    def lower(self, component, data_model) -> BasicTree:               # 233
        # delta, trend = props.get("delta"), props.get("trend")  (~266); Text fallback 281; parrot_trend / _sentiment 285-288
        # `if props.get("comparisonPeriod") is not None:` 301
# baking.py
def _is_path_expr(value: Any) -> bool:  return isinstance(value, dict) and set(value) == {"path"}   # 81-83
# catalog/base.py
PARROT_CATALOG_VERSION: Final[str] = "1.2.0"                           # 56 (value at 0a49e54652)
# catalog/export.py
def main(argv=None) -> int:                                            # 380 (--write PATH / --check PATH); lock from the constant at 376
```
```ts
export function isBinding(v: unknown): v is Binding                    // a2ui-binding.ts:13 (string path; extra keys accepted)
export function resolveProps(props, dataModel): Record<string, unknown>   // a2ui-binding.ts:67
// A2UINode.svelte: properties = $derived(descriptor.properties ?? {}) 38; resolved = $derived(resolveProps(properties, dataModel)) 39
//   trend={resolved.trend as 'up' | 'down' | 'flat' | undefined} 220; comparison_period={resolved.comparisonPeriod as string | undefined} 222
```

### Does NOT Exist
- ~~`_PATH_BINDING`~~, ~~`isPathOnlyBinding`~~, ~~`kpiProp`~~ — added here (private / local as stated).
- ~~a catalog version read from `version.lock`~~ — the lock is output; the constant is the source of truth.
- ~~JSON-Schema prop type validation in `validate_envelope`~~ — `comparisonPeriod = 5` validates today.
- ~~reuse of `_DYNAMIC_STRING` (`_interactions.py:113`)~~ — it admits `{"call"}` and bare strings; write the `anyOf`s inline.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/baking.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.svelte", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/test_baking_v1.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.test.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.test.ts", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py#KPICardComponent.lower",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/baking.py#_is_path_expr",
    "sym:packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.ts#isPathOnlyBinding"
  ]
}
```

---

## Implementation Notes

- Version order (spec §3 M8): (1) make sure the branch is current with `origin/dev` (inside a worker sandbox never `git fetch/pull`: ask the host operator, or `parrot sdd worktree sync-base … --cherry-pick <sha>`), read `base.py:56`, bump one minor; (2) `python -m
  parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json`
  (never hand-edit the pair); (3) line 49 → first equality only; (4) `python scripts/a2ui/check_catalog_version.py
  --base-commit "$(git rev-parse origin/dev)"` must pass. Bootstrap fixtures at `test_export_artifact.py:147/156/190` use an
  explicit `"1.1.0"` and stay as they are.
- `lower()`: compute `trend_s = trend if isinstance(trend, str) else None` once and use it for the Text fallback,
  `parrot_trend`, `_sentiment`; the outer `if delta is not None or trend is not None` uses `trend_s`.
- `kpiProp(raw, value)`: returns `value` when `typeof value === 'string'` and (`typeof raw === 'string'` or
  `isPathOnlyBinding(raw)`); otherwise `undefined`.

---

## Implementation Blueprint

### Steps (in order)
1. `kpicard.py` schema + instructions + `lower()` — *why*: AC33, AC34.
2. `baking.py` guard — *why*: AC33 (bake lane never raises).
3. `a2ui-binding.ts` + `A2UINode.svelte` — *why*: AC33, AC34 (renderer).
4. Version bump → export CLI → line 49 → guard script — *why*: AC35.
5. Tests + mutation proof.

### `.../catalog/parrot/kpicard.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -cF '        "trend": {"type": "string", "enum": ["up", "down", "flat"]},' → 27;
#   grep -cF '        "comparisonPeriod": {' → 30; grep -cF '                "binding, like `trend`). Defaults to '"'"'report'"'"'."' → 88;
#   grep -cF "    \"\`comparisonPeriod\` (e.g. 'vs Q2'), \`higherIsBetter\` (false when up is bad \"" → 155;
#   grep -cF '                    text=_as_text(delta) if delta is not None else str(trend or ""),' → 281;
#   grep -cF '        if props.get("comparisonPeriod") is not None:' → 301)
_PATH_BINDING = {"type": "object", "required": ["path"], "additionalProperties": False,
                 "properties": {"path": {"type": "string"}}}   # above KPICARD_SCHEMA
        "trend": {"anyOf": [{"type": "string", "enum": ["up", "down", "flat"]}, _PATH_BINDING],
                  "description": "Direction the value moved: 'up' | 'down' | 'flat', or a binding to one."},
        "comparisonPeriod": {"anyOf": [{"type": "string"}, _PATH_BINDING],
                             "description": "Optional label for the baseline period the delta compares against (FEAT-527), or a binding to one."},
# FILL IN: defaultPeriod description wording; KPICARD_INSTRUCTIONS sentence; lower() guards per Implementation Notes
```

### `.../a2ui/baking.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    return isinstance(value, dict) and set(value) == {"path"}' → 83)
    return isinstance(value, dict) and set(value) == {"path"} and isinstance(value["path"], str)
```

### `.../catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'PARROT_CATALOG_VERSION: Final[str] = "1.2.0"' → 56 at 0a49e54652 — re-read after rebasing)
PARROT_CATALOG_VERSION: Final[str] = "<next minor of the value found>"   # "1.3.0" if dev still holds "1.2.0"
```

### `test_export_artifact.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.2.0"' → 49)
    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}"
```

### `.../a2ui/a2ui-binding.ts` (MODIFY)
```ts
// occurrences: 1 (verified: grep -cF 'export function isBinding(v: unknown): v is Binding {' → 13)
// AFTER isBinding:
/** Exactly {"path": string} — the shape the bake pass treats as a binding (baking.py _is_path_expr). */
export function isPathOnlyBinding(v: unknown): v is Binding {
  // FILL IN: isBinding(v) && Object.keys(v).length === 1
}
```

### `.../a2ui/A2UINode.svelte` (MODIFY)
```svelte
<!-- occurrences: 1 each (verified: grep -cF "		trend={resolved.trend as 'up' | 'down' | 'flat' | undefined}" → 220;
     grep -cF '		comparison_period={resolved.comparisonPeriod as string | undefined}' → 222) -->
		trend={(() => { const v = kpiProp(properties.trend, resolved.trend); return v === 'up' || v === 'down' || v === 'flat' ? v : undefined; })()}
		comparison_period={kpiProp(properties.comparisonPeriod, resolved.comparisonPeriod)}
<!-- import isPathOnlyBinding next to resolveProps (line 8); add `function kpiProp(raw: unknown, value: unknown): string | undefined` in <script> -->
```

### Tests (append)
```python
# test_components_card_kpicard_timeline_form.py
def test_kpicard_trend_and_comparison_period_accept_binding(): ...
def test_kpicard_binding_schema_is_path_string_only(): ...      # jsonschema against KPICARD_SCHEMA["properties"][prop]
def test_kpicard_malformed_binding_degrades(): ...
def test_kpicard_trend_literal_still_enum_checked(): ...
def test_kpicard_lower_never_stringifies_binding(): ...
def test_kpicard_bound_props_bake_then_lower(): ...
# test_baking_v1.py
def test_bake_non_string_path_is_literal(): ...
```
```ts
// A2UINode.test.ts: it('KPICard bound trend and comparisonPeriod', …) — spec §4 row incl. {"path":"/k/t","extra":1} with /k/t = "up"
// a2ui-binding.test.ts: describe('isPathOnlyBinding', …) — true {path:'/x'}; false {path:1}, {path:'/x',extra:1}, {call:'f'}, [], null
```

### FILL IN checklist
- [ ] `lower()` guards, instructions text, `isPathOnlyBinding`, `kpiProp` — bounded by spec §3 M8 skeleton.
- [ ] Nine test bodies — bounded by spec §4 M8 rows.
- [ ] Mutation proof: (a) revert the `_is_path_expr` guard → `test_bake_non_string_path_is_literal` RED; (b) revert the
      `lower()` trend guard → `test_kpicard_lower_never_stringifies_binding` RED; (c) use `isBinding` instead of
      `isPathOnlyBinding` in `kpiProp` → the extra-keys case of `A2UINode.test.ts` RED.

---

## Acceptance Criteria

- [ ] AC33 — exact `{"path": <string>}` in the schema; `component_model("KPICard")` accepts it; literal `"sideways"` still `INVALID_PROP_VALUE`; malformed bindings never rendered, never raise (bake + `lower()` + bundled renderer).
- [ ] AC34 — renderer resolves and re-renders bound props; `lower()` never emits a binding dict.
- [ ] AC35 — `PARROT_CATALOG_VERSION` strictly greater than `dev`'s; pair regenerated with the export CLI; line 49 has no literal; `check_catalog_version.py` passes.
- [ ] AC16 — existing tests in the touched test files pass (line 49 is the one sanctioned edit).
- [ ] `ruff check` clean on `kpicard.py`, `baking.py`, `base.py` and the three Python test files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/test_baking_v1.py -q`
- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`
- `pytest packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_surface.py -q`
- `vitest run src/lib/components/agents/canvas/a2ui/a2ui-binding.test.ts` (vitest runner, cwd `packages/ai-parrot-server/ui`; no pytest wrapper runs this file)

Non-runner checks (run by hand, not selected by the test runner): `ruff check` on `kpicard.py`, `baking.py`, `catalog/base.py`; `python scripts/a2ui/check_catalog_version.py --base-commit "$(git rev-parse origin/dev)"` (AC35).

---

## Test Specification

Spec §4 rows tagged M8 (Python, vitest) plus the existing artifact tests
(`test_committed_artifact_is_fresh`, `test_lock_is_consistent_with_the_artifact`, `test_version_bump_tied_to_schema_hash`).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6129 must be `done` (shared `catalog/base.py`). 3. Read spec §2 "KPICard", §3 M8, §8 Q9.
4. Before the bump, make sure the branch is current with `origin/dev` (host operator / `parrot sdd worktree sync-base`; never fetch inside the sandbox); re-run the `grep -cF` anchors (the version string may have moved again).
5. Mark `"in-progress"`. 6. Implement. 7. Validation Commands + mutation proof. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6135 a2ui-linked-host-source verified`. 10. Completion Note (state the version you bumped from/to).

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: Catalog version bumped 1.2.0 -> 1.3.0 (base.py held 1.2.0; branch is at origin/dev tip); parrot_catalog.json/version.lock regenerated with the export CLI; check_catalog_version.py passes. Own AC met; vitest A2UINode/a2ui-binding + wrapper test_vitest_a2ui_linked_surface PASS; mutations (a)(b)(c) RED. Extra edit outside the listed lines: test_export_artifact.py::test_version_bump_tied_to_schema_hash hard-coded '1.2.1' as the bumped version (now below 1.3.0 so the guard rejected it) -> now derives patch+1 from PARROT_CATALOG_VERSION. UNRESOLVED FALLOUT (two pre-existing tests in files outside this task, both verified green with the old kpicard.py): (1) catalog/test_filterbar_gate.py::test_offered_off_is_byte_identical — immutable FEAT-967 baseline fixture filterbar_gate_legacy.json contains the old KPICard schema; any KPICard change breaks it (ledger issue:259e29d3ade4). (2) test_catalog_model.py::TestLooseVocabulary::test_enum_literal — anyOf maps to Any in _model.py so the model no longer rejects trend='sideways' (conformance still does, new test covers it) (ledger issue:069dfecc404b). Left untouched per file fidelity / the fixture's immutability rule; needs a human decision. Other a2ui test failures in the sweep (querysource/azure modules missing, pandas import, utf8 surrogate) are pre-existing environment issues.

**Deviations from spec**: Closed as partial because of the two unresolved fallout tests above.
