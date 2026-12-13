# TASK-5816: Documentation — wiki/memory/agent-brain.md and the dream-cycle page update

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5808, TASK-5809, TASK-5810, TASK-5811, TASK-5812, TASK-5813, TASK-5814, TASK-5815
**Assigned-to**: unassigned

---

## Context

The spec's documentation policy is `required` (frontmatter `docs.policy`, §10): operators and
agent authors need one page describing the scoped brain, and the existing dream-cycle page still
describes the FEAT-390 single-process, agent-keyed design and the removed `LongTermMemoryMixin`.
This task implements spec **Module 7**. It runs last because the pages document every symbol the
other tasks create (scope, eligibility, lease, scheduler, runner rules, `BrainService`,
`BrainAdminToolkit`, the handler mount and the policy rule).

`parrot sdd techwiki check --spec sdd/specs/agent-brain.spec.md --root .` currently reports
`missing: wiki/memory/agent-brain.md` (verified 2026-12-01).

---

## Scope

- Create `wiki/memory/agent-brain.md` from `sdd/templates/techwiki-page.md`: what the brain is; its
  `(tenant, agent)` scope and storage layout; what is and is not consolidated (four eligibility
  rules, personal-data rules, redaction); the scheduler lease and standby; `BrainService` and how
  FEAT-892's `enable_brain` reaches it; the administrator toolkit, its per-request mount and the
  superuser-only policy (`enforcing: true` and why); `forget_derived`; legacy FEAT-390 brains.
- Update `wiki/memory/dream-cycle.md`: point to the scoped model; replace the
  "Scheduling — in-process, with catch-up" and "Turning it on" sections.
- Append a small docs content test to `packages/ai-parrot/tests/memory/dream/test_service.py`.

**NOT in scope**:
- Phase 2 (page versions, dynamics, promotion) — mention only that it is gated (spec §3).
- FEAT-892's `agent-memory.md` page — owned by that feature; link to it, do not edit it.
- Generated API reference pages (`ref:` links resolve from `docs.api_modules`; do not hand-write them).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/memory/agent-brain.md` | CREATE | Operator/author page for the scoped brain |
| `wiki/memory/dream-cycle.md` | MODIFY | Point to the scoped model; replace two sections |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Append `TestBrainDocs` content test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01). Re-read the merged code of TASK-5808..5815
> in your worktree before writing — document what the code does, not what this task file guesses.

### Verified Imports
```python
from pathlib import Path   # the docs test reads files; it imports nothing from parrot
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md              — frontmatter (title, summary) + sections: Purpose, Public API,
                                              Configuration & Parameters, Usage Examples, Gotchas, Related
wiki/memory/dream-cycle.md:1                — "# Dream Cycle — episodic → wiki brain consolidation"
wiki/memory/dream-cycle.md:66               — "## Scheduling — in-process, with catch-up"   (replace through :85)
wiki/memory/dream-cycle.md:98               — "## Turning it on"                            (replace through :120; it shows the removed LongTermMemoryMixin)
wiki/memory/dream-cycle.md:121              — "## Notes"                                    (keep)
wiki/memory/agent-memory.md                 — FEAT-892 page; frontmatter `title: Agent Memory`; documents `enable_brain`
                                              (link to it as ./agent-memory.md)
Public API of the scoped brain (exported lazily from parrot.memory.dream after TASK-5813/5814):
  BrainService, BrainRegistry, BrainScope, SchedulerLease, is_eligible, BrainAdminToolkit,
  DreamScheduler, DreamCycleRunner, BrainStore, DreamConfig (excluded_categories,
  include_unverified_turns, lease_retry_seconds), DreamCycleReport (tenant_id, groups_rejected_privacy)
Policy: policies/tools.yaml `deny_brain_admin_non_superuser` (priority 90, enforcing: true) — TASK-5815
Handler: AgentTalk._sync_brain_admin_tools — TASK-5815
```

### Does NOT Exist
- ~~`LongTermMemoryMixin`~~ — removed by FEAT-892; the dream-cycle page must stop telling readers to use it.
- ~~an organisation brain / promotion in Phase 1~~ — do not document it as available.
- ~~a migration tool for legacy brains~~ — legacy brains are orphaned; document the manual move.
- ~~`wiki/memory/brain.md`~~ — the page is `wiki/memory/agent-brain.md` (spec §10).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/memory/agent-brain.md", "action": "CREATE"},
    {"path": "wiki/memory/dream-cycle.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_service.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Document the **merged** behaviour. If the code and the spec disagree, document the code and note
  the difference in the Completion Note.
- Usage examples must use FEAT-892 wiring (`enable_brain = True` with episodic memory on an agent
  that uses the memory mixin; the service is constructed lazily and reachable as
  `agent.brain_service`) — copy the shape from `wiki/memory/agent-memory.md` §"Brain Service Integration".
- Gotchas to include (spec §7): nothing is eligible without tool/outcome episodes (R8);
  `personal_data` is self-reported; `forget_derived` deletes whole pages; collection limit 5000
  per scope; `flock` is single-host/Linux; admin tools exist only on the HTTP AgentTalk path;
  `redact_text` covers secrets, not personal data.
- `parrot sdd techwiki check` is NOT a registered test runner, so it goes in Acceptance Criteria,
  not Validation Commands. The runnable check is the appended pytest content test.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged `scope.py`, `eligibility.py`, `lease.py`, `scheduler.py`, `service.py`,
   `toolkit.py`, the handler method and the policy rule — *why*: the page must match the code.
2. Write `wiki/memory/agent-brain.md` from the skeleton below.
3. Edit `wiki/memory/dream-cycle.md` (two section replacements + a pointer under the title).
4. Append `TestBrainDocs` to `test_service.py`; run the Validation Commands and the techwiki check.

### `wiki/memory/agent-brain.md` (CREATE)
```markdown
---
title: Agent Brain
summary: Tenant-scoped operational brain for any agent — scope, eligibility, privacy, scheduler lease, admin tools
---

# Agent Brain

## Purpose
<!-- FILL IN: what the brain is (distilled operational knowledge per (tenant, agent), fed back into ask()),
     the six FEAT-390 defects it fixes (one line each), and that Phase 2 (page versions, dynamics,
     promotion) is gated on FEAT-571. -->

## Public API
- [`BrainService`](ref:parrot.memory.dream.BrainService) — the single facade the memory mixin builds
- [`BrainRegistry`](ref:parrot.memory.dream.BrainRegistry) — one store per tenant scope
- [`SchedulerLease`](ref:parrot.memory.dream.SchedulerLease) — one scheduler per agent across processes
- [`is_eligible`](ref:parrot.memory.dream.is_eligible) — which episodes may be consolidated
- [`BrainAdminToolkit`](ref:parrot.memory.dream.BrainAdminToolkit) — superuser-only inspection tools

## Configuration & Parameters
<!-- FILL IN: storage layout tree (tenants/<t>/wiki.db, dream_state.json, dream.lock, legacy root files);
     DreamConfig fields (excluded_categories, include_unverified_turns, lease_retry_seconds + existing
     interval/threshold); BrainService constructor (agent_id, episodic_store, brain_root default
     ~/.parrot/brains/<agent dir> with display-name slugging, llm_client, interval_hours, config). -->

## Usage Examples
<!-- FILL IN: enabling the brain through the FEAT-892 mixin; an operator calling the admin tools
     (brain_admin_cycle_status / brain_admin_run_cycle) as a superuser; forget_derived. -->

## Gotchas
<!-- FILL IN: the spec §7 list from Implementation Notes, plus: the admin toolkit is mounted per request
     only when PBAC allows; the policy rule is enforcing because allow_superuser_all also covers admin;
     legacy brains log one WARNING and must be moved under tenants/<tenant>/ by hand. -->

## Related
- [Dream Cycle](./dream-cycle.md) — the consolidation pipeline the brain runs
- [Agent Memory](./agent-memory.md) — `enable_brain` and the memory mixin (FEAT-892)
```

### `wiki/memory/dream-cycle.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cxF '# Dream Cycle — episodic → wiki brain consolidation' wiki/memory/dream-cycle.md) -->
<!-- AFTER — insert below the title line (verified: dream-cycle.md:1): -->

> **Scoped model (FEAT-889).** Brains are now scoped by `(tenant, agent)` under
> `<brain_root>/tenants/<tenant_id>/`, only verified episodes are consolidated, and exactly one
> process per agent runs cycles. See [Agent Brain](./agent-brain.md) for the operational model.
```
```markdown
<!-- REPLACE the section from `## Scheduling — in-process, with catch-up` (dream-cycle.md:66) up to,
     not including, `## Retrieval — retro-feeding \`ask()\`` (dream-cycle.md:86) with: -->
## Scheduling — one lease-guarded loop per agent
<!-- FILL IN: lease on dream.lock, standby retry every lease_retry_seconds, per-scope dream_state.json,
     first-run scheduling, catch-up with jitter on the loop's first iteration (start() no longer runs a
     cycle inline), backoff, running flags as crash evidence only. -->
```
```markdown
<!-- REPLACE the section from `## Turning it on` (dream-cycle.md:98) up to, not including, `## Notes`
     (dream-cycle.md:121) with: -->
## Turning it on
<!-- FILL IN: FEAT-892 wiring (enable_brain on an agent using the memory mixin, episodic memory required,
     BrainService constructed lazily, agent.brain_service); link to agent-memory.md and agent-brain.md.
     No LongTermMemoryMixin. -->
```
Also update the "Retrieval" section's last sentences if they still say "the agent's brain and, when
configured, the org brain" — Phase 1 searches only the request tenant's scope.

### `packages/ai-parrot/tests/memory/dream/test_service.py` (MODIFY)
```python
# AFTER — append at the end of the file TASK-5813 created (verify its last line before editing)


class TestBrainDocs:
    """FEAT-889 M7 — documentation pages exist and cover the operational model."""

    _ROOT = Path(__file__).resolve().parents[4]

    def test_agent_brain_page(self) -> None:
        """wiki/memory/agent-brain.md has frontmatter and names the key concepts."""
        # FILL IN: text starts with "---" and has "title:"; contains "tenants/", "dream.lock",
        #   "brain_admin_", "superuser", "forget_derived", "excluded_categories".

    def test_dream_cycle_page_points_to_scoped_model(self) -> None:
        """dream-cycle.md links agent-brain.md and no longer recommends LongTermMemoryMixin."""
        # FILL IN
```
**Why**: `test_service.py` is already in the spec's Validation Contract, so this check runs at the
merge tier without amending the spec (`parents[4]` of `packages/ai-parrot/tests/memory/dream/` is
the repo/worktree root). `Path` is already imported by TASK-5813's file — verify.

### FILL IN checklist
- [ ] `agent-brain.md` — five section bodies
- [ ] `dream-cycle.md` — pointer, two replaced sections, retrieval wording
- [ ] `test_service.py` — `TestBrainDocs` two test bodies

---

## Acceptance Criteria

- [ ] `parrot sdd techwiki check --spec sdd/specs/agent-brain.spec.md --root .` passes (no missing pages) (spec §5).
- [ ] `wiki/memory/dream-cycle.md` no longer instructs readers to use `LongTermMemoryMixin`.
- [ ] Every Gotcha from spec §7 appears on `agent-brain.md`.
- [ ] The pages describe the merged code (deviations noted in the Completion Note).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py::TestBrainDocs -q`

---

## Test Specification

See the `TestBrainDocs` block — plain file-content assertions, no imports from `parrot`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§1, §2, §7, §10)
3. **Check dependencies** — TASK-5808 … TASK-5815 must all be `done`
4. **Verify the Codebase Contract** — read the merged code first
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `FILL IN` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`, then the techwiki check
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5816 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: wiki/memory/agent-brain.md created and dream-cycle.md updated. Review fix 3575d0bb49 corrected false claims (feedback coder-feedback:5556180836486eee255024bf; verified by 10 passing test_service tests and parrot sdd techwiki check = ok). Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 1 · Duration: 300s · Tokens: 1338269/9451

**Deviations from spec**: none
