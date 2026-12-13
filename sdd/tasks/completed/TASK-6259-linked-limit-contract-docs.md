# TASK-6259: Documentation — linked-source limit and offset contract

**Feature**: FEAT-994 — Linked-source requested-limit parity
**Spec**: `sdd/specs/fixgroup-df1fd460df18.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6258
**Assigned-to**: unassigned
**Discovered-from**: `issue:7054d70e4d2d`

## Context

The FEAT-598 spec still says canonical conditions map limit into dialect keys while
forbidding querylimit, and prescribes an unconditional fetch cap. The actual contract is
lane-time precedence. Document the behavior verified by TASK-6258's shared fixture.

## Scope

**Ladder**: R6 · reuses wiki/outputs/a2ui-linked-surfaces.md:208 and original spec:1060 · 0 production LOC.

Update the existing wiki page and original spec to distinguish canonical conditions,
requested limit, fetch cap and offset. Reference the new shared fixture. Preserve the
original feature identity/status and unrelated content.

**NOT in scope**: code, schemas, new pages, unrelated documentation corrections.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/outputs/a2ui-linked-surfaces.md` | MODIFY | Document requested-limit precedence and fixture evidence |
| `sdd/specs/a2ui-linked-surfaces.spec.md` | MODIFY | Reconcile original canonical and fetch-limit requirements |

## Codebase Contract (Anti-Hallucination)

### Verified References

- `executor._conditions_for` — packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py:200–222.
- `derive_conditions` — packages/ai-parrot/src/parrot/outputs/a2ui/linked/conditions.py:17–38.
- Browser `fetchSource` — packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts:62.
- TASK-6258 creates packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json.
- Original M5 skeleton at sdd/specs/a2ui-linked-surfaces.spec.md:455 uses unconditional max_fetch_rows.
- Original derivation rules at :1060 and unbounded-fetch note at :1070 are contradictory.
- Existing wiki limit sentence at wiki/outputs/a2ui-linked-surfaces.md:208.

### Does NOT Exist

- No new public interfaces or canonical limit key; no implementation imports in this task.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/outputs/a2ui-linked-surfaces.md", "action": "MODIFY"},
    {"path": "sdd/specs/a2ui-linked-surfaces.spec.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#_conditions_for",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/conditions.py#derive_conditions"
  ]
}
```

## Implementation Blueprint

### Steps

1. Read TASK-6258's fixture and completed validation — document the tested behavior.
2. Update the wiki and original spec anchors below — remove incompatible formulas everywhere in those files.
3. Run documentation validation and the existing contract tests — verify references remain accurate.

### `wiki/outputs/a2ui-linked-surfaces.md` (MODIFY)

Verified unique anchor (1 occurrence, :208):

```text
- `querylimit` capped at 5000 rows per fetch (`DEFAULT_MAX_FETCH_ROWS`); `request.limit` may lower it, never raise it
```

Expand this into precise requested-limit behavior: missing/null/zero selects the configured
cap (default 5000); smaller positive limit wins; larger limit clamps. `_offset` remains
independent and is omitted for absent/zero. Canonical conditions never represent request.limit;
fetch lanes calculate querylimit. Keep probe behavior distinct. Cite the shared fixture using
a commit-pinned repository URL after TASK-6258 commits; follow sdd/templates/techwiki-page.md
for links and retain the page's established layout.

### `sdd/specs/a2ui-linked-surfaces.spec.md` (MODIFY)

Verified unique anchor (1 occurrence, :1065):

```text
### `derive_conditions` rules (M1; binding for every executor; fixtures are the contract)
```

Replace the contradictory mapped-limit clause: only offset maps to _offset, while request.limit
remains in SourceRequest and is applied at fetch time. Preserve parity with
build_conditions minus querylimit/refresh. Find every unconditional `querylimit = max_fetch_rows`
and `{'querylimit': max_fetch_rows}` requirement (including M5/M11/S8 and acceptance criteria)
and use the requested-limit/cap formula. Mention zero fallback and the shared fixture.
Never alter unrelated behavior, the original feature ID, or completion status.

### FILL IN checklist

- [ ] Reconcile all stale fetch-cap statements in the two declared files.
- [ ] Link the new fixture with a real implementation commit reference.

## Acceptance Criteria

- [ ] Wiki and original spec explicitly agree on absent/null/zero/smaller/larger semantics.
- [ ] Canonical conditions, fetch cap, requested limit and offset are distinguished.
- [ ] No unconditional-cap requirement remains that contradicts normal requested-limit behavior.
- [ ] `parrot sdd techwiki check --spec sdd/specs/fixgroup-df1fd460df18.spec.md --root .` succeeds.
- [ ] No source changes and no unrelated edits.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py packages/ai-parrot/tests/outputs/a2ui/linked/test_derive_conditions.py -q`
- `parrot sdd techwiki check --spec sdd/specs/fixgroup-df1fd460df18.spec.md --root .`

## Test Specification

Reuse the existing tests and TASK-6258 fixture; do not write prose-mirroring tests.
Run the techwiki command in AC4 separately as a documentation check.

## Agent Instructions

Run only after TASK-6258 is done; consume its fixture and implementation commit.
Use the feature worktree, preserve other agents' edits, and follow sdd-start finalization
with exact commit evidence. Save logs under the main checkout's artifacts/logs/FEAT-994/.
Claim actor: agent:sdd-fix:16e7746d. Original issue.files is empty: sdd-done must not fabricate
file evidence or silently close it; report any unresolved closeout limitation to the owner.

## Completion Note

- Task: TASK-6259
- Feature: fixgroup-df1fd460df18
- Implementation SHA: 03fc892a03d8f7c15578c95487daca08c9169949
- Closed at (UTC): 2026-12-08T23:13:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 194.8s · Tokens: 1470944/8513 |
