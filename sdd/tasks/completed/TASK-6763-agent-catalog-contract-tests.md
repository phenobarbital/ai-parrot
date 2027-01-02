# TASK-6763: Verify HTTP, persistence, confinement and reader revocation

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6759, TASK-6762
**Assigned-to**: unassigned

## Context

Exercise real aiohttp routing, policy evaluation, PostgreSQL transactions and effective session reads.

## Scope

**Ladder**: M1: HTTP and source admission · R7 · `SlugCatalog.get`, verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`. Does NOT Exist: destination-bound attach action (query: `rg -n 'source:catalog:attach' packages policies`). · AC1–4 · Strict request models, view, scoped policy rules and shared authorization check · ~185

**Ladder**: M2: Association persistence · R7 · `PgCatalogStore._connection`, verified: `packages/ai-parrot/src/parrot/datacatalog/pg.py:331`. Does NOT Exist: private relation (query: `rg -n 'agent_catalog_query_slugs' packages`). · AC1, AC4–6 · Migration/check, batch write and scoped read · ~135

**Ladder**: M3: Effective reader view · R7 · `DataCatalog.resolve`, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451`. Does NOT Exist: association-aware materialization (query: `rg -n 'AgentCatalog' packages`). · AC2, AC5–6 · Scoped resolution, protected session replay and use-time checks · ~155

TASK-6759 supplies the routed endpoint; TASK-6762 supplies session reconciliation and all integrated read boundaries.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py` | CREATE | import pytest |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

pytest, aiohttp.test_utils.TestClient/TestServer and navigator_auth.abac.policies.evaluator.PolicyLoader/PolicyEvaluator are used in the existing datacatalog handler suite.

### Existing Signatures to Use

- `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py:23` — `async def test_migration_set_baseline() -> None:`
- `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py:250` — `async def test_datacatalog_handler_crud(caplog: pytest.LogCaptureFixture) -> None:`
- `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py:1010` — `async def test_session_catalog_from_data_catalog(monkeypatch: pytest.MonkeyPatch) -> None:`

### Facts verified during orchestration (merged code)

- Handler `parrot.handlers.agent_catalog.AgentCatalogHandler.patch` wraps `_admit(audit)`; the route is
  registered in `BotManager.setup`. Every outcome logs one `Agent catalog attach outcome=...` line.
- A policy decision grants only when `allowed is True` **and** `matched_policy` is set; an evaluator engine error
  is 503. Tenant-store sources are authorized as `source:query_slug:<tenant>:<slug>`, public ones as `...:public:...`.
  The write permission and storage both use the route `{agent_id}`.
- One eligible shared catalog entry is reused (its `entry_id` is stored); two are 409 `ambiguous_entry`; a
  catalogued but ineligible source is never re-added as private. Private descriptors must satisfy the agent grant
  (names excluded) and caller clearance, else 404 `source_unavailable`.
- Session reader: `UserObjectsHandler._configure_catalog_dataset_manager`; guarded entries return `None` from
  `get_dataset_entry`; only names in `_catalog_applied` are guarded.
- PostgreSQL cases: use only a disposable server given by an explicit test variable (`PARROT_TEST_PG_DSN`) and
  skip with that reason when it is unset or unreachable. Never read DSNs or credentials from navconfig/env files.
- A test that exposes a product defect is reported, not adapted: change no source file.

### Does NOT Exist

the dedicated feature integration suite is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Implement test_request_admission with strict input bounds, mixed selectors, opaque errors, chat/configure-only denial, missing catalog/category, evaluator errors and reauthorized retries. Use two visibly distinct origins and record which repositories were called.
2. Implement test_atomic_associations with real isolated PostgreSQL, stamped 001 upgrade, repeated verification, competing reverse-order batches on separate connections, interrupted transaction, conflicts, deletion and restart. Assert physical rows and response partitions, including zero writes on failure.
3. Implement test_reader_revocation with a new session and a warm session containing materialized data. Change grant/clearance, filters, source permissions and program ownership. Check direct, cached, bulk and snapshot paths, template confinement, another tenant/agent, independent base access, allow_uncataloged and worker TTL.
4. Submit the verbatim Verizon SDK-shaped array to the real route. Exercise policy YAML with the real loader, seeded server-side fixture identities and separate editor/reader subjects. No production services or credentials.

### `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py` (CREATE)

Create the file at the declared path.

```text
import pytest

@pytest.mark.asyncio
async def test_request_admission() -> None:
    """Exercise schema, ordered outcomes and real authenticated policy decisions."""

@pytest.mark.asyncio
async def test_atomic_associations() -> None:
    """Prove migration, atomicity, collision and restart semantics on PostgreSQL."""

@pytest.mark.asyncio
async def test_reader_revocation() -> None:
    """Exercise fresh and warm session access before and after a permission change."""
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] The HTTP, migration, race, restart and warm-session revocation cases run deterministically with isolated fixtures.
- [ ] Assertions verify actual row contents, origin, counts, filters, status and response body.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py`

## Test Specification

Exercise real aiohttp routing, policy evaluation, PostgreSQL transactions and effective session reads. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6763
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: ba4aa2258e87970f38ff13d5e41eaa9969df0ad6
- Closed at (UTC): 2026-12-23T01:52:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | PostgreSQL migration, atomicity and concurrency case :: command=pytest packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py :: prerequisite=disposable PostgreSQL via PARROT_TEST_PG_DSN |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (two gpt-5.6-luna attempts failed validation) · Duration: 1120s · Tokens: n/a |

Host verification (/sdd-done, 2026-12-23): the deferred PostgreSQL check ran on the host at dd1e6b6c92 against the local dev database (PARROT_TEST_PG_DSN = querysource default_dsn), after applying data_catalog/002_agent_query_slugs.sql. test_agent_catalog_query_slugs.py: 3 passed, 0 skipped.
