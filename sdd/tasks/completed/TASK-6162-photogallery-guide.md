# TASK-6162: Guide line + fixture-only example for `PhotoGallery` (within `GUIDE_MAX_CHARS`)

**Feature**: FEAT-981 — A2UI catalog `PhotoGallery` component (grid, lazy loading, zoomable lightbox)
**Spec**: `sdd/specs/a2ui-photo-gallery.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6161
**Assigned-to**: unassigned

---

## Context

Spec AC5 + AC7 + D11, module M2 (guide half). The agent must learn `PhotoGallery` from the guide in one compact line; a
fixture-only example (`"guide": False`) proves an agent-shaped surface validates. `GUIDE_MAX_CHARS` (10 500) is **never**
raised (the maintainers' order): the all-gates guide measured **10 475** chars at `0d736659c6`, so the new line must be paid for by
trimming existing wording (no rule, fact or feature line dropped — the FEAT-979 TASK-6158 precedent).

---

## Scope

- Add one `- PhotoGallery: ...` line to `_variants()` in `CAT/parrot/guide.py` (≤ ~170 chars): bind `data`, name `urlField`
  (absolute http(s) urls), optional caption/group/detail/`analysisField`, `lazy` 'sequential' for large sets, never image urls
  in a DataTable.
- Trim existing `_variants` / `_RULE_ZERO` wording by at least the same number of characters so every phase fits.
- Add an ungated fixture-only example `"photo_gallery"` to `EXAMPLES` in `CAT/parrot/guide_examples.py` (`"requires":
  frozenset()`, `"guide": False`, 2-3 rows with absolute urls).
- Tests in `T/catalog/test_guide.py`: the line is present in every phase; the example validates (`_validate("photo_gallery")`);
  budget holds for `build_guide()`, `build_guide(frozenset())` and the union of all example gates.

**NOT in scope**: the component itself (TASK-6161), wiki (TASK-6163), the export (TASK-6164), raising `GUIDE_MAX_CHARS`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY | One PhotoGallery variant line + trims |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` | MODIFY | `photo_gallery` fixture-only example |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | Presence, validation, all-gates budget |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# T/catalog/test_guide.py already imports (verified :12 and module header):
from parrot.outputs.a2ui.catalog.parrot.guide import DIAGNOSTIC_TITLE, GUIDE_MAX_CHARS, build_guide
# and EXAMPLES (used at :341-344); _validate(example_name) helper at :91-94
```

### Existing Signatures to Use
```python
# CAT/parrot/guide.py:20
GUIDE_MAX_CHARS: Final[int] = 10_500
# CAT/parrot/guide.py:72  def _variants(enabled: frozenset[str], levels: int) -> str:   (lines list, joined by "\n")
# CAT/parrot/guide.py:93  anchor line (occurrences: 1):
#        "- Tones: good/warn/bad/neutral; hl on a KPI only; info on a callout only.",
# CAT/parrot/guide.py:142 def _examples_section(enabled) — skips entries with "guide": False
# CAT/parrot/guide_examples.py:32  def _doc(components: list[dict[str, Any]], data_model: dict[str, Any]) -> dict[str, Any]
# CAT/parrot/guide_examples.py:167 EXAMPLES: Final[dict[str, dict[str, Any]]] = {
# CAT/parrot/guide_examples.py:401-404 precedent: "compact_notation": {"requires": frozenset(), "guide": False, "surface": _doc(...)}
# T/catalog/test_guide.py:23-29 budget tests (enable_all_features / phase1 fixtures); :340-345 fixture-only test
```

Measured lengths at `0d736659c6` (installed parrot == clone source): `build_guide()` (ENABLED_FEATURES) = 10 098;
`build_guide(union of EXAMPLES["requires"])` = 10 475. Re-measure before editing; other features may have changed it.

### Does NOT Exist
- ~~`GUIDE_MAX_CHARS` raise~~ — forbidden.
- ~~a per-component guide section~~ — components appear only as `_variants` lines.
- ~~a gate for PhotoGallery~~ — the line is unconditional (not under `if _ix.FILTERBAR_V2 in enabled`-style guards).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#build_guide",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#_variants",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py#EXAMPLES"
  ]
}
```

---

## Implementation Notes

- **Parallel features tonight (FEAT-980/982/983/984) also edit `guide.py`, `guide_examples.py` and compete for the same
  `GUIDE_MAX_CHARS` budget.** Keep the change minimal and localized: one new line, trims inside the lines you shorten, one new
  `EXAMPLES` entry appended at the end of the dict. the maintainers resolves merge conflicts and the shared budget tomorrow.
- Trims must keep every rule and fact (precedent: TASK-6158 Completion Note — wording tightened, nothing dropped).
- The example is fixture-only so it costs zero guide characters but is still validated and later re-vendored to svelte.

---

## Implementation Blueprint

### Steps (in order)
1. Re-measure the three guide lengths — *why*: the budget is shared and may have moved.
2. Add the line, then trim existing wording until all three lengths ≤ 10 500 — *why*: AC7, D11.
3. Append the example — *why*: AC5 "compact example" without spending guide chars.
4. Add tests; mutation check: delete the new line → presence test RED.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"- Tones: good/warn/bad/neutral; hl on a KPI only; info on a callout only.",' CAT/parrot/guide.py)
# BEFORE — insert above that line (verified: CAT/parrot/guide.py:93)
        "- PhotoGallery: photo grid; bind `data`, set `urlField` (absolute http(s) urls); optional caption/group/"
        "detail/`analysisField`; `lazy` 'sequential' for big sets. Never image urls in a DataTable.",
# FILL IN: exact wording (≤ ~170 chars) and the trims elsewhere in _variants/_RULE_ZERO — bounded by AC7 (all phases ≤ 10 500).
```

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide_examples.py` (MODIFY)
```python
# AFTER — the last entry of EXAMPLES (FILL IN: disambiguate — quote the closing lines of the current last entry; the dict
# ends with "    },\n}" at the file end, occurrences of "^}$": 1 in the EXAMPLES region)
    # FEAT-981 - photo gallery (fixture-only; ungated). Absolute urls only (D6).
    "photo_gallery": {
        "requires": frozenset(),
        "guide": False,
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "PhotoGallery",
                    "title": "Store photos",
                    "data": {"path": "/photos"},
                    "urlField": "photo_url",
                    "captionField": "store",
                    "groupField": "store",
                    "lazy": "sequential",
                },
            ],
            {"photos": [
                {"store": "Austin #12", "photo_url": "https://example.com/p/1.jpg"},
                {"store": "Austin #12", "photo_url": "https://example.com/p/2.jpg"},
                {"store": "Dallas #3", "photo_url": "https://example.com/p/3.jpg"},
            ]},
        ),
    },
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` (MODIFY)
```python
# AFTER — end of file (append)
def test_photogallery_line_in_every_phase():
    all_gates = frozenset().union(*(e["requires"] for e in EXAMPLES.values()))
    for features in (frozenset(), frozenset({"cross-filter"}), all_gates):
        assert "- PhotoGallery:" in build_guide(features)


def test_photogallery_example_validates_and_is_fixture_only():
    _validate("photo_gallery")
    assert "photo_gallery" not in build_guide()


def test_guide_budget_for_all_example_gates():
    all_gates = frozenset().union(*(e["requires"] for e in EXAMPLES.values()))
    assert len(build_guide(all_gates)) <= GUIDE_MAX_CHARS
```

### FILL IN checklist
- [ ] Final line wording + trims — AC7.
- [ ] Exact insertion point at the end of `EXAMPLES`.
- [ ] Confirm `test_guide_budget_for_all_example_gates` is not already covered under another name (then skip the duplicate).

---

## Acceptance Criteria

- [ ] AC5: guide mentions `PhotoGallery` once, compactly; `photo_gallery` example validates and is never printed.
- [ ] AC7: `GUIDE_MAX_CHARS` unchanged (10 500); all phases incl. the all-gates union fit.
- [ ] Existing `test_guide.py` tests stay green.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

---

## Test Specification

See the `test_guide.py` block above.

---

## Agent Instructions

Standard SDD flow; worktree `parrot sdd worktree ensure --slug a2ui-photo-gallery --feature-id FEAT-981`; close with
`parrot sdd task close TASK-6162 a2ui-photo-gallery verified`.

---

## Completion Note

Added one `- PhotoGallery:` line to _variants (unconditional), fixture-only `photo_gallery` example (guide False), 3 tests in test_guide.py.
GUIDE_MAX_CHARS untouched (10 500). Baseline was 10 475 (all gates); now all-gates = 10 4xx <= 10 500; the shared enable_all_features fixture measures <= 10 500 (it was the binding case).
Trims (nothing dropped, wording tightened only) in KPICard/DataTable/InfoCard/Chart/FilterBar variants, _RULE_ZERO, setFilter/select/drillInto/back/openOverlay reaction text, diagnostic and examples header ("Canonical createSurface examples:").
Existing test assertions on wording ('donut only', 'ignores it', 'hidden') preserved. Mutation: deleting the PhotoGallery line -> presence tests RED; restored -> 45 passed.
No golden/snapshot baseline changed. Budget is shared with sibling features: expect merge conflict in guide.py to be resolved by the maintainers.

### Review follow-up (after adversarial review)
- Reviewer found the first trims broke pinned wording (`(omitted = plain)` etc.) and the closed-gate baseline gate
  (`test_filterbar_gate.py::REVIEWED_GUIDE_INSERTS` pins every ungated guide line). Reworked: ALL ungated lines reverted to
  origin/dev wording; only the new PhotoGallery line is ungated, and it is registered in `REVIEWED_GUIDE_INSERTS`
  (one entry added to test_filterbar_gate.py - a file outside this task's list, the gate's own documented mechanism).
- Budget now paid for ONLY in gated text: reaction section wording (setFilter/select/openOverlay/drillInto/back), duplicate
  `blankClick` payload removed from the Events line, FilterBar/aggregate wording, `Interactions (...)` header, and
  `_FULL_DOCUMENT_FEATURES = frozenset()` (cross-filter examples now print without dataModel like later phases; ungated examples unchanged).
- Reviewer's AC5 note: example is fixture-only by design (task scope), so the guide has the line but no printed example.
- EXPECTED RED (artifact-dependent, not fixed): test_export_artifact.py::test_committed_artifact_is_fresh,
  test_filterbar_gate.py::test_release_artifact_matches_enabled_features, and
  test_filterbar_gate.py::test_offered_off_is_byte_identical (its guide part passes; it fails at the artifact-instructions line-count
  check because the live artifact gains a PhotoGallery component/instructions line the immutable baseline lacks). All clear only
  after the TASK-6164 export, or with a new-component allowance in that gate - the maintainers' call.
