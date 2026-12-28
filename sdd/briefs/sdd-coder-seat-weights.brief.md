---
kind: brief
slug: sdd-coder-seat-weights
key: bf16284cadb3
base_branch: dev
source:
  type: ledger
  ref: issue:bf16284cadb3
  url: null
jira_issue_key: null
ledger_issue: issue:bf16284cadb3
ledger_issues: [issue:bf16284cadb3]
claim_actor: agent:sdd-brief
created: "2026-12-23"
---

# Weighted seat rotation in the SDD coder

## Problem

The operator needs to keep expensive seats available while limiting their share of attempts. In the ledger’s FieldSync report for December 18–22, kimi-k3 handled 65 of 164 attempts and consumed 328M of 426M Bedrock input tokens under an older scheduler. With equal rotation it is one of four strong seats.

## Root cause

`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:176` defines RosterSeat without a scheduling weight. At `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:528` the ring advances to the selected label’s successor. Each seat therefore occupies one position. Retries scan this same equal-share order at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:610`. Neither mechanism can reserve a seat for last resort.

## Research findings

- The UUID seed mentioned as uncommitted in the issue has landed on dev. At `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:164` the strong ring starts at an offset computed from the execution UUID and the ring length. The standard ring starts in roster order.
- The planner projects free seats at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:516`. ChunkAssigner simulates reservations on a copy. Successful admission advances the live cursor at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:437`.
- At `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:386` the snapshot saves one label per ring. Reopen passes those anchors back at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1039`. A label cannot distinguish consecutive weighted turns on the same seat.
- MCP and native retries use the pool selector. Native selection at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:6629` is nonblocking because merge may release the reservation only after the current job returns. Pool-less MCP retries use ChunkAssigner.retry_seat.

## Decisions

Use wait-or-defer for busy seats. Determine whether any healthy eligible positive-weight seat remains after kind, routing and tried-seat filtering, before excluding busy seats. If all such seats are busy, a waiting retry rechecks on wakeup, planning defers the affected work, and nonblocking callers return immediately through their existing unavailable path. A zero-weight seat can serve when no healthy eligible positive remains. Apply this across a task’s eligible set before softer preferences. This is the recommended busy-seat policy assumed on the operator’s instruction to continue.

## Fix plan

- HOTFIX-bf16284cadb3-1 adds configuration and weighted scheduling across plan, admission and retry, persists rotation state, documents the kimi-k3 example and verifies compatibility. Live pricing and spend caps are outside scope.

## Validation commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py -q`
