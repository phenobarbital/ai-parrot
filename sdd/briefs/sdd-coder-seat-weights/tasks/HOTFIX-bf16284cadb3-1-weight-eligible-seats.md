# HOTFIX-bf16284cadb3-1 — Weight eligible seats across scheduling and resume

**Brief**: `sdd/briefs/sdd-coder-seat-weights.brief.md`
**Status**: pending
**Depends-on**: none
**Estimated effort**: L

## Scope and implementation steps

1. Give RosterSeat an optional nonnegative integer weight defaulting to 1. Include the effective weight in existing coder_plan roster rows and begin_execution seat views. Document relative shares, zero, busy behavior, and an example for kimi-k3.
2. Share a deterministic per-ring weighted selection rule across initial assignment, MCP and native retries, including the pool-less assigner. Apply kind, cheap ceilings, strong/plain routing, health, suspension and tried labels first. Follow the brief’s busy-seat decision. Preserve distinct seats within a parallel chunk and ModelKey reservation exclusivity. Avoid storage proportional to arbitrary configured weight.
3. Seed the strong weighted start from the execution UUID. Keep existing all-one ordering and independent ring progression. Project planned assignments on a private copy. Update shared rotation state exactly once per successful admission under the existing reservation lock.
4. Save the weighted phase for each ring. On reopen prioritize saved state, support label-only snapshots and handle changed or missing roster labels safely.
5. Exercise the public plan, begin, retry and resume paths using local deterministic fixtures.

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY |
| `examples/sdd-coder-mcp.yaml` | MODIFY |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` | MODIFY |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py` | MODIFY |

## Codebase Contract

- `models.py` owns `RosterSeat`, `ExecutionSnapshot`, `PoolSeatView`, `SeatProbeResult`.
- `roster.py` owns `advance_reservation_ring`, `ChunkAssigner.assign`, `ChunkAssigner._preferred_seat`, `ChunkAssigner.retry_seat`.
- `pool.py` owns `ExecutionPool.__init__`, `ExecutionPool.snapshot`, `ExecutionPool.admit`, `ExecutionPool.assigner`, `ExecutionPool.select_free_seat`.
- `engine.py` owns `SddCoderEngine.begin_execution`, `SddCoderEngine.plan`, `SddCoderEngine._select_native_retry_seat`, `SddCoderEngine._select_retry_seat`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/sdd-coder-mcp.yaml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterSeat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#ExecutionSnapshot",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#PoolSeatView",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#SeatProbeResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#advance_reservation_ring",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner.assign",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner._preferred_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py#ChunkAssigner.retry_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.__init__",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.snapshot",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.admit",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.assigner",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py#ExecutionPool.select_free_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.begin_execution",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine.plan",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_native_retry_seat",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._select_retry_seat"
  ]
}
```

## Acceptance criteria and test specification

- Omitted weights yield the same sequence as explicit ones on existing all-one rosters. Reject negative and fractional values.
- Over complete weighted cycles verify a 3:1 admission share with both candidates healthy and free. Across many reproducible pseudo-random execution UUIDs verify weighted first strong assignments. Confirm standard reservations preserve strong rotation.
- Exercise all-zero rosters, suspended or already-tried positives, a positive outside the eligible set, partially busy capacity and busy-only positives. Verify fallback and deferral for initial plans and both retry kinds without introducing native waits.
- Verify repeated planning and failed admissions preserve cursor state. Compare uninterrupted and reopened sequences mid-share and restore a historical label-only snapshot. Verify both visible seat outputs for default and explicit weights.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py -q`
