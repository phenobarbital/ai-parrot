# TASK-6188: `parrot-catalog@1.8.0` — version bump, export, lock, artifact assertions (BLOCKED-EXTERNAL)

**Feature**: FEAT-980 — A2UI catalog: page finish (`InfoCard.logo`, `DataTable.pageSize` / `showCount`)
**Spec**: `sdd/specs/a2ui-page-finish-catalog.spec.md`
**Status**: blocked-external — catalog version sequencing, decided by the maintainers after the parallel build
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6184, TASK-6185, TASK-6186, TASK-6187
**Assigned-to**: unassigned

---

## Context

Spec G4, M3 (version half), AC3. Tonight (2026-12-06) several catalog features are built in parallel, and the maintainers decides
tomorrow which one takes which catalog version. **Do not start this task until the maintainers unblocks it** and names the version
(the spec says `1.8.0`; another parallel feature may take that number first — use what the maintainers decides, and adjust every
`1.8.0` below).

Spec sequencing rule (same as FEAT-977/979): export only after the renderer is merged — navigator-svelte FEAT-1089
M1–M6 (TASK-6139..6145) must be on svelte `dev` before the export. Record the merge sha(s) in the Completion Note.

---

## Scope

- Bump `PARROT_CATALOG_VERSION` (`base.py`).
- Regenerate the artifact and the lock with `export --write`; prove `export --check` clean and the version guard passing.
- Update the version pin in `test_export_artifact.py`.
- Add artifact assertions: `InfoCard.logo` enum, `DataTable.pageSize` range and `showCount` type, in the two new test files.
- Put the catalog version into the two wiki sections (TASK-6187 wrote them without a version).
- Prove the re-vendor on scratch copies of navigator-svelte and report-builder (the real re-vendor in svelte is FEAT-1089
  TASK-6146; report-builder's `TAUGHT_PROPS` is a follow-up outside this spec).

**NOT in scope**: any schema/instruction/guide change (TASK-6184..6186 own them).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY (generated) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY (generated) |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py` | MODIFY |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

Verified on ai-parrot `dev` `0edccf7c99` — **re-verify every line when unblocked** (parallel features may have bumped first).

### Verified Imports

```python
import json
from pathlib import Path
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION
```

### Existing Signatures to Use

- `PARROT_CATALOG_VERSION: Final[str] = "1.7.0"` (`base.py:56`, count 1).
- `test_export_artifact.py:49` (count 1): `assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.7.0"`.
- Artifact path from a catalog test file: `Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"`.
- Component key path in the artifact (TASK-6160 Completion Note): `components/<Name>/properties/<prop>` — e.g.
  `document["components"]["InfoCard"]["properties"]["logo"]`. Re-check on the generated file.
- Export CLI: `python -m parrot.outputs.a2ui.catalog.export --write|--check <ABSOLUTE path to parrot_catalog.json>`.
- Guard: `python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"` (no bypass flag).
- Re-vendor: `python scripts/a2ui/revendor.py --target svelte --path <checkout>`;
  `--target report-builder --path <checkout> --subdir reportbuilder/schemas/a2ui_catalog`.

### Does NOT Exist

- No bypass flag on `check_catalog_version.py`; no hand-editable part of the artifact or lock.
- `logo`/`pageSize`/`showCount` are absent from the committed artifact until this task runs.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py", "action": "MODIFY"},
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

Two new test functions, <= 15 lines each.

---

## Implementation Notes

- Gate 1: the maintainers' go and the version number. Gate 2: FEAT-1089 TASK-6139..6145 merged on navigator-svelte `dev`
  (`gh api repos/Trocdigital/navigator-svelte/pulls/<n>`). Stop if either is missing.
- Bump the version first: the export stamps it into the artifact title.

---

## Implementation Blueprint

### Steps (in order)

1. Verify both gates; record them.
2. Bump the version, run `export --write` with the absolute artifact path, then `export --check` and the guard.
3. Update the pin and add the artifact assertions; update the two wiki sections with "(catalog 1.8.0)".
4. Prove the re-vendor on scratch copies (never commit in them).

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'PARROT_CATALOG_VERSION: Final' base.py → line 56)
PARROT_CATALOG_VERSION: Final[str] = "1.8.0"
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -cF '"parrot-catalog@1.7.0"' → line 49)
    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.8.0"
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py` (MODIFY)

```python
# AFTER test_enum_in_schema
ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"


def test_enum_in_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    # FILL IN: document["components"]["InfoCard"]["properties"]["logo"]["enum"] == ["tenant", "none"] — bounded by AC1/G4.
    ...
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py` (MODIFY)

```python
# AFTER test_page_size_has_no_default (same ARTIFACT constant and imports as above)
def test_props_in_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    # FILL IN: DataTable properties carry pageSize {integer, minimum 10, maximum 1000} and showCount {boolean} — AC2/G4.
    ...
```

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)

```markdown
<!-- FILL IN: prefix the first sentence of `### Hero logo (`logo`)` and of `### Client-side paging and row count`
     with "(catalog 1.8.0)", the way `### Hero title style` says "(catalog 1.7.0)". -->
```

### FILL IN checklist

- [ ] Gate evidence; `export --check` rc; guard output; both scratch re-vendor outputs.
- [ ] Mutation check of both artifact assertions (on a deepcopy of the parsed dict).

---

## Acceptance Criteria

- [ ] AC3: `PARROT_CATALOG_VERSION` is the version the maintainers named (spec: `1.8.0`), after FEAT-979 `1.7.0` and after FEAT-1089 M1–M6 merged.
- [ ] Artifact and lock regenerated; `export --check` clean; version guard passes.
- [ ] The artifact carries `InfoCard.logo`, `DataTable.pageSize` and `DataTable.showCount` (asserted).
- [ ] `test_committed_artifact_is_fresh` green again.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_logo.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_datatable_page_size.py -q`

Also run, and record the output (these are deliberately outside the feature's test contract: until this task runs,
`test_committed_artifact_is_fresh` is red by design, and tonight's parallel merges of TASK-6184..6186 must not be gated
on it):

```bash
pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide_page_finish.py -q
python -m parrot.outputs.a2ui.catalog.export --check "$PWD/packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"
python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"
```

---

## Test Specification

Spec §4: `PARROT_CATALOG_VERSION == "1.8.0"`; the exported artifact carries both props.

---

## Agent Instructions

Do not start before the maintainers unblocks it. Commit as `feat(a2ui-page-finish-catalog): TASK-6188 — parrot-catalog 1.8.0`.
Never commit in the scratch copies.

---

## Completion Note

(fill in on completion)
