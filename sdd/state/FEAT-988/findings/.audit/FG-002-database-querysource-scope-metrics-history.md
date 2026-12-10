---
id: FG-002
query_id: Q026, Q027, Q029, Q030
type: git_log
intent: "QuerysourceToolkit, DatabaseAgent/toolkits, RequestScope seam and metric registry history (collisions, template age)."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FG-002
---

# FG-002 — QuerysourceToolkit and the scope seam are quiet; DatabaseAgent got graph mode last week

## Summary

`parrot_tools/querysource` has **no commit in the last 45 days**; its last change is 2026-10-06 (FEAT linked
A2UI python-transform gate). `handlers/scope.py` was last touched on 2026-10-28 (FEAT-756 review leftovers) and
`parrot/metrics` was written in a single day (2026-10-28) and has not changed since, so the registry template
is stable. `bots/database` had 4 commits, all in `agent.py`: FEAT-938 graph mode (2026-12-03, +218 then
+87/-43) and a schema-graph fix (2026-12-04). None of the `bots/database/toolkits/*` files changed in 45 days.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource`
  commit: `c4c7fcbce9` 2026-10-06 — feat(linked-a2ui-recipes-transforms): TASK-4109 — toolkit python-transform gate (most recent commit on the path)
- path: `packages/ai-parrot-tools/src/parrot_tools/querysource`
  commit: `fedece24ad` 2026-09-30 — fix(a2ui-linked): lane deadlock, stale derived joins, ignored_params and cycle-check findings from review
- path: `packages/ai-parrot-tools/src/parrot_tools/querysource`
  commit: `c07570138d` 2026-09-30 — feat(querysource-toolkit): dashboard-owned sources and widget data origins for `qs_build_linked_dashboard`
- path: `packages/ai-parrot/src/parrot/bots/database/agent.py`
  commit: `238bf56394` 2026-12-04 — fix(schema-graph-enrichment-fixes): fit join alternatives within budgets (+2)
- path: `packages/ai-parrot/src/parrot/bots/database/agent.py`
  commit: `c8ed009e28` 2026-12-03 — fix(graph-databasetoolkit): TASK-5893 review fixes (+87/-43)
- path: `packages/ai-parrot/src/parrot/bots/database/agent.py`
  commit: `190f25aad6` 2026-12-03 — feat(graph-databasetoolkit): TASK-5893 — graph mode in DatabaseAgent (+218/-3)
- path: `packages/ai-parrot/src/parrot/bots/database/agent.py`
  commit: `4030311840` 2026-11-12 — feat(otel-attribution): HOTFIX-otel-attribution-3 — overriding agents bind agent and tenant (+2)
- path: `packages/ai-parrot-server/src/parrot/handlers/scope.py`
  commit: `068f7054f7` 2026-10-28 — fix(metric-definition-registry): TASK-4873 — registry leftovers from FEAT-756 review (+4/-1; also `metrics/registry.py` +112/-25, `metrics/models.py`, `metrics/context.py`)
- path: `packages/ai-parrot/src/parrot/metrics/store.py`
  commit: `51ccc58611` 2026-10-28 — feat(metric-definition-registry): TASK-4844 (store.py +63, loader.py +132)
- path: `packages/ai-parrot/src/parrot/metrics/registry.py`
  commit: `ca12db6d91` 2026-10-28 — feat(metric-definition-registry): TASK-4847 (+166)
- path: `packages/ai-parrot/src/parrot/metrics/models.py`
  commit: `575313291c` 2026-10-28 — feat(metric-definition-registry): TASK-4843 (+278)

## Notes

- Collision risk by area: QuerysourceToolkit — none; scope seam — none; metric registry — none;
  DatabaseAgent `agent.py` — recent (FEAT-938 graph mode, FEAT-978 schema-graph fixes), both indexes complete.
- FEAT-938 added a graph mode to `DatabaseAgent`; the hard cut must cover that path as well as the SQL
  toolkits (the parent's blast-radius list has `knowledge/wiki/schema/graph_adapters.py`).
- `4030311840` shows `DatabaseAgent` already binds agent and tenant for OTel attribution — a tenant value is
  available on that agent.
- [cross-lane: type=read, intent=`bots/database/agent.py` graph-mode code added by 190f25aad6/c8ed009e28 — does it query the database outside `execute_query`?]
- [cross-lane: type=grep, intent=where `DatabaseAgent` takes the tenant it binds for OTel (4030311840)]
