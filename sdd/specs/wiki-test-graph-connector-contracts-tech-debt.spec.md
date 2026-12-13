---
type: feature
base_branch: dev
projects: [knowledge]
tags: [postgresql, schema-graph, integration-tests]
docs:
  policy: none
  pages: []
ledger_issues: ["issue:5812495fa7da"]
claim_actor: agent:sdd-fix:ece7a554
---

# Feature Specification: PostgreSQL search_path contract live evidence

**Feature ID**: FEAT-1000
**Date**: 2026-12-09
**Author**: Codex
**Status**: approved
**Target version**: current development branch

## 1. Motivation & Business Requirements

### Problem Statement

Issue `issue:5812495fa7da` records that FEAT-978 AC9 was never demonstrated against a real PostgreSQL server.
The existing contract test skips without a DSN. A successful pytest exit containing a skip does not prove
the unqualified control, qualified catalog rendering, or execution without `schema_changed`.

### Goals

- Execute the existing contract against a real, disposable PostgreSQL database with required mode enabled.
- Retain sanitized, attributable evidence and make the live invocation discoverable beside the test.

### Non-Goals

- No production adapter changes, new dependencies, new CI jobs, or additional ledger issues.
- Deferred: broader PostgreSQL/version matrices — justified only by a separate compatibility requirement.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:5a52322bd28969cb194f750d134620798d676feca8317a573356e96f56f95058 evaluation_digest=sha256:6a61b5569ab07aeda5321a39ccff9df233a825c32720f7e3804ded696b45df46 rules_version=1 status=pass -->

## 2. Architectural Design

Reuse `public_scratch`, which creates a unique database with `public.mood` and `public.items`, then drops it.
The existing test compares default-search_path catalog rendering with `PgGraphAdapter.scan()` output and
executes a query against the scanned snapshot. Preserve all those assertions.
The existing `test-ontology-pg` CI job already provisions PostgreSQL 17 and sets both graph test variables
at `.github/workflows/ci.yml:381-439`; it is a setup reference, not proof of a successful run.
There are no new data models or public interfaces.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Live contract verification | R2 | `public_scratch` at test module:325 and existing test at :375 | AC1–AC4 | module documentation only | 0 non-test LOC |

Totals: 1 module — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 0 · deferred 1.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | Existing live test and required mode | Environment provisioning and evidence assessment require judgment |

### Module 1: Live contract verification

- **Path**: `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py`
- Expand the module docstring with the exact node command, required environment names, CREATEDB requirement,
  scratch database lifecycle, and log location. Never put credentials in the docstring or logs.
- Run the existing node, preserving its fixture and assertions. If a failure needs production changes,
  report it as a blocker; do not broaden the claimed scope.
- **Interface Skeleton** (existing, unchanged; verified at test module:325,375):

```python
async def public_scratch(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Any, ConnectionSpec]]:
    """Create a scratch database whose user type and serial live in public, on the default search_path."""

async def test_postgres_search_path_pin_qualifies_public_types_and_defaults(
    public_scratch: tuple[Any, ConnectionSpec],
) -> None:
    """Scans render public types and sequences schema-qualified, and execution after the scan sees no drift."""
```

## 4. Test Specification

Run the existing node with `GRAPH_DATABASE_REQUIRE_PG=1` and an environment-supplied
`GRAPH_DATABASE_TEST_PG_DSN` whose role can create databases. Reuse an explicitly designated test service
or start a disposable local service from an available PostgreSQL image. Do not use production credentials.
Use the shared virtualenv with the worktree core source on PYTHONPATH; never synchronize dependencies.
Store the pytest transcript and JUnit XML under `artifacts/logs/FEAT-1000/` and a sanitized evidence summary
in the task completion evidence. Record tested commit, PostgreSQL version, command, exit code, pass/skip
counts, log paths and hashes. Verify the fixture's test-owned scratch database was removed.

### Validation Contract

tests:
- packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py::test_postgres_search_path_pin_qualifies_public_types_and_defaults
markers: none

## 5. Acceptance Criteria

- [ ] AC1: The exact node passes against real PostgreSQL with required mode enabled: one passed, zero skipped.
- [ ] AC2: Existing control, `public.mood`, `public.items_id_seq`, and no-drift execution assertions remain intact.
- [ ] AC3: Sanitized logs/JUnit and completion evidence identify the implementation commit and PostgreSQL
      version; evidence confirms scratch cleanup. Missing DSN or privileges is a blocker, never success.
- [ ] AC4: The test module documents reproducible live validation without embedding secrets; black/ruff pass.

## 6. Codebase Contract

Verified against `c13acb31a8000c48438f612ef442b346380975f5`.
All locations below refer to `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py`.

### Verified Imports

Existing imports at lines 5–22: `os`, `uuid`, `Any`, `AsyncIterator`, `urlsplit`, `urlunsplit`, `asyncpg`,
`pytest`, `pytest_asyncio`, `PgGraphAdapter`, `ConnectionSpec`, `GraphLimits`, `GraphSnapshot`, `QueryRequest`.
No additional imports are needed for the planned documentation change.

### Existing Signatures and Integration Points

- `_limits() -> GraphLimits` (:25), `_snapshot(connection: ConnectionSpec, tables: tuple = (), relations: tuple = ()) -> GraphSnapshot` (:44).
- `public_scratch` (:325–367) reads DSN/required flags, creates a unique database, and drops it in `finally`.
- `_CATALOG_TEXT` (:370) queries `format_type` and `pg_get_expr` against `public.items`.
- Test (:375–404) retains control (:382–384), scan checks (:388–392), and execution (:394–402).

### Does NOT Exist

- No exported `GRAPH_DATABASE_TEST_PG_DSN` or `POSTGRES_TEST_DSN` in the planner session.
- No evidence of a real pass in the ledger issue; CI configuration alone cannot supply that evidence.

### Edit Sites

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` | MODIFY | `"""Opt-in connector contracts for the graph database adapters."""` | same file:1 | 1 |

## 7. Implementation Notes & Constraints

- Existing dependencies: asyncpg (core pyproject:305), pytest-asyncio (root pyproject:65), pytest.
- No dependency installation. Docker and tmux are present; Docker access/image availability is unverified.
- Never log DSNs, passwords, environment dumps, or shell traces containing credentials.
- Retain required mode during the live run. A skipped run does not satisfy this feature.
- Only remove services/databases created by this task; do not stop shared PostgreSQL instances.
- Worktree strategy: one isolated `feat-FEAT-1000-wiki-test-graph-connector-contracts-tech-debt` worktree,
  created by `parrot sdd worktree ensure`; keep the main checkout's branch unchanged.
- Claim remains `agent:sdd-fix:ece7a554`; only verified `$sdd-done FEAT-1000` may close the linked issue.

## Consequences

<!-- decision-audit: input_digest=sha256:5a52322bd28969cb194f750d134620798d676feca8317a573356e96f56f95058 evaluation_digest=sha256:6a61b5569ab07aeda5321a39ccff9df233a825c32720f7e3804ded696b45df46 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/.parrot/worktrees/feat-FEAT-1000-wiki-test-graph-connector-contracts-tech-debt/sdd/specs/wiki-test-graph-connector-contracts-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: integration-tests, postgresql, schema-graph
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
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "integration-tests",
      "postgresql",
      "schema-graph"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/.parrot/worktrees/feat-FEAT-1000-wiki-test-graph-connector-contracts-tech-debt/sdd/specs/wiki-test-graph-connector-contracts-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:6a61b5569ab07aeda5321a39ccff9df233a825c32720f7e3804ded696b45df46",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:5a52322bd28969cb194f750d134620798d676feca8317a573356e96f56f95058",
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

- [x] Server source: worker selects an explicitly configured test DSN or an owned disposable Docker service.
  If neither is accessible, report the environment blocker without claiming completion.
- [x] No interview needed: the ledger explicitly requests one real required-mode run and its retained log.

## 9. Design Research Cross-Check

Skipped: this task reuses an existing fixture, test, and CI setup; there is no new runtime design.

## 10. Documentation

Policy: none for standalone wiki pages. Reproduction instructions belong in the existing test module;
this evidence-only task introduces no product or API behavior.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-09 | Codex | Scope issue:5812495fa7da for delegated live verification |
