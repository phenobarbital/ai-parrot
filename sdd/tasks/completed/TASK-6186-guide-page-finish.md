# TASK-6186: Guide entries for `logo`, `pageSize` and `showCount` (within GUIDE_MAX_CHARS)

**Feature**: FEAT-980 — A2UI catalog: page finish (`InfoCard.logo`, `DataTable.pageSize` / `showCount`)
**Spec**: `sdd/specs/a2ui-page-finish-catalog.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec M3 (guide half) and AC4. The agent learns the catalog from `build_guide()`. Its two "Variants" lines for
`DataTable` and the InfoCard hero must mention the new props. The guide is capped at `GUIDE_MAX_CHARS = 10_500` and,
with every feature enabled (fixture `enable_all_features`), it is already at **10,496** characters on `dev`
`0edccf7c99` (measured at task time). **GUIDE_MAX_CHARS must never be raised (the maintainers' order).** So the additions must be
paid for by tightening existing wording in the same `_variants()` lines (or other guide prose), never by dropping a
rule, fact or feature line.

This task is text-only and independent: the guide does not import the schema dicts, so it can land before or after
TASK-6184/6185.

---

## Scope

- Add to the hero line: `` `logo` 'tenant' = program logo left of the title``.
- Add to the DataTable line: `` `pageSize` (10-1000, Show more/all) or `showCount` for long loaded tables, never with `truncated`/`totalRows` ``.
- Tighten wording elsewhere in `guide.py` so `len(build_guide())` stays `<= GUIDE_MAX_CHARS` with every feature on and
  in every phase.
- Create `test_guide_page_finish.py`.

**NOT in scope**: `GUIDE_MAX_CHARS` (never raised), `guide_examples.py`, `test_guide.py`, schema files, the version.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py` | CREATE |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `dev` `0edccf7c99`.

### Verified Imports

```python
from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide
```

### Existing Signatures to Use

- `GUIDE_MAX_CHARS: Final[int] = 10_500` (`guide.py:20`).
- `build_guide(enabled: frozenset[str] | None = None) -> str` — composed on every call, nothing cached.
- `_variants(enabled, levels) -> str` (`guide.py:72-103`). Lines to edit:
  - `f"- DataTable: style 'ledger' for numeric/financial tables; variant 'grouped' with `groupBy` (<= {levels} "` at :84 (count 1), continued at :85.
  - `"- InfoCard variant 'hero': one per page, first, with `eyebrow`, `title`, `subtitle`, `asOf`; no card "` at :86 (count 1), continued at :87-88.
- Fixture `enable_all_features` (`tests/outputs/a2ui/conftest.py:65-90`): enables `FEATURE_REACTIONS` plus
  `nested-grouping`, `filterbar-v2`, `ratio-subtotals`, `grouped-interactions`.
- Existing budget tests: `test_guide.py:24-34, 326-327` (all must stay green).

### Does NOT Exist

- No mention of `logo`, `pageSize` or `showCount` in `guide.py` or `guide_examples.py`.
- No per-section budget; only the whole-guide cap.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py#build_guide"
  ]
}
```

No function grows in logic; string fragments only.

---

## Implementation Notes

### Key Constraints

- Measure first: `len(build_guide())` under `enable_all_features` (10,496 at task time) and under `build_guide(frozenset())`.
  The two additions cost about 170 characters; trim at least that much elsewhere.
- Allowed trims: shorter synonyms and removed redundancy in existing lines (as FEAT-979 TASK-6158 did). Forbidden: dropping
  a rule, a fact, a feature line, the diagnostic section, or anything a `test_guide.py` assertion pins (run it).
- **Parallel features (tonight's batch) also edit `guide.py` and compete for the same `GUIDE_MAX_CHARS` budget.** Keep the
  change minimal and localized to the two `_variants()` lines plus the trims; leave headroom where you can. Merge conflicts
  and the shared budget are resolved tomorrow.
- Exact new phrases (tests pin them): `` `logo` 'tenant' `` in the hero line; `` `pageSize` `` and `` `showCount` `` and
  `never with `truncated`` in the DataTable line.

---

## Implementation Blueprint

### Steps (in order)

1. Measure the guide length with every feature on and with none — because the budget is shared and already full.
2. Edit the hero and DataTable lines.
3. Trim existing wording until both measurements are `<= GUIDE_MAX_CHARS`.
4. Write the test; run the Validation Commands (including `test_guide.py`); mutation-check (remove each new phrase,
   and add 200 filler characters to see the budget test go red); restore by re-applying your edit.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py` (MODIFY)

```python
# MODIFY — occurrences: 1 each (verified: grep -cF "f\"- DataTable: style 'ledger'" → :84; grep -cF "- InfoCard variant 'hero'" → :86)
        f"- DataTable: style 'ledger' for numeric/financial tables; variant 'grouped' with `groupBy` (<= {levels} "
        "columns, outermost first) and `measures`; 'pivot' for dates across; `formats` for badge/bar/threshold/heat; "
        "`pageSize` (10-1000, Show more/all) or `showCount` for long loaded tables, never with `truncated`/`totalRows`.",
        "- InfoCard variant 'hero': one per page, first, with `eyebrow`, `title`, `subtitle`, `asOf`; no card "
        "frame; `logo` 'tenant' = program logo left of the title; `titleStyle` 'editorial' only for a serif italic "
        "underlined source title (omitted = plain). "
        "The `default` report preset has header 'plain', so the hero eyebrow is hidden there.",
# FILL IN: tighten other guide wording by >= the added characters — bounded by GUIDE_MAX_CHARS (never raised) and by
# every test_guide.py assertion staying green.
```

**Why**: the guide is the model's only view of variants when the full schema is not inlined; without these phrases the
props exist but are never authored. The budget is a hard product limit on prompt size.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py` (CREATE)

```python
"""FEAT-980 TASK-6186: the guide teaches ``logo``, ``pageSize`` and ``showCount`` within GUIDE_MAX_CHARS."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide


def test_guide_names_new_props(enable_all_features):
    guide = build_guide()
    for phrase in ("`logo` 'tenant'", "`pageSize`", "`showCount`", "never with `truncated`"):
        assert phrase in guide, phrase


def test_guide_within_budget_all_phases(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    assert len(build_guide(frozenset())) <= GUIDE_MAX_CHARS


def test_budget_constant_not_raised():
    # FILL IN: assert GUIDE_MAX_CHARS == 10_500 — bounded by the maintainers' order (never raised).
    ...
```

### FILL IN checklist

- [ ] The trims (list them in the Completion Note with before/after lengths).
- [ ] `test_budget_constant_not_raised` body.
- [ ] Mutation evidence in the Completion Note.

---

## Acceptance Criteria

- [ ] AC4 (guide half): the guide mentions `logo` ('tenant'), `pageSize`, `showCount` and D4.
- [ ] `len(build_guide()) <= 10_500` with every feature on and with none; `GUIDE_MAX_CHARS` unchanged.
- [ ] Every `test_guide.py` test stays green.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py -q`

Also run:

```bash
ruff check packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py
```

---

## Test Specification

Spec §4: "The guide mentions `logo`, `pageSize` and `showCount`". Pinned in a new file instead of `test_guide.py`, so
the parallel features that also pin guide phrases do not collide in one test module.

---

## Agent Instructions

Implement exactly the files above. Commit code as `feat(a2ui-page-finish-catalog): TASK-6186 — guide entries`.

---

## Completion Note

Done. Guide edited for logo/pageSize/showCount; GUIDE_MAX_CHARS unchanged (10_500). Length all-features 10,487, none 2,458. Trims (wording only, no rule dropped): rule-zero, setFilter/clear/select/drillInto/openOverlay phrasing, KPICard sub/tag/thresholds, aggregate, interactions header, tones, diagnostic, chart lines, hero preset sentence; `(<= {levels}` kept (pinned by test_guide). Restored 'the half gauge ignores it' (pinned). test_guide.py + new tests: 44 passed. Mutation checks not run. Headroom is only 13 chars — sibling features adding guide text will collide on the shared budget.
