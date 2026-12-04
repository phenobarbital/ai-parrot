# TASK-5978: Documentation — wiki/outputs/a2ui-system-a-and-interactions.md

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-5972, TASK-5973, TASK-5975, TASK-5976, TASK-5977
**Assigned-to**: unassigned

---

## Context

Spec §10 and `docs.policy: required`: the wiki page documents the vocabulary and phases, the guide, severities by call site, the re-vendor procedure and the version-bump rule, and the closed-gate rollout (R7, R3-4).

**Spec v0.6 (re-verified against `68161073fa`)**: the page also covers D23–D25 and the rollout evidence.

---

## Scope

**Ladder**: R7 · docs.policy required · est. one wiki page

- Create the page from `sdd/templates/techwiki-page.md` documenting: vocabulary, phase table and gate rules (starts closed; TASK-5979 opens it), `KPICard.aggregate` and the linked-canvas exception, severities and the call-site table, strip semantics (D18), baking, the re-vendor procedure (`--target svelte|report-builder`, shared golden), the version-bump rule; validation context and partial updates (`existing_components`, `VALIDATION_CONTEXT_INCOMPLETE`, origin rules on incoming components only); the D25 baseline guard and its CI step; the enablement evidence of AC18; the `/$overlay` static-lane limitation.
- Run `parrot sdd techwiki check --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --root .`; fix until green.

**NOT in scope**:
- Any code change

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-system-a-and-interactions.md` | CREATE | the wiki page |
| `wiki/_index.yaml` | MODIFY | register the page if the index requires an entry (verify with the techwiki check) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
# no Python imports; the page documents parrot.outputs.a2ui.catalog.parrot._interactions and parrot.outputs.a2ui.catalog._conformance
```

### Existing Signatures to Use
```python
# template: sdd/templates/techwiki-page.md ; config: sdd/config.json `techwiki` (source_dir wiki, index_file wiki/_index.yaml)
# check: parrot sdd techwiki check --spec <spec> --root .
```

### Does NOT Exist
- ~~a wiki page for this feature today~~ — new
- ~~a manually written API reference~~ — the techwiki generator documents the api_modules

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-system-a-and-interactions.md", "action": "CREATE"},
    {"path": "wiki/_index.yaml", "action": "MODIFY"}
  ],
  "contract_symbols": [

  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Copy the template and fill the sections from the spec.
2. Register in the index if the check demands it.
3. Run the check.

### File wiki/outputs/a2ui-system-a-and-interactions.md (CREATE)
# FILL IN: sections per Scope, written from the merged code (not from the spec text) — bounded by AC13.
### File wiki/_index.yaml (MODIFY)
# FILL IN: only if `techwiki check` reports the page unregistered — verify first with `grep -n outputs wiki/_index.yaml`.

**FILL IN checklist**
- [ ] page sections
- [ ] index entry if required

---

## Acceptance Criteria

- [ ] Run `parrot sdd techwiki check --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --root .` by hand: it passes (it is not a registered test runner, so it is an acceptance step, not a Validation Command).
- [ ] The page states that the gate starts closed and names TASK-5979.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_techwiki_check.py -q`

---

## Test Specification

```python
# docs task: the manual `parrot sdd techwiki check` is the real gate; the pytest command only guards the checker itself
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5978 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: wiki/outputs/a2ui-system-a-and-interactions.md covers vocabulary and phase table, closed gate (TASK-5979 named), aggregate and linked-canvas exception, severities/call-site table, strip, D23-D25, inline lane, baking and the /$overlay limitation, artifact/lock/baseline guard and CI step, re-vendor, AC18 evidence. 'parrot sdd techwiki check' reports 'Docs: required - ok'. wiki/_index.yaml needed no entry (it registers sections only). Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
