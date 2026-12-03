# TASK-5975: scripts/a2ui/revendor.py: artifact, fixtures and goldens into svelte / report-builder (M5)

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-5974, TASK-5971
**Assigned-to**: unassigned

---

## Context

Spec M5 'Re-vendoring', R3-5, R3-6: one script, `--target svelte|report-builder`, merging a generated block into the target's `SOURCE.md`, never running git there. E1 is vendored byte-identically as `valid/cross_filter.json` **and** `interactions-agent-authored.json` (svelte).

**Spec v0.6 (re-verified against `68161073fa`)**: vendoring a candidate into a development checkout is allowed for renderer evidence and is not production enablement; production order requires a fresh artifact that passes the D25 guard.

---

## Scope

**Ladder**: R6 · reuses drift-test pattern, `EXAMPLES` · est. ~120 LOC

- Create `scripts/a2ui/revendor.py --target {svelte,report-builder} --path <checkout> [--subdir <dir>] [--render-fixtures]`: copies `parrot_catalog.json`, `version.lock`, rendered valid fixtures (from `EXAMPLES`, one file per example) with `expected.json` (valid: `{requires, degrades}`; invalid: `{codes}`), and refreshed lowered goldens; layout per target is a table in the script (svelte: `src/lib/components/agents/canvas/a2ui/{schema,__fixtures__/agent-output}`; report-builder: `--subdir`).
- `--target svelte` also writes E1 as `__fixtures__/agent-output/interactions-agent-authored.json`, byte-identical to `valid/cross_filter.json`.
- Merge the generated block into an existing `SOURCE.md` between `<!-- BEGIN ai-parrot parrot-catalog -->` / `<!-- END ai-parrot parrot-catalog -->` (append when absent), leaving everything else byte-for-byte; re-running replaces, never duplicates.
- `--render-fixtures` writes the valid fixtures into `packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output/valid/` (used by TASK-5976).
- Tests appended to `test_export_artifact.py`: merge SOURCE.md, `--subdir`, shared golden byte-identical, `expected.json` shape, fixtures equal the dicts.

**NOT in scope**:
- Committing in the target repo (the target repo does that in its own PR)
- The invalid fixtures (TASK-5976)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/a2ui/revendor.py` | CREATE | the re-vendor CLI |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | revendor tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES  # TASK-5971
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION  # TASK-5974
```

### Existing Signatures to Use
```python
# `scripts/a2ui/` is created by TASK-5974 (check_catalog_version.py); it did not exist at decomposition
# lowered goldens: packages/ai-parrot/tests/outputs/a2ui/golden/{kpicard,infocard,datatable,chart,map,...}_lowered.json
# drift-test pattern: packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py
```

### Does NOT Exist
- ~~`scripts/a2ui/revendor.py`~~ — new (`scripts/a2ui/` itself is created by TASK-5974's `check_catalog_version.py`)
- ~~running git in the target checkout~~ — the script never does
- ~~rewriting the target's `SOURCE.md` outside the markers~~ — merge only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "scripts/a2ui/revendor.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#write_catalog_definition"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Table-driven layout per target.
2. Fixture rendering from `EXAMPLES` — because the prompt example is the golden.
3. `SOURCE.md` marker merge with an idempotence test.
4. CLI wiring and tests on a tmp tree.

### File `scripts/a2ui/revendor.py` (CREATE)
```python
TARGETS = {"svelte": {"schema": "src/lib/components/agents/canvas/a2ui/schema", "fixtures": "src/lib/components/agents/canvas/a2ui/__fixtures__/agent-output"},
           "report-builder": {}}   # report-builder layout comes from --subdir
BEGIN, END = "<!-- BEGIN ai-parrot parrot-catalog -->", "<!-- END ai-parrot parrot-catalog -->"
def merge_source_md(existing: str | None, block: str) -> str: ...   # FILL IN: replace between markers or append; byte-identical elsewhere
def render_fixtures(out_dir: Path) -> None: ...                     # FILL IN: json.dumps(EXAMPLES[n]["surface"], indent=2, sort_keys=True) per example + expected.json
def main(argv=None) -> int: ...                                     # FILL IN: argparse --target --path --subdir --render-fixtures; never run git
```
**Why**: determinism (sorted keys) is what makes the byte-identical shared golden and the drift tests possible.

**FILL IN checklist**
- [ ] argparse and layout table
- [ ] merge function
- [ ] expected.json writer
- [ ] tests

---

## Acceptance Criteria

- [ ] `revendor` into a tmp tree with an existing `SOURCE.md` keeps the original text byte-for-byte outside the markers and inserts the block once; a second run replaces it.
- [ ] `--target report-builder --subdir X` honours the subdir.
- [ ] `--target svelte` writes `valid/cross_filter.json` and `interactions-agent-authored.json` byte-identical.
- [ ] `expected.json` has `requires`/`degrades` for valid and `codes` for invalid fixtures.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
def test_revendor_shared_golden(tmp_path):
    assert main(["--target","svelte","--path",str(tmp_path)]) == 0
    d = tmp_path / "src/lib/components/agents/canvas/a2ui/__fixtures__/agent-output"
    assert (d / "interactions-agent-authored.json").read_bytes() == (d / "valid/cross_filter.json").read_bytes()
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5975 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: scripts/a2ui/revendor.py (table-driven layout, SOURCE.md marker merge, fixtures rendered from EXAMPLES with expected.json valid entries that preserve other keys, lowered goldens copied, shared golden byte-identical, never runs git). Report-builder requires --subdir. degrades is {phase1: 0} for fixtures whose requires fit phase 1 and {} for deferred ones (they are not rendered in phase 1). 19/19 tests pass in test_export_artifact.py. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
