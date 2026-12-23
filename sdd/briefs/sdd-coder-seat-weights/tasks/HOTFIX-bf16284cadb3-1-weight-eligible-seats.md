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

## Completion Note

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a
Verification: verified. Implementation merged in b17f7a7279; review fix 68b7638ade. Merge-tier validation exit 0 on 68b7638ade
(on the pre-fix merge, the only failures were baseline reds).

**Delivered.** `RosterSeat.weight` (default 1), per-ring weighted selection for planning, admission and both retry kinds,
UUID-seeded strong start, saved rotation phase, weight in roster rows and seat views, commented kimi-k3 example.

**Review fix.** A weighted cycle closed only when every healthy seat had spent its quota, so an ineligible or busy seat
froze it and the others alternated 1:1. A cycle now closes once the ring took as many turns as its weights add up to.
Feedback: coder-feedback:bb820637e93732b4ab308dc1.

**Behaviour to know.** Retries apply the zero-weight rule per seat kind. Changing a weight changes the roster
fingerprint, so open executions cannot reopen. Older code cannot read new snapshots.

**Deferred.** issue:b43c4f59d5f0 (zero-weight wording), issue:19500be644f6 (filter written three times).

Reuse Assessment | weighted rotation | fb885ab44f | roster.advance_reservation_ring, ChunkAssigner, ExecutionPool admit/select/snapshot, engine plan and busy-seat replacement; risks: all-one ordering, resume fingerprint.
Decision | R6 | sdd_coder ring, retry and snapshot symbols | extended advance_reservation_ring and select_free_seat | R7 only for the small quota helper (reservation_order) and UUID seeding.
Close | omitted: live pricing and spend caps (out of scope) | unverified: native retry through the public engine.retry path (tested at the pool selector) | residual risk: shares skew when eligibility filtering or distinct-seat chunks force off-turn picks.
