---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [a2ui, querysource, pagination, parity]
ledger_issue: issue:7054d70e4d2d
ledger_issues: [issue:7054d70e4d2d]
claim_actor: agent:sdd-fix:16e7746d
docs:
  policy: required
  pages: [wiki/outputs/a2ui-linked-surfaces.md]
---

# Feature Specification: Linked-source requested-limit parity

**Feature ID**: FEAT-994
**Date**: 2026-12-08
**Author**: Codex
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

Ledger issue `issue:7054d70e4d2d` identified contradictory FEAT-598 requirements:
`derive_conditions` excludes `querylimit`, yet that is the QuerySource dialect's
representation of `request.limit`. The original spec also prescribes an unconditional
5000-row executor limit. Current Python and browser implementations already reapply
positive requested limits at fetch time, but disagree for zero: Python uses the cap,
whereas the browser's nullish fallback sends zero. The requested edge-case coverage
and specification reconciliation remain incomplete.

### Goals

- G1: Both fetch lanes use the same requested-limit/cap precedence.
- G2: Shared fixtures prove absent, null, smaller, equal, larger and zero limits,
  with omitted, zero and nonzero offsets.
- G3: The original spec and wiki describe the implemented contract accurately.

### Non-Goals

- Change canonical condition derivation, JSON schema, auth, tenant routing or probe execution.
- Change negative-limit handling or add pagination APIs, dependencies or public symbols.
- Resolve any ledger issue other than the claimed issue.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ab31f2d1444d41a79348fb460733565cb967b2d2cb25c5534825a140af39e82b evaluation_digest=sha256:a14f79a9e889736639674ae3e87f8344217a25bcec60fc31cc5084792a0d16fc rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Keep `request.limit` on SourceRequest and keep `querylimit` lane-time. For normal fetches,
use `min(request.limit or cap, cap)` in Python and equivalent truthy fallback in TypeScript.
Missing, null and zero limits select the cap. A positive smaller limit wins; larger values
are capped. `_offset` remains independently derived and is omitted for absent/zero offsets.
Conditions passed to fetchSource cannot override its computed querylimit. Defaults remain
5000; probe execution retains its existing one-row behavior.

The fix is a small edit at the existing browser fetch site plus a shared JSON fixture
used by the existing Python and TypeScript tests. No production Python change is needed.

### Component Diagram

```text
SourceRequest -> derive_conditions / deriveConditions -> canonical conditions
request.limit + fetch cap ---------------------------> lane-time querylimit -> QuerySource
shared fetch_limits.json ---------------------------> Python and browser regression tests
```

### Integration Points

| Component | Integration | Contract |
|---|---|---|
| Python execute_sources | Existing fake QuerySource tests | Assert actual outgoing conditions |
| Browser fetchSource | Mock HTTP transport | Assert actual POST body |
| Existing conditions derivation | Reused unchanged | No emitted request limit; independent offset |

### Data Models and Public Interfaces

No schema or public interface changes. Fixture cases contain `name`, `request`,
`max_fetch_rows`, and `expected` (outgoing querylimit and optional _offset).

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Shared fetch-limit parity | R7 | executor.py:200 and fetch.ts:62; no shared fetch_limits.json exists | G1, G2, AC1–AC4 | fixture and regression tests; one existing browser expression | ~2 production lines |
| M2: Contract documentation | R6 | wiki/outputs/a2ui-linked-surfaces.md:208 and original spec:1060 | G3, AC5 | prose changes at existing sites | 0 production lines |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 0 · est. new production LOC 2.

#### Delegation-eligible modules

Neither module carries a targeted-writer packet; the detached SDD worker implements
the task blueprints and verifies tests. No independent design research: no accepted
exploration document or completed intake exists for this ledger-driven fix.

### Module 1: Shared fetch-limit parity

- **Paths**: browser fetch.ts, existing fetch/executor tests, new contract fixture listed in §6.
- **Responsibility**: align zero fallback and establish cross-language payload coverage.
- **Depends on**: existing functions only.
- **Interface Skeleton** (existing signature, unchanged; verified fetch.ts:62):

```typescript
/** Fetch one source; apply the requested limit with the configured upper bound.
 * Missing, null and zero limits select the cap. Preserve HTTP errors and routing.
 */
export async function fetchSource(
  src: LinkedDataSource,
  conditions: Record<string, unknown>,
  opts: { baseUrl: string; headers: HeadersInit; maxFetchRows?: number },
): Promise<Row[]>;
```

### Module 2: Contract documentation

- **Paths**: existing wiki page and original FEAT-598 spec listed in §6.
- **Responsibility**: reconcile all unconditional-cap and mapped-limit prose with lane-time semantics.
- **Depends on**: M1's `contract/fixtures/fetch_limits.json`, cited as executable evidence.
- **Interface Skeleton**: prose-only; no symbols. Document the formula, zero fallback,
  independent offset, unchanged probe behavior, and fixture path.

## 4. Test Specification

### Unit and Integration Tests

| Test | Behavior |
|---|---|
| Python parameterized executor regression | Each shared fixture produces the expected outgoing QuerySource conditions |
| Browser parameterized fetch regression | deriveConditions then fetchSource produces the identical expected payload |
| Existing derive_conditions tests | Canonical conditions stay unchanged |
| Existing probe tests in test_executor.py | One-row probe and full-fetch fallbacks stay unchanged |

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py
  - packages/ai-parrot/tests/outputs/a2ui/linked/test_derive_conditions.py
  markers: none
- kind: vitest
  cwd: packages/ai-parrot-server/ui
  tests:
  - src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts
  - src/lib/components/agents/canvas/a2ui/linked/conditions.test.ts

### Test Data / Fixtures

New `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json`:
an object with `cases` array. Use cap 100 and cases absent→100, null→100, 10→10,
100→100, 1000→100, 0→100, 10 with offset 20→10/_offset 20, zero offset→no _offset.
Keep existing condition fixtures unchanged. Assert both value and absence of `_offset`.

## 5. Acceptance Criteria

- [ ] AC1: Both lanes consume the same fixture and emit equal querylimit/_offset payloads for all cases.
- [ ] AC2: Browser zero-limit behavior matches Python and the QuerySource toolkit.
- [ ] AC3: Canonical conditions still exclude request.limit; outgoing querylimit cannot exceed the cap.
- [ ] AC4: Existing routing, error propagation, immutability and probe regression tests pass.
- [ ] AC5: Original FEAT-598 spec and wiki agree on requested-limit precedence and zero/offset semantics.
- [ ] AC6: No new public interfaces or dependencies; touched Python tests pass black/ruff.

## 6. Codebase Contract

### Verified Imports and Signatures

- `SourceRequest` — packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py:39 (`limit: int | None = None`).
- `_conditions_for(src: LinkedDataSource, overrides: Mapping[str, Any], *, max_fetch_rows: int)`
  — packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py:200; formula at :222.
- `execute_sources` — same file:333; existing tests import it at test_executor.py:13.
- `derive_conditions` — packages/ai-parrot/src/parrot/outputs/a2ui/linked/conditions.py:17.
- Browser fetchSource — packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts:62;
  existing `LinkedDataSource`, `Row` imports at :4.
- Browser tests already import readFileSync/resolve/vitest at fetch.test.ts:3–5.
- Python fake_qs fixture and _Recorder — test_executor.py:30–78, no real service required.
- `build_conditions` — packages/ai-parrot-tools/src/parrot_tools/querysource/dialect.py:191;
  `min(limit or max_rows, max_rows)`. Reference only, no core-to-tools import.

### Does NOT Exist

- Shared `contract/fixtures/fetch_limits.json`: path inspection found no file.
- A separate canonical `limit` dialect key: build_conditions emits querylimit instead.
- No new public limit helper is necessary; use existing fetch sites.

### Edit Sites

All paths are repository-relative. Verified against `ca52fe5ef95ef6d816eafe63a151686e08c1f0fa`.
Anchors must be reverified before implementation.

| Path | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts | MODIFY | `const body: Record<string, unknown> = { ...conditions, querylimit: Math.min(src.request.limit ?? cap, cap) };` | 1 |
| packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.test.ts | MODIFY | `describe('fetchSource', () => {` | 1 |
| packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py | MODIFY | `async def test_execute_sources_querylimit_bound(fake_qs, linked_source):` | 1 |
| packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/fetch_limits.json | CREATE | New shared fixture | — |
| sdd/specs/a2ui-linked-surfaces.spec.md | MODIFY | `### `derive_conditions` rules (M1; binding for every executor; fixtures are the contract)` | 1 |
| wiki/outputs/a2ui-linked-surfaces.md | MODIFY | `- `querylimit` capped at 5000 rows per fetch (`DEFAULT_MAX_FETCH_ROWS`); `request.limit` may lower it, never raise it` | 1 |

## 7. Implementation Notes & Constraints

- Use existing Pydantic/pytest/vitest/JSON tooling; no dependency additions.
- New tests load one shared fixture, assert real outgoing transport payloads and input immutability.
- Keep unrelated linked-source work out of scope. Preserve negative-limit behavior.
- Correct all stale unconditional-cap statements in the original spec, including M5, M11 and S8;
  preserve the original feature identity/status and unrelated design.
- Ledger metadata has an empty `files` list. Closeout must resolve this evidence limitation
  using supported ledger metadata handling or report it; never fabricate a matching file.

## Consequences

<!-- decision-audit: input_digest=sha256:ab31f2d1444d41a79348fb460733565cb967b2d2cb25c5534825a140af39e82b evaluation_digest=sha256:a14f79a9e889736639674ae3e87f8344217a25bcec60fc31cc5084792a0d16fc rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-df1fd460df18.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: pagination, parity, querysource
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "pagination",
      "parity",
      "querysource"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/fixgroup-df1fd460df18.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a14f79a9e889736639674ae3e87f8344217a25bcec60fc31cc5084792a0d16fc",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:ab31f2d1444d41a79348fb460733565cb967b2d2cb25c5534825a140af39e82b",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Zero semantics: preserve the existing Python/toolkit truthy fallback; browser must match.
- [x] Canonical derivation: limit remains lane-time; do not emit it in canonical conditions.

## Worktree Strategy

One feature worktree: `feat-FEAT-994-fixgroup-df1fd460df18`, provisioned by
`parrot sdd worktree ensure`. M2 consumes M1's fixture as its documentation reference.
No shared-file writers, exclusive resources or cross-feature dependencies.

## 9. Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Codex | Research-grounded ledger fix; optional design research skipped (no exploration input) |

## 10. Documentation

Update `wiki/outputs/a2ui-linked-surfaces.md` using its established format and
`sdd/templates/techwiki-page.md` guidance. Correct the existing FEAT-598 spec in the same
documentation task. Required check: `parrot sdd techwiki check --spec sdd/specs/fixgroup-df1fd460df18.spec.md --root .`.
