# TASK-6136: Documentation — `host_endpoint` kind (linked surfaces wiki + renderer guide) and bindable KPICard props

**Feature**: FEAT-972 — Host-served linked data source for A2UI surfaces
**Spec**: `sdd/specs/a2ui-linked-host-source.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6130, TASK-6134, TASK-6135
**Assigned-to**: unassigned

---

## Context

Spec Module 6 / §10 (docs policy `required`). Two existing wiki pages document the feature once the code is in:
the linked-surfaces page (what the kind is, its rules, the host wire contract, what "static" means on a pinned
surface, recipe-backed refusal, `editable: false` enforced for host params only) and the renderer guide (what a
renderer must implement, the KPICard row gains bindable `trend` / `comparisonPeriod`, §9 gains the deferred
bindable `Chart.y`). It runs last so the text describes merged behaviour (depends transitively on every code task).

---

## Scope

**Ladder (M6)**: R6 · both pages exist (`wiki/outputs/a2ui-linked-surfaces.md:45`,
`wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md:494`, `:582`) · est. ~0 LOC (docs)

- `a2ui-linked-surfaces.md`, under `### Source kinds`: the `host_endpoint` kind and fields; `host` and `endpoint`
  rules and why; the host endpoint request/response table; static on a pinned surface (snapshot required, never
  refreshed or served by the server; `/sources/{key}/data` 404); when to choose it over `query_slug`; a recipe-backed
  surface cannot carry a host source; `editable: false` enforced for host parameters only.
- Renderer guide: a new section (before `## 9. Not in scope, and what it would take`) on implementing host sources —
  the `hosts` map and who may supply it, in-browser endpoint + origin checks before any header is obtained,
  `redirect: 'error'`, request, 204/404, snapshot-only subgraph, no lane fallback, server refresh never overwrites
  static keys — with `contract/fixtures/envelopes/linked_host_endpoint.json` as the worked example; the KPICard row
  (494) gains bindable `trend` / `comparisonPeriod`; §9 gains "bindable `Chart.y`" (deferred).
- `parrot sdd techwiki check` passes.

**NOT in scope**: any code; API-module autodocs beyond what `techwiki check` requires.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-linked-surfaces.md` | MODIFY | `host_endpoint` kind section |
| `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` | MODIFY | renderer section, KPICard row, §9 bullet |

---

## Codebase Contract (Anti-Hallucination)

> Re-verified on `dev` at `0a49e54652`: `### Source kinds` (a2ui-linked-surfaces.md:45), the KPICard row (guide:494)
> and `## 9. Not in scope, and what it would take` (guide:582) count 1 each. No drift.

### Existing anchors
```markdown
### Source kinds                                                                                           <!-- a2ui-linked-surfaces.md:45 -->
| `KPICard` | `value`, `delta` (scalar or `{path}`), `trend`, `unit`, `comparisonPeriod` |                   <!-- guide:494 -->
## 9. Not in scope, and what it would take                                                                 <!-- guide:582 -->
```

### Does NOT Exist
- ~~a host registry in `$lib/config`~~ — do not document one; `hosts` comes only from the embedding application.
- ~~a parrot-server proxy for host sources~~ — do not document one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-linked-surfaces.md", "action": "MODIFY"},
    {"path": "wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

- Describe what the merged code does (read TASK-6127..6135 Completion Notes for any recorded deviation).
- State the compatibility limitation (spec §7): renderers that predate the kind (incl. `examples/a2ui/static/linked.js`)
  are not guaranteed to show the snapshot; producers emit `host_endpoint` only to renderers known to implement it.
- Mention that the catalog artifact version was bumped (TASK-6135) and consumers re-vendor with `scripts/a2ui/revendor.py`.

---

## Implementation Blueprint

### Steps (in order)
1. Linked-surfaces page — *why*: §10 first and third bullets.
2. Renderer guide — *why*: §10 second bullet.
3. `parrot sdd techwiki check` — *why*: AC18.

### `wiki/outputs/a2ui-linked-surfaces.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF '### Source kinds' a2ui-linked-surfaces.md → 45) -->
<!-- Inside that section, after the existing kinds: -->
#### `host_endpoint` (FEAT-972)
<!-- FILL IN: bounded by spec §10 bullets 1 and 3 and spec §2 (example, endpoint rule, host id, wire table, Python table) -->
```

### `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` (MODIFY)
```markdown
<!-- (1) occurrences: 1 (verified: grep -cF '| `KPICard` | `value`, `delta` (scalar or `{path}`), `trend`, `unit`, `comparisonPeriod` |' → 494) -->
| `KPICard` | `value`, `delta` (scalar or `{path}`), `trend` (`up`/`down`/`flat` or `{path}`), `unit`, `comparisonPeriod` (string or `{path}`) |

<!-- (2) occurrences: 1 (verified: grep -cF '## 9. Not in scope, and what it would take' → 582) -->
<!-- BEFORE it: a new numbered section "Host-served sources (`host_endpoint`)" — FILL IN per spec §10 bullet 2 -->
<!-- INSIDE §9: a bullet "Bindable `Chart.y` — deferred (FEAT-972 §1 Non-Goals)" -->
```

### FILL IN checklist
- [ ] Both sections' text — bounded by spec §10 and §2.
- [ ] Renumber later sections of the guide only if the new section is numbered (keep existing anchors stable otherwise).

---

## Acceptance Criteria

- [ ] AC18 — both pages document the kind and the KPICard bindable props; `parrot sdd techwiki check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_contract_envelopes.py -q` (the worked-example fixture the renderer guide cites still validates)

Non-runner checks (run by hand): `parrot sdd techwiki check` (AC18); `grep -cF 'host_endpoint' wiki/outputs/a2ui-linked-surfaces.md wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` (≥ 1 each).

---

## Test Specification

No automated tests (docs-only); `parrot sdd techwiki check` is the gate.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug a2ui-linked-host-source --feature-id FEAT-972 --spec sdd/specs/a2ui-linked-host-source.spec.md --index sdd/tasks/index/a2ui-linked-host-source.json`).
2. TASK-6130, TASK-6134, TASK-6135 must be `done`. 3. Read spec §10, §2, §7. 4. Mark `"in-progress"`.
5. Write. 6. Validation Commands. 7. Commit only the two pages.
8. `parrot sdd task close TASK-6136 a2ui-linked-host-source verified`. 9. Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (fallback sequential loop; parrot-sdd-coder unavailable)
**Date**: 2026-12-05
**Notes**: Linked-surfaces page: host_endpoint row + section (fields, host/endpoint rules, wire table, static-on-pin table, recipe-backed refusal, editable:false, compatibility, version bump). Renderer guide: KPICard row, new §8b before §9 (unnumbered-safe, anchors kept), Chart.y deferral bullet in §9. 'parrot sdd techwiki check' needs --spec: with sdd/specs/a2ui-linked-host-source.spec.md -> 'Docs: required — ok'. contract envelopes test passes (11).

**Deviations from spec**: none
