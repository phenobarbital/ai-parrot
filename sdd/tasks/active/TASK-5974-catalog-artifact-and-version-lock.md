# TASK-5974: PARROT_CATALOG_VERSION, versioned export artifact, version.lock and drift tests (M5)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5963, TASK-5971
**Assigned-to**: unassigned

---

## Context

Spec D12, M5, AC10: the catalog id stays `https://parrot.dev/catalogs/v1`; the version rides in `title` (`parrot-catalog@1.1.0`) because `catalog_definition.json` forbids extra top-level keys. The artifact is generated from the **current gate state** (closed at first merge, R3-4); TASK-5979 regenerates it open.

---

## Scope

**Ladder**: R6 · reuses `write_catalog_definition` (`export.py:299`), drift-test pattern `test_spec_vendored.py` · est. ~100 LOC

- `PARROT_CATALOG_VERSION: Final[str] = '1.1.0'` in `catalog/base.py`.
- `export_catalog_definition` sets `title = f'parrot-catalog@{PARROT_CATALOG_VERSION}'` (Parrot catalog only).
- `export.py` `main(argv)` CLI: `--write PATH [--check]`; `--check` exits non-zero when the committed file differs.
- Generate and commit `catalog/parrot/spec/parrot_catalog.json` and `version.lock` = `{version, schema_sha256}` (sha of the artifact with the title removed).
- `test_export_artifact.py` (fresh artifact, validates against `catalog_definition.json`, title carries the version, version-bump test: mutated schema without lock update fails; lock consistent).

**NOT in scope**:
- `revendor.py` and its tests (TASK-5975)
- Opening the gate (TASK-5979)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `PARROT_CATALOG_VERSION` |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` | MODIFY | version in `title`, `main()` CLI |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | CREATE | generated artifact (gate state at generation) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | CREATE | generated lock |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | CREATE | fresh/lock/bump tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, write_catalog_definition  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:299
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID  # base.py:53
from parrot.outputs.a2ui.catalog.basic import load_spec  # verified: tests/outputs/a2ui/test_catalog_parity.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:299  def write_catalog_definition(path: Path, *, catalog_id: str = DEFAULT_CATALOG_ID) -> None   (writes json.dumps(..., indent=2, sort_keys=True) + "\n"); anchor occurrences: 1
# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:53  DEFAULT_CATALOG_ID = "https://parrot.dev/catalogs/v1"   (anchor occurrences: 1)
# document schema `catalog_definition.json`: additionalProperties false; top-level keys $schema,$id,protocolVersion,$defs,title,description,catalogId,instructions,components,functions
```

### Does NOT Exist
- ~~a committed Parrot-catalog JSON artifact today~~ — only the in-memory export exists (the viz-core draft under artifacts/ is gitignored)
- ~~`catalogVersion` top-level key~~ — forbidden by the document schema
- ~~package-data for the artifact~~ — it is a repo file for tests and vendoring, not a runtime resource

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#write_catalog_definition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#export_catalog_definition"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Add the constant and the `title`.
2. Add `main()`; generate the artifact and the lock with it.
3. Write the tests, including the mutation test for the version-bump rule.
4. Commit the generated files together with the code.

### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)
# AFTER `DEFAULT_CATALOG_ID = "https://parrot.dev/catalogs/v1"` (base.py:53, occurrences: 1): `PARROT_CATALOG_VERSION: Final[str] = "1.1.0"` (add `Final` import only if missing — verify with grep).
### File `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py` (MODIFY)
# FILL IN: in `export_catalog_definition` return dict add `"title": f"parrot-catalog@{PARROT_CATALOG_VERSION}"` when `catalog_id == DEFAULT_CATALOG_ID` — bounded by D12.
```python
def main(argv: Sequence[str] | None = None) -> int:
    """``--write PATH`` writes the artifact + sibling version.lock; ``--check`` compares and returns 1 on drift."""
    # FILL IN: argparse; lock = {"version": PARROT_CATALOG_VERSION, "schema_sha256": sha256(json of document minus title)} — bounded by spec M5.
```
### Generated files
`python -m parrot.outputs.a2ui.catalog.export --write packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` (also writes `version.lock`). Commit both. **Why**: a stale artifact must fail CI.

**FILL IN checklist**
- [ ] CLI argparse + lock writer
- [ ] generated files committed
- [ ] tests

---

## Acceptance Criteria

- [ ] `export --check` equals the committed artifact; it validates against `catalog_definition.json`; `title == 'parrot-catalog@1.1.0'`.
- [ ] `version.lock.schema_sha256` equals the artifact hash (title excluded); a mutated schema without a lock update fails the bump test.
- [ ] With the gate closed the artifact has no reaction functions, no `interactions` and no `aggregate`.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
def test_committed_artifact_is_fresh():
    assert main(["--check", str(ARTIFACT)]) == 0
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5974 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: 
**Date**: 
**Notes**: 

**Deviations from spec**: none
