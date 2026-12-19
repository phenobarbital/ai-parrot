# TASK-6592: Documentation — wiki/tools/repl-worker-sandbox.md

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6579, TASK-6580, TASK-6583, TASK-6584, TASK-6585, TASK-6586, TASK-6587, TASK-6588, TASK-6589, TASK-6590, TASK-6591
**Assigned-to**: unassigned

---

## Context

Spec §10 **Documentation** and the frontmatter `docs.policy: required` (pages: `wiki/tools/repl-worker-sandbox.md`). The
page documents the worker-process execution model (FEAT-380/500/521); it says nothing yet about who owns a pool, the
per-agent settings, budgets, identity, invalidation, retirement or the model tool. This is the last task of the graph.

---

## Scope

**Ladder**: docs · R7 · extends the existing page (no new page) · est. — (documentation)

Add one section **"## 7. Lifecycle ownership and session isolation (FEAT-1046)"** before `## See also`, plus a History
bullet, covering every item spec §10 lists — read the merged code for each, never the spec alone:

1. **Lifecycle ownership** — stage A: `ReplTurn` (TASK-6580) owns the per-turn clone in both owners (AgentTalk, direct
   PandasAgent calls), hooks cleared by identity, `PythonREPLTool.aclose()` closes once; supervised shutdown with
   `WorkerConfig.drain_timeout_seconds` (TASK-6579).
2. **Global and per-agent settings** — `PYTHON_REPL_POOL_SCOPE` and the existing `PYTHON_REPL_*` keys; the five
   PandasAgent settings (`repl_pool_scope`, `repl_max_workers`, `repl_idle_ttl_seconds`, `repl_prewarm_workers`,
   `enable_repl_retirement_tool`) and their precedence kwarg → class → global, zero being a real value (TASK-6586).
3. **Budget arithmetic** — starting/virgin/assigned/retiring slots, both caps reserved atomically, immediate
   `WorkerPoolExhaustedError` at the ceiling in both scopes, one shared spare in B (TASK-6584/6585).
4. **Identity requirements** — `ReplSessionKey` fields and where each comes from, access revision, "absence of a reliable
   revision requires A", non-HTTP channels stay on A (TASK-6588).
5. **Invalidation limitations** — logout middleware on the named `api_logout` route, `invalidate_repl_session` for other
   producers, process-local only; deployments needing cross-process revocation keep A (TASK-6587).
6. **Failure semantics** — no host fallback, no replay, retire on doubt, crash/reset failure → kill.
7. **Observability** — metric names, the bounded dimensions, the aggregate log fallback without OpenTelemetry, the three
   alerts (TASK-6589).
8. **Staging procedure and rollback to A** — the AC7 canary (three cycles of 24 turns, counts back to baseline, PSS /
   descriptors / shared memory, latency percentiles, spare hit rate) and rollback by setting `PYTHON_REPL_POOL_SCOPE=turn`
   or the per-agent `repl_pool_scope="turn"`.
9. **Retirement** — outcomes (graceful, terminated, killed, overdue), EOF then SIGTERM at 80% then kill at the deadline,
   emergency exceptions that keep the immediate kill, system `retire_session` / `end_session` (TASK-6583/6590).
10. **The opt-in model tool** — `end_repl_session`, no arguments, `scheduled` / `no_worker`, loss of temporary variables, and
    the distinction between ending a worker and logging out (TASK-6591).

**NOT in scope**: code changes; a new wiki page; rewriting sections 1–6 beyond correcting statements the feature made
false (for example "Each tool instance owns a persistent, per-instance worker" in the introduction — qualify it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/repl-worker-sandbox.md` | MODIFY | New §7, History bullet, intro qualification |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```text
None — documentation only. Every symbol named on the page must exist in the merged feature branch
(grep it before writing it).
```

### Existing Signatures to Use
```text
wiki/tools/repl-worker-sandbox.md
  :1-3   frontmatter (title only)
  :5     # PythonREPLTool Sandbox: Worker-Process Execution Model
  :259   ## 3. Deployment configuration (WorkerConfig)
  :657   ## 6. History
  :746   ## See also
Symbols documented (created by the tasks in Depends-on): ReplTurn, PythonREPLTool.aclose/end_session,
WorkerHandle.retire, WorkerPool.retire_session, WorkerConfig.drain_timeout_seconds, ReplWorkerBudget, ReplSessionKey,
ReplPoolRegistry, PYTHON_REPL_POOL_SCOPE, PandasAgent repl_* settings, BotManager.invalidate_repl_session,
EndReplSessionTool / end_repl_session.
```

### Does NOT Exist
- ~~a cross-process invalidation mechanism~~ — do not document one (spec Known Shortcuts)
- ~~a capacity wait queue~~ — refusal is immediate in both scopes
- ~~a worker management command that takes a PID~~ — the feature adds none

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/repl-worker-sandbox.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Links to files outside the wiki bundle use commit-pinned GitHub URLs (template rule); links to code symbols use
  `ref:<defining_module>` targets with the name in the label only.
- Every number on the page (defaults, the 80% SIGTERM point, the drain default of 10 s) is read from the merged code.
- Keep the existing title and section numbering; append §7 rather than renumbering.

---

## Implementation Blueprint

### Steps (in order)
1. Qualify the introduction's "per-instance worker" sentence — *why*: stage A/B changed who owns a worker.
2. Write §7 with the ten subsections above — *why*: spec §10 lists exactly these.
3. Add a History bullet for FEAT-1046 and a See-also entry for the spec — *why*: page convention.
4. Run the validation commands.

### `wiki/tools/repl-worker-sandbox.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -Fc '## See also' repl-worker-sandbox.md) — :746 ; BEFORE — insert -->
## 7. Lifecycle ownership and session isolation (FEAT-1046)

### 7.1 Who owns a worker (stage A)
<!-- FILL IN: ReplTurn, aclose, supervised shutdown, drain_timeout_seconds — bounded by spec §2 Overview A -->
### 7.2 Settings
<!-- FILL IN: table of PYTHON_REPL_POOL_SCOPE + five PandasAgent settings, defaults, precedence, validation errors -->
### 7.3 Budget arithmetic
<!-- FILL IN: slot states, atomic reservation, WorkerPoolExhaustedError, one shared spare -->
### 7.4 Shared pools (stage B): identity and access revision
<!-- FILL IN: ReplSessionKey fields and sources, revision inputs, when a turn stays on A -->
### 7.5 Session end and invalidation
<!-- FILL IN: api_logout middleware, invalidate_repl_session, process-local limitation, idle TTL elsewhere -->
### 7.6 Failure semantics
### 7.7 Observability
### 7.8 Retirement
### 7.9 The opt-in end_repl_session tool
### 7.10 Staging procedure and rollback to A
<!-- FILL IN each — bounded by spec §10 and the merged code -->
```
```markdown
<!-- occurrences: 1 (verified: grep -Fc '## 6. History' repl-worker-sandbox.md) — :657 ; add a bullet at the end of that list -->
- **FEAT-1046**: per-turn clone ownership (stage A), opt-in shared per-agent pools with identity-bound leases (stage B),
  graceful worker retirement and the opt-in `end_repl_session` tool.
```

### FILL IN checklist
- [ ] intro qualification
- [ ] §7.1–§7.10
- [ ] History bullet and See-also entry
- [ ] every symbol and number checked against the merged code

---

## Acceptance Criteria

- [ ] The page covers every item of spec §10, each checked against the merged code.
- [ ] `parrot sdd techwiki check --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --root .` reports `status: ok` with no warnings.
- [ ] No statement on the page contradicts the shipped behaviour (stage A default, B opt-in, process-local invalidation).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_startup_memory_settings.py -q`

> Documentation task: the registered pytest command re-checks the settings and defaults the page documents (extended by
> TASK-6586); the real gate is `parrot sdd techwiki check --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --root .`.

---

## Test Specification

None beyond the validation commands — documentation only.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6579`, `TASK-6580`, `TASK-6583`, `TASK-6584`, `TASK-6585`, `TASK-6586`, `TASK-6587`, `TASK-6588`, `TASK-6589`, `TASK-6590`, `TASK-6591` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6592 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6592
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 727cf1efff1e8b69b744b870ef8d4569389362a7
- Closed at (UTC): 2026-12-19T12:22:36+00:00
- Fix commits: 727cf1efff1e8b69b744b870ef8d4569389362a7

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 2 · Duration: 213.9s · Tokens: 4459003/11818 |
