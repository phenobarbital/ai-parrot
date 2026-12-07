# TASK-6160: `parrot-catalog@1.7.0` — version bump, export, artifact tests, re-vendor proof

**Feature**: FEAT-979 — A2UI catalog: per-dashboard hero title style (`InfoCard.titleStyle`)
**Spec**: `sdd/specs/a2ui-hero-title-style.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6158, TASK-6159 — **and navigator-svelte FEAT-1086 M1 merged on its `dev` (external gate)**
**Assigned-to**: unassigned

---

## Context

Spec M2 (D6, D7) and the artifact half of M3.

> **BLOCKED — DO NOT RUN until navigator-svelte FEAT-1086 M1 (`sdd/specs/a2ui-hero-title-style.spec.md` in navigator-svelte:
> the renderer reads `titleStyle`, plain default) is MERGED on navigator-svelte `dev`.** D7 / FEAT-977 rule: the catalog never
> offers a prop before a renderer draws it. Before starting, the implementer (or orchestrator) verifies the merge, e.g.
> `git -C <navigator-svelte> fetch origin dev && git -C <navigator-svelte> log origin/dev --oneline --grep 'FEAT-1086'` shows the
> M1 commits, and records the merge sha in the Completion Note. If it is not merged, stop and mark the task blocked; do not export.

Until this task runs, `test_export_artifact.py::test_committed_artifact_is_fresh` (and any other artifact-freshness check) is red on
the feature branch, because TASK-6158 changed the schema. This task makes it green.

---

## Scope

- Bump `PARROT_CATALOG_VERSION` to `"1.7.0"` (`base.py:56`).
- Regenerate artifact + lock with `python -m parrot.outputs.a2ui.catalog.export --write <abs path>`. Never hand-edit either file.
- `test_export_artifact.py:49`: `"parrot-catalog@1.6.0"` → `"parrot-catalog@1.7.0"`.
- `test_infocard_title_style.py`: add `test_enum_in_artifact` — the exported artifact's InfoCard has `titleStyle` with enum
  `["editorial","plain"]` (parse the JSON, do not substring-match).
- Wiki page: add "(catalog 1.7.0)" to the `### Hero title style` heading or first sentence written by TASK-6159.
- Re-vendor proof on SCRATCH copies (never the real checkouts): `scripts/a2ui/revendor.py --target svelte --path <scratch copy>`
  and `--target report-builder --path <scratch copy> --subdir <dir>`; record both outputs in the Completion Note.

**NOT in scope**: committing anything in navigator-svelte or report-builder (their own M2 / follow-up does that).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY (generated) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY (generated) |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py` | MODIFY |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

Verified on `dev` `c13c2a6a6f`.

### Verified Imports

```python
import json
from pathlib import Path
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION
```

### Existing Signatures to Use

- `PARROT_CATALOG_VERSION: Final[str] = "1.6.0"` (`base.py:56`, occurrences 1).
- `test_export_artifact.py:49`: `assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.6.0"` (occurrences 1).
- Artifact path from a test file: `Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"`
  (pattern `test_infocard_banner.py:14`).
- Export CLI: `python -m parrot.outputs.a2ui.catalog.export --write|--check <ABSOLUTE path to parrot_catalog.json>`.
- Guard: `python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"` (no bypass flag).
- Re-vendor: `python scripts/a2ui/revendor.py --target svelte --path <checkout> [--render-fixtures]`;
  `--target report-builder --path <checkout> --subdir <dir>` (report-builder's dir is `reportbuilder/schemas/a2ui_catalog`).
- FILL IN at run time: locate the InfoCard entry in the artifact JSON (inspect the generated file's structure; do not guess the key path).

### Does NOT Exist

- No bypass flag on `check_catalog_version.py`.
- No hand-editable section in the artifact or lock.

---

## Complexity Contract

One new test function, ≤ 15 lines.

---

## Implementation Blueprint

### Steps (in order)

1. Verify the FEAT-1086 M1 merge (Context). Stop if absent.
2. Bump the version — first, because the export stamps it into the artifact title.
3. Run `export --write` with the absolute artifact path.
4. Update the two tests and the wiki line.
5. Run the Validation Commands, including the version guard.
6. Re-vendor into scratch copies (`cp -r` of each checkout into the scratchpad or `/tmp/claude-$(id -u)/…`, or `git worktree add --detach` in a scratch dir); record outputs.

### `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'PARROT_CATALOG_VERSION: Final' base.py → line 56)
PARROT_CATALOG_VERSION: Final[str] = "1.7.0"
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '"parrot-catalog@1.6.0"' → line 49)
    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.7.0"
```

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py` (MODIFY)

```python
# AFTER test_enum_in_schema
ARTIFACT = Path(__file__).resolve().parents[4] / "src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"


def test_enum_in_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    # FILL IN: reach the InfoCard component schema inside `document` and assert
    # its properties["titleStyle"]["enum"] == ["editorial", "plain"] and "titleStyle" not in its required — bounded by AC1.
    ...
```

### FILL IN checklist

- [ ] Artifact key path for InfoCard.
- [ ] Completion Note: FEAT-1086 M1 merge sha; `export --check` clean; version guard output; both re-vendor outputs; mutation check of
      `test_enum_in_artifact` (re-export without the prop on a scratch copy, or assert against a mutated copy of the dict).

---

## Acceptance Criteria

- [ ] Ran only after FEAT-1086 M1 was merged (sha recorded).
- [ ] `parrot-catalog@1.7.0` exported; lock regenerated; `export --check` clean; version guard passes.
- [ ] Artifact carries `InfoCard.titleStyle`; `test_enum_in_artifact` green and mutation-checked.
- [ ] Re-vendor proven on scratch copies of navigator-svelte and report-builder.
- [ ] Full Validation Contract green.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_title_style.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_infocard_banner.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_export.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_props.py packages/ai-parrot/tests/outputs/a2ui/catalog/test_spec_vendored.py packages/ai-parrot/tests/outputs/a2ui/test_catalog_parity.py -q`

Also run (not a test runner, so not a bullet; the implementer runs them and records the output):

```bash
python -m parrot.outputs.a2ui.catalog.export --check "$PWD/packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json"
python scripts/a2ui/check_catalog_version.py --base-commit "$(git merge-base HEAD origin/dev)"
```

---

## Agent Instructions

Commit as `feat(a2ui-hero-title-style): TASK-6160 — parrot-catalog 1.7.0`. Never push. Never commit in the scratch copies.

---

## Completion Note

Gate: navigator-svelte FEAT-1086 M1 verified merged via `gh api repos/Trocdigital/navigator-svelte/pulls/2489` (merged=true, base=dev, merged_at 2026-12-06T05:07:51Z), merge sha 58e09e482ecbbad17d4425695cb0be5599bfe798 (not present in the local navigator-svelte clone, which was not fetched; nothing in it was touched).
Done: PARROT_CATALOG_VERSION 1.7.0; artifact + lock regenerated with `export --write` (InfoCard key path: components/InfoCard/properties/titleStyle); `export --check` rc=0; `check_catalog_version.py`: "schema changed, version bumped 1.6.0 -> 1.7.0". test_export_artifact pin updated; test_enum_in_artifact added (parses JSON); wiki heading line "(catalog 1.7.0)".
Mutation check of test_enum_in_artifact (on a deepcopy of the parsed dict): dropping titleStyle and reducing the enum both make the assertion fail.
Validation Commands pytest set: 139 passed, 3 xfailed (test_committed_artifact_is_fresh green).
Re-vendor proof on SCRATCH copies (only the a2ui subtrees were copied, to the session scratchpad; real checkouts only read): `revendor.py --target svelte --path <scratch>/svelte` and `--target report-builder --path <scratch>/rb --subdir reportbuilder/schemas/a2ui_catalog` both exited cleanly with no output beyond navconfig warnings; both vendored parrot_catalog.json carry title parrot-catalog@1.7.0 and titleStyle (2 occurrences each).
Note: the real navigator-svelte/report-builder worktrees show unrelated pre-existing untracked files; not caused by this task.
