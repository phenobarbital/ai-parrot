# TASK-6164: Catalog minor bump + export + lock carrying `PhotoGallery` (BLOCKED — version sequencing)

**Feature**: FEAT-981 — A2UI catalog `PhotoGallery` component (grid, lazy loading, zoomable lightbox)
**Spec**: `sdd/specs/a2ui-photo-gallery.spec.md`
**Status**: blocked-external — catalog version sequencing, decided by the maintainers after the parallel build
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6161, TASK-6162
**Assigned-to**: unassigned

---

## Context

Spec M3, AC6, D10. Exports the next catalog minor that carries `PhotoGallery`. **Blocked-external**: the maintainers ordered (2026-12-06)
that every group-7-family feature be built in parallel on the working catalog source, and that version bumps / exports /
re-vendors be sequenced by him afterwards. Two preconditions before anyone starts this task:

1. the maintainers has assigned the version number for FEAT-981 (do NOT pick "next minor" yourself — FEAT-980/982/983/984 compete for it;
   `1.7.0` is current at `base.py:56`).
2. navigator-svelte FEAT-1092 (renderer, TASK-6108..6111) is merged (renderer-first rule, spec counterparts).

Until this task lands, `test_export_artifact.py::test_committed_artifact_is_fresh` is RED on the feature branch (expected).

---

## Scope

- Set `PARROT_CATALOG_VERSION` to the version the maintainers assigns.
- Regenerate `parrot_catalog.json` + `version.lock` with the export CLI (never by hand).
- Update the version pin in `test_export_artifact.py::test_artifact_validates_and_carries_the_version`.
- Add an artifact assertion to `test_photogallery.py`: `PhotoGallery` is in the artifact's `components` with `data` + `urlField`
  required (AC1, artifact half).
- Run the version guard; record the outputs.

**NOT in scope**: re-vendoring into navigator-svelte (FEAT-1092 TASK-6112) or report-builder (follow-up); any schema change.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | Version bump |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY | Generated |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY | Generated |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | Version pin |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py` | MODIFY | Artifact assertion |

---

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` `0d736659c6`.

### Verified Imports
```python
import json
from pathlib import Path
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION   # verified: test_export_artifact.py:14
```

### Existing Signatures to Use
- `PARROT_CATALOG_VERSION: Final[str] = "1.7.0"` — `base.py:56` (occurrences 1).
- `test_export_artifact.py:49`: `assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.7.0"`
  (occurrences 1).
- Artifact dir: `_SPEC_REL = Path("packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec")` (test_export_artifact.py:18).
- Export CLI: `python -m parrot.outputs.a2ui.catalog.export --write|--check <ABSOLUTE path to parrot_catalog.json>`
  (`export.py` `main`, `--write` also writes the sibling `version.lock`).
- Guard: `python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"` (no bypass flag).

### Does NOT Exist
- ~~a bypass flag on `check_catalog_version.py`~~.
- ~~hand-editable sections in the artifact or lock~~.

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
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Parallel features also bump this version and regenerate the same artifact: whoever runs second must re-export on top of the
  merged result, never merge the generated JSON by hand.

---

## Implementation Blueprint

### Steps (in order)
1. Confirm both preconditions in Context; stop if either is missing.
2. Bump the version first — the export stamps it into the artifact title.
3. `export --write` with the absolute artifact path.
4. Update the two tests.
5. Run the Validation Commands plus `export --check` and the version guard; record outputs in the Completion Note.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'PARROT_CATALOG_VERSION: Final\[str\] = "1.7.0"' base.py → line 56)
PARROT_CATALOG_VERSION: Final[str] = "<version assigned by the maintainers>"   # FILL IN
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '"parrot-catalog@1.7.0"' → line 49)
    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@<version>"  # FILL IN
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py` (MODIFY)
```python
# AFTER — end of file
ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"


def test_photogallery_in_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    # FILL IN: locate PhotoGallery under document["components"] (inspect the generated structure) and assert
    # its schema requires data + urlField.
```

### Generated files
`parrot_catalog.json` and `version.lock` come only from `python -m parrot.outputs.a2ui.catalog.export --write <abs path>`.

### FILL IN checklist
- [ ] Version string from the maintainers.
- [ ] Artifact key path for `PhotoGallery`.

---

## Acceptance Criteria

- [ ] AC1 (artifact half) + AC6: the exported catalog at the assigned version carries `PhotoGallery`.
- [ ] `test_committed_artifact_is_fresh` green again; version guard passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_photogallery.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`

Also run (not a test runner): `python -m parrot.outputs.a2ui.catalog.export --check "$PWD/packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"`
and `python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"`.

---

## Test Specification

See the `test_photogallery.py` block above.

---

## Agent Instructions

Do not start until the maintainers unblocks it (index status changes from `blocked-external` to `pending`). Then standard SDD flow; close
with `parrot sdd task close TASK-6164 a2ui-photo-gallery verified`.

---

## Completion Note

*(Agent fills this in when done)*
