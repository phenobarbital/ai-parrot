# TASK-6027: Graph builds never sample rows

**Feature**: FEAT-961 — Graph database follow-ups — targeted refresh keys, no sampling, comment-aware hash, PostgreSQL limits
**Spec**: `sdd/specs/schema-graph-service-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6026
**Assigned-to**: unassigned
**Discovered-from**: `issue:8e6ee38b25c2`

---

## Context

Spec §2 M2 / §3 Module 2. With `SamplePolicy(enabled=True)`, `DatabaseGraphService._refresh` reads permitted row
values, but the enrichment prompt only carries the words `sample support authorized`, so sensitive rows are read for
nothing (ledger `issue:8e6ee38b25c2`, tech_debt, major). The user decided on 2026-12-04 to stop sampling in v1.
This also removes points (a) and (c) of `issue:3b0d93cd73bc` (no sampling jobs, no sample request to ignore).

---

## Scope

- In `DatabaseGraphService._authorize`, after the subject check, raise
  `GraphError("sampling_denied", "Sampling is not available in this version.")` when `sample_policy.enabled`.
  Delete the per-column grant loop.
- In `_refresh`, delete the `adapter.sample(...)` line and call `self.enricher.enrich(candidate, previous)`.
- Remove the parameters that become unused in `_refresh` (`sample_policy`, `access`) and update its two callers
  (`build`, `refresh`); remove the `encode_column_id` and `encode_table_id` imports, whose only use was the loop.
- Replace `test_no_sampling_without_explicit_grants` with a refusal test.

**NOT in scope**: `PgGraphAdapter.sample` / `BigQueryGraphAdapter.sample` and `GraphEnricher` stay unchanged; docs are
TASK-6030.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | Refuse sampling; stop calling `sample` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | Refusal test replaces the sampling test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified at `09b26ad738` (origin/dev). TASK-6026 edits other lines of both files first.

### Verified Imports
```python
# graph_service.py lines 9-23 import from parrot.knowledge.wiki.schema.graph_models, among others:
#     encode_column_id,   # line 21 — only use: line 325 (the loop this task deletes)
#     encode_table_id,    # line 22 — only use: line 325
#     decode_table_id,    # line 20 — still used elsewhere; keep it
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
class DatabaseGraphService:
    async def build(self, connection_id, *, sample_policy: SamplePolicy, access: GraphAccess) -> RefreshReport:  # line 62
        # line 75: return await self._refresh(connection, previous, (), sample_policy, access, full=True)
    async def refresh(self, connection_id, *, table_ids=(), sample_policy, access) -> RefreshReport:  # line 77
        # line 93: return await self._refresh(connection, previous, targets, sample_policy, access, full=not table_ids)
    async def _refresh(self, connection, previous, targets, sample_policy, access, *, full: bool) -> RefreshReport:  # line 110
        # line 134: samples = await adapter.sample(candidate, sample_policy, access) if sample_policy.enabled else None
        # line 135: enriched = await self.enricher.enrich(candidate, previous, samples=samples)
    @staticmethod
    def _authorize(connection: ConnectionSpec, sample_policy: SamplePolicy, access: GraphAccess) -> None:  # line 313
        # line 322: if not sample_policy.enabled:   (then return, then the per-column loop to line 329)

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
class GraphEnricher:
    async def enrich(self, candidate, previous, *, samples=None) -> GraphSnapshot:  # line 103 — samples is optional

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
async def test_no_sampling_without_explicit_grants(store: SchemaStore) -> None:  # line 348 (to line 374)
class _BuildAdapter  # line 242: counts scan_calls and sample_calls
def _access(tables, *, sample: set[tuple[str, str]] | None = None, ...) -> GraphAccess  # line 180
def _sample_policy(*columns, enabled=False) -> SamplePolicy  # line 216
# SchemaStore.read_graph(connection_id) returns the published GraphSnapshot (used at line 342)
```

### Does NOT Exist
- ~~a `sampling_unavailable` error code~~ — use the existing stable code `sampling_denied`.
- ~~`SamplePolicy.disabled()`~~ — build a policy with `SamplePolicy(enabled=False, ...)` / `_sample_policy()`.
- ~~any other caller of `DatabaseGraphService._refresh`~~ — only `build` and `refresh` call it (no test does).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._authorize",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._refresh",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService.build",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService.refresh",
    "sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_no_sampling_without_explicit_grants"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The refusal happens in `_authorize`, which both `build` and `refresh` call before any store or adapter I/O.
- `build` and `refresh` keep their public `sample_policy` / `access` keyword parameters: `access` still authorizes
  the caller and `sample_policy` is what gets refused.

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite `_authorize`'s tail — *why*: refuse before any I/O, with a stable code.
2. Drop the sampling line, the two now-unused `_refresh` parameters and the two imports — *why*: no dead
   parameters or imports for ruff to flag.
3. Replace the test; run the validation command.

### `graph_service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if not sample_policy.enabled:' graph_service.py)
# REPLACE lines 322-329 (verified: graph_service.py:322-329) with:
        if sample_policy.enabled:
            # Enrichment is metadata-only in v1: reading rows would expose data for no benefit.
            raise GraphError("sampling_denied", "Sampling is not available in this version.")
# Docstring of _authorize: "Require an identified, connection-authorized caller and refuse sampling before any I/O."

# occurrences: 1 (verified: grep -c 'samples = await adapter.sample(candidate, sample_policy, access) if sample_policy.enabled else None' graph_service.py)
# DELETE line 134; REPLACE line 135 with:
        enriched = await self.enricher.enrich(candidate, previous)
# FILL IN: drop `sample_policy` and `access` from `_refresh`'s signature and from the calls at lines 75 and 93
# FILL IN: delete the `encode_column_id,` and `encode_table_id,` import lines (21-22)
```

### `test_graph_runtime.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_no_sampling_without_explicit_grants(' test_graph_runtime.py)
# REPLACE the whole test (lines 348-374) with:
async def test_sampling_is_refused_before_any_io(store: SchemaStore) -> None:
    """A disabled policy builds; an enabled one is refused, even with full grants, before any scan or sample."""
    table = _table("orders", ("id", "customer_id"))
    adapter = _BuildAdapter([_scan((table,))])
    service = DatabaseGraphService(store, (_connection(),), _limits(), _Enricher())  # type: ignore[arg-type]
    service._adapters["warehouse"] = adapter  # type: ignore[assignment]
    await service.build("warehouse", sample_policy=_sample_policy(), access=_access((table,)))
    scans = adapter.scan_calls
    policy = _sample_policy(table.columns[1].ref, enabled=True)
    granted = _access((table,), sample={("orders", "customer_id")})
    # FILL IN: both service.build and service.refresh with (policy, granted) raise GraphError code "sampling_denied"
    # FILL IN: adapter.scan_calls == scans, adapter.sample_calls == 0, stored revision still 1
    # FILL IN: keep the anonymous-subject case (connection_ids=frozenset()) -> "access_denied"
```

### FILL IN checklist
- [ ] `_refresh` signature and both callers updated
- [ ] imports removed
- [ ] refusal test bodies

---

## Acceptance Criteria

- [ ] AC2 of the spec: no build or refresh reads a row; an enabled policy fails with `sampling_denied` before any I/O.
- [ ] The validation command passes with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `ruff check` reports nothing on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

---

## Test Specification

`test_sampling_is_refused_before_any_io` as in the blueprint. Every other test in the file keeps passing (they all
use the disabled `_sample_policy()`).

---

## Agent Instructions

1. Work in the feature worktree; TASK-6026 must be `done` in `sdd/tasks/index/schema-graph-service-tech-debt.json`.
2. Verify the Codebase Contract (line numbers may have shifted after TASK-6026); mark the task `in-progress`.
3. Implement from the blueprint; run the validation command; commit only the two files.
4. Close with `scripts/sdd/close_task.sh TASK-6027 schema-graph-service-tech-debt verified`, fill in the Completion
   Note, commit the SDD state.

---

## Completion Note

**Completed by**: Claude Opus 5.5 (/sdd-fix, agent:sdd-fix:8e62c18e)
**Date**: 2026-12-04
**Notes**: Implemented as blueprinted in the preceding feat commit. _authorize raises sampling_denied ('Sampling is not available in this version.') for an enabled policy after the subject check; the per-column loop and the encode_column_id/encode_table_id imports are gone. _refresh lost its sample_policy/access parameters (only build/refresh called it) and calls enricher.enrich(candidate, previous). test_no_sampling_without_explicit_grants became test_sampling_is_refused_before_any_io: build and refresh with full project+sample grants both fail with sampling_denied, scan_calls/sample_calls and the stored revision are unchanged, the anonymous-subject case still gives access_denied. Validation: test_graph_runtime.py 56 passed; ruff and black clean. Adapter sample() methods untouched (spec non-goal).
