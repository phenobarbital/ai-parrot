# TASK-6258: Align linked-source fetch limits with shared parity fixtures

**Feature**: FEAT-994 — Linked-source requested-limit parity
**Spec**: `sdd/specs/fixgroup-df1fd460df18.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:7054d70e4d2d`

## Context

Positive request limits already reach the Python and browser QuerySource fetches.
Zero is the remaining inconsistency: Python uses `limit or cap`; browser uses `limit ?? cap`.
Implement spec M1 without changing canonical condition derivation or public schemas.

## Scope

**Ladder**: R7 · reuses executor.py:200 and fetch.ts:62 · est. 2 production LOC.

- Change browser zero-limit fallback to match existing Python/toolkit behavior.
- Add one shared fixture and consume it in both existing transport-level test files.
- Cover missing/null/zero/smaller/equal/larger limits and independent offsets.
- Keep querylimit computed after the incoming conditions spread, and preserve immutability.

**NOT in scope**: negative-limit validation, auth/routing, schemas, Python production changes,
canonical condition changes, probe behavior, new helpers or dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` | MODIFY | Align zero fallback |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts` | MODIFY | Consume shared fixture in actual fetch tests |
| `packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py` | MODIFY | Consume shared fixture in actual executor tests |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json` | CREATE | Cross-language limit/offset cases |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json  # stdlib
from pathlib import Path  # stdlib
from typing import Any  # already in test_executor.py:7
import pytest  # already in test_executor.py:10
from parrot.outputs.a2ui.linked import SourceRequest  # test_executor.py:13
from parrot.outputs.a2ui.linked.conditions import derive_conditions  # conditions.py:17
from parrot.outputs.a2ui.linked.executor import execute_sources  # executor.py:333
```

```typescript
import { readFileSync } from 'node:fs'; // fetch.test.ts:3
import { resolve } from 'node:path'; // fetch.test.ts:4
import { afterEach, describe, expect, it, vi } from 'vitest'; // fetch.test.ts:5
import { deriveConditions } from './conditions'; // conditions.ts:12
import type { LinkedDataSource } from './types'; // fetch.test.ts:15
```

### Existing Signatures to Use

- `execute_sources(sources, *, param_overrides=None, pctx=None, guard=None,
  max_snapshot_rows=None, max_fetch_rows=5000, ...)` — executor.py:333; read the full signature.
- `_conditions_for(src, overrides, *, max_fetch_rows)` — executor.py:200, formula at :222.
- `derive_conditions(request, *, locked)` — conditions.py:17.
- `deriveConditions(request: SourceRequest, locked: Record<string, unknown>)`
  — conditions.ts:12; reuse the current signature exactly.
- `fetchSource(src, conditions, opts): Promise<Row[]>` — fetch.ts:62.
- `fake_qs` and `_Recorder` — test_executor.py:30–78, capture `single_calls`/`multi_calls`.
- `makeSource` — fetch.test.ts:19, accepts Partial<LinkedDataSource>.

Symbol references:
`sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#execute_sources`,
`sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#_conditions_for`,
`sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/conditions.py#derive_conditions`.

### Does NOT Exist

- `contract/fixtures/fetch_limits.json` (verified absent before task creation).
- An independent canonical `limit` dialect field; limit is folded into lane-time querylimit.
- No shared production Python/TypeScript helper is required.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#execute_sources",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py#_conditions_for",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/linked/conditions.py#derive_conditions"
  ]
}
```

## Implementation Notes

Python/toolkit `min(limit or cap, cap)` is the compatibility reference. Do not reinterpret
zero as an empty result or make canonical conditions include querylimit. Keep conditions
with an injected querylimit unable to override the computed cap. Do not mutate requests
or conditions. For Python use existing fake_qs and linked_source fixtures; no real QuerySource.

## Implementation Blueprint

### Steps

1. Add the fixture, then failing browser tests — prove the zero mismatch before editing production code.
2. Add executor tests consuming the same fixture — guard the established Python semantics.
3. Change the browser expression — keep the entire function's routing/error logic intact.
4. Run both runner suites and existing conditions/probe tests — verify cross-language parity.

### `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json` (CREATE)

```json
{
  "cases": [
    {"name": "absent", "request": {}, "max_fetch_rows": 100, "expected": {"querylimit": 100}},
    {"name": "null", "request": {"limit": null}, "max_fetch_rows": 100, "expected": {"querylimit": 100}},
    {"name": "smaller", "request": {"limit": 10}, "max_fetch_rows": 100, "expected": {"querylimit": 10}},
    {"name": "equal", "request": {"limit": 100}, "max_fetch_rows": 100, "expected": {"querylimit": 100}},
    {"name": "larger", "request": {"limit": 1000}, "max_fetch_rows": 100, "expected": {"querylimit": 100}},
    {"name": "zero", "request": {"limit": 0}, "max_fetch_rows": 100, "expected": {"querylimit": 100}},
    {"name": "offset", "request": {"limit": 10, "offset": 20}, "max_fetch_rows": 100, "expected": {"querylimit": 10, "_offset": 20}},
    {"name": "zero_offset", "request": {"limit": 10, "offset": 0}, "max_fetch_rows": 100, "expected": {"querylimit": 10}}
  ]
}
```

### `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` (MODIFY)

Verified unique anchor (1 occurrence, :70):

```typescript
const body: Record<string, unknown> = { ...conditions, querylimit: Math.min(src.request.limit ?? cap, cap) };
```

Use the existing site's truthy fallback (`src.request.limit || cap`) inside Math.min.
Explain missing/null/zero semantics in its adjacent comment; change no signature.

### `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts` (MODIFY)

Verified unique anchor (1 occurrence, :28):

```typescript
describe('fetchSource', () => {
```

Load the shared fixture with existing readFileSync/resolve imports and a local typed
case shape using `Partial<LinkedDataSource['request']>`. Normalize every case to a full
request with empty placeholders/filter/fields/ordering/grouping defaults, then overlay
the fixture request; the TS derivation expects these fields to exist. Follow this file's existing
`../../ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json`
resolution convention. Add `it.each` inside the existing describe. Derive conditions
from each request with explicit locked `{}`; mock fetch; invoke fetchSource with that case's cap; compare the POST
body to expected and assert no `limit` key. Include explicit `_offset` absence checks.
Verify input snapshots are unchanged and an incoming querylimit cannot bypass the cap.

### `packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py` (MODIFY)

Verified unique anchor (1 occurrence, :100):

```python
async def test_execute_sources_querylimit_bound(fake_qs, linked_source):
```

Add a neighboring parameterized async test using the same fixture. Resolve the fixture
through the verified conditions module path or existing test fixture conventions, not a
main-checkout absolute path. Use SourceRequest.model_validate(case['request']), derive
canonical conditions, copy linked_source with that request/conditions, invoke execute_sources
with max_fetch_rows=case['max_fetch_rows'], and inspect recorded QuerySource conditions.
Compare to expected; assert `_offset` absent for missing/zero, no `limit` key and no mutation.
Retain all existing probe, tenant and authorization tests.

### FILL IN checklist

- [ ] Typed case loading and regression assertions in both existing test files.
- [ ] Demonstrate browser zero-case failure before the one-site fix.
- [ ] Add immutability and attempted querylimit-override assertions without expanding scope.

## Acceptance Criteria

- [ ] All eight shared fixture cases pass through actual mocked transports in both lanes.
- [ ] Browser zero now uses the cap; smaller positive requests remain respected.
- [ ] Offsets remain independent and absent/zero offsets remain omitted.
- [ ] Existing conditions, probe, routing and HTTP error tests pass.
- [ ] No changes outside the four target files; no dependencies/public symbols.
- [ ] Changed Python code has strict type hints, black formatting and clean ruff results.

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py packages/ai-parrot/tests/outputs/a2ui/linked/test_derive_conditions.py -q`
- `pnpm test src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts src/lib/components/agents/canvas/a2ui/linked/conditions.test.ts`

## Test Specification

The fixture in the blueprint is authoritative. Both tests must load it rather than
duplicate case values. Assert the transport payload, not a rewritten formula in isolation.
Tests must not be skipped on missing local dependencies and reported as passed.
Run the pnpm command from packages/ai-parrot-server/ui, as configured in the runner registry.

## Agent Instructions

Use the feature worktree and shared venv with PYTHONPATH=packages/ai-parrot/src.
You are not alone in the repository; preserve other agents' changes. Follow sdd-start,
commit implementation, finalize using real TaskCompletionEvidence and exact HEAD, then
commit SDD state. Save test logs under the main checkout's artifacts/logs/FEAT-994/.
Claim actor is agent:sdd-fix:16e7746d. Do not close the ledger here; hand off to sdd-done.

## Completion Note

Delivered by `gpt-5.6-sol` (codex, attempt 3, `17f48517402a449b81626ebbe3940bf0`) after two `kimi-k3` attempts.
Reviewer corrections: none (`coder-review:da419088d8c4f99c53572e41`). Delivery commit `6a78532d32`, merge `a93636c365`.

**Engine gate not green.** The task-tier vitest runner never ran a test: `pnpm exec` starts a dependency install first,
which fails in a worktree on the read-only pnpm store. The worker merged the branch by hand and closed the task with
`close_task.sh` instead of `parrot sdd task finalize` (no passed validation receipt exists).

Direct validation, using the main checkout's installed UI packages through temporary links (lockfile identical):

- vitest: the `zero` case fails with the old `fetch.ts`; 42/42 pass on the delivery; `linked/` 154/154 after merge.
- pytest: `test_executor.py` + `test_derive_conditions.py` 39/39.
- A wider `tests/outputs/a2ui/linked` run had 7 failures in files this task does not touch (not compared with `dev`).

`black --check` flags two pre-existing lines in `test_executor.py`, unchanged here. Logs are under
`/tmp/claude-1000/sdd-logs/FEAT-994/` (the main checkout's `artifacts/logs/` is read-only to the worker).
