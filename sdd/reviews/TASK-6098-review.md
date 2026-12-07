# Code Review: TASK-6098 — Open the `filterbar-v2` gate (M8)

**Spec**: sdd/specs/a2ui-filterbar-catalog-gate.spec.md
**Reviewed files**: catalog/base.py, catalog/parrot/_interactions.py, catalog/parrot/spec/{parrot_catalog.json, version.lock},
scripts/a2ui/revendor.py, tests: catalog/{test_export_artifact, test_filterbar_gate, test_guide, test_interactions,
test_system_a_props}.py, conformance/test_agent_output_golden.py (commits f10b41b533, 6d6a78e587)
**Overall verdict**: ⚠ Approved with notes (one major found and fixed in review)

---

## Summary
The gate opens exactly as specified: `ENABLED_FEATURES = {"filterbar-v2"}`, version 1.2.0, artifact and lock regenerated
(freshness and D25 guard pass), release-default assertions flipped, closed-state tests now build the closed state
explicitly instead of tolerating new vocabulary. The `revendor.py` guard change is correct: it accepts svelte's
`{bar, dataModel}` wrapper only when its `bar` equals the golden, still refuses any differing bar or bare component, and
keeps the wrapper's `dataModel`. One cross-task risk was found and fixed: FEAT-950 TASK-5979 would have replaced the gate
set and reused version 1.2.0.

## Findings

### 🔴 Critical
None.

### 🟡 Major (fixed in review)
- **[sdd/tasks/active/TASK-5979-open-phase1-gate.md:26, :112, :129, :144]** TASK-5979 (opens `cross-filter`) told its
  implementer to set `ENABLED_FEATURES = frozenset({"cross-filter"})` and bump to `1.2.0`. After this task that would
  silently close the FilterBar gate and collide with the version. Fixed: amendment block + union set + "next minor above
  dev (1.3.0)" in that task file.

### 🟢 Minor / Suggestions
- **[catalog/parrot/_interactions.py:36]** The comment still said the gate starts closed and TASK-5979 opens it with
  `{"cross-filter"}`. Fixed in review.
- **[tests/.../test_interactions.py `test_gate_starts_closed`, conformance/test_agent_output_golden.py
  `test_the_gate_is_closed_by_default_…`]** Names now read wrong (they assert `{"filterbar-v2"}`); assertion-only scope kept
  the names. Rename when TASK-5979 rewrites them.
- **[scripts/a2ui/revendor.py]** The verify step parses the golden with `json.loads` and the write step with `_read_json`;
  same file read twice through two helpers. Harmless.
- **Accepted by Juan (5 Dec 2026)**: Map's wildcard sentence ("Map takes no `interactions` in this version.") now appears in
  the prompt, because `⟦*|…⟧` prose shows when any feature is enabled.

## Deferred Findings
| Severity | Title | Issue ID | Filed By |
|----------|-------|----------|----------|
| none     | n/a (the major was fixed in review) | n/a | n/a |

## Acceptance Criteria Check
| Criterion | Status | Notes |
|-----------|--------|-------|
| AC17: ran after FEAT-1078 merged with parity evidence | ✅ | svelte merge f6a26548; svelte P1–P5/P10/P11 15/15; parrot M4 parity tests green |
| AC17: gate opened, version bumped, artifact + lock regenerated | ✅ | 1.2.0; export freshness and `check_catalog_version.py` pass |
| AC17: only release-default assertions updated; baseline and closed/open fixture tests untouched | ✅ with deviation | two extra test files (test_guide.py, test_system_a_props.py) set the closed state explicitly; recorded in the Completion Note |
| AC17: re-vendored | ✅ svelte / ⏳ report-builder | svelte branch `chore/revendor-catalog-filterbar-v2` (053dae8f4, a2ui vitest green); report-builder re-vendor is FEAT-035 TASK-160 (operator decision) |
| AC2: export --check and D25 guard pass | ✅ | |

## Adversarial Cross-Check
Reviewer: `codex` (sdd/config.json), neutral brief, read-only. Output: `/tmp/claude-1000/sdd-logs/reviews/TASK-6098-codex.txt`.
| Finding | Disposition | Reason |
|---------|-------------|--------|
| P2: report-builder re-vendor outstanding | REJECT | Deliberate: report-builder FEAT-035 TASK-160 owns that re-vendor and its tests; recorded in the Completion Note |
| Map wildcard sentence changes the prompt | CONFIRM (accepted) | Juan accepted it on 5 Dec 2026 |
| revendor guard safe (wrapper bar compared, differing shapes refused before writes) | CONFIRM | Matches the code at revendor.py and the new test |
| Closed-state tests keep their assertions | CONFIRM | They monkeypatch the empty set; no tolerance added |
| (not raised by codex) TASK-5979 would replace the set and reuse 1.2.0 | CONFIRM (Claude) | Fixed in review |

Verification by the operator: gate tests 92 passed after the review fixes; a2ui suite fails the same 38 tests as dev
`f74aa44732`, none new.

## Positive Highlights
- Stopped twice for a decision instead of widening scope silently (wildcard prose; extra tests).
- The guard fix comes with a test for the wrapper, the bare form and a differing bar, with a whole-tree snapshot.
