---
jira: NAV-11091
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [scheduler, multi-tenant, crews, reports]
docs:
  policy: required
  pages:
    - wiki/flows/scheduler/multi-worker.md
    - wiki/integrations/multi-repo-git-agent.md
---

# Feature Specification: Scheduler Manager Fixes (crew tenant and report time variables)

**Feature ID**: FEAT-1099
**Date**: 2026-12-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.5

---

## 1. Motivation & Business Requirements

### Problem Statement

Two ledger issues against `parrot/scheduler/manager.py`:

- `issue:93db42a9e418` (major). `CrewResolver.resolve()` calls `bot_manager.get_crew(name)` without a tenant, so
  every scheduled crew is looked up under the default tenant `"global"`. A schedule created from a tenant's execution
  history either fails ("Target not found") or runs a different, global crew that has the same name. The `tenant`
  column and `JobDefinition.tenant` exist, but `SavedExecutionService.schedule_execution()` does not fill them and no
  resolver reads them.
- `issue:c16ea76d7037` (minor). `AgentSchedulerManager.register_bot_schedules()` builds the
  `{AGENT_ID}_DAILY_REPORT` / `{AGENT_ID}_WEEKLY_REPORT` names from `chatbot_id or agent_id or name`.
  `AbstractBot.__init__` always fills `chatbot_id`, with a random `uuid4().hex` when none is given, so the fallbacks
  are never reached and the variables are silently ignored.

Honouring the stored tenant has one consequence that must be handled in the same change: the scheduler HTTP API
accepts `tenant` from the request body. That value is inert today; once the lookup uses it, an unchecked value would
let a caller run another tenant's crew.

### Goals

- G1. A scheduled crew is resolved under the tenant stored with its schedule, at creation and at every fire.
- G2. Schedules created from a tenant's execution history store that tenant.
- G3. The scheduler HTTP API cannot be used to point a schedule at another tenant's crew.
- G4. Report time variables work for bots without an explicit `chatbot_id`; an explicit one keeps precedence.

### Non-Goals (explicitly out of scope)

- Who may list, read, pause, delete or run a schedule. That is still `scheduler-manager-base` §8 Q1, a human decision.
- Repairing schedules saved before this change: their row has no tenant and nothing records which one was meant.
- Tenant scoping for `agent` and `service` targets: their registries have no tenant.
- Deferred: `tenant` in `schedule_fingerprint` — database jobs re-read the row at each fire, so a changed tenant is
  already picked up; justified only if a job starts to run from a cached definition.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:53cb7f4a7a269a13d31fe0950e73e5019ec6a9f96b1fccb4751c10477e6e3f17 evaluation_digest=sha256:3652558c842d70f069fc25fbb1ccb2ca1d37407c5d4e0ad155a1b01fd7304c74 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`TargetResolver.resolve()` gains an optional keyword `tenant`. `SchedulerManager` passes it at its two call sites
(`add_schedule` and `_execute_job`), only when the schedule has a tenant, so a resolver registered by a host with the
old signature keeps working for schedules without one. `CrewResolver` forwards it to `BotManager.get_crew(tenant=…)`,
which already normalizes `None` to `"global"`. The agent and service resolvers accept and ignore it.

`SavedExecutionService.schedule_execution()` passes its `tenant` argument, which the handler already derives from the
session.

`SchedulerJobsHandler` validates the tenant in force with the crew handlers' `resolve_session_tenant()`: on `POST`
when the body declares a tenant; on every update `PATCH`, for both the declared and the stored tenant. A mismatch is that helper's 400; an unresolvable tenant in SaaS mode is its 403.

The report variable name uses `chatbot_id` only when it was supplied (`_chatbot_id_explicit`, the rule
`memory_key_id` applies), then `agent_id`, then `name`. An object without that flag keeps its `chatbot_id`.

### Component Diagram
```
execution history ──(session tenant)──→ SavedExecutionService ─┐
HTTP POST/PATCH ──→ resolve_session_tenant ────────────────────┼→ SchedulerManager ──(tenant)──→ CrewResolver
                                                               │   add_schedule / _execute_job        │
                                                               └── JobDefinition.tenant (row / redis)  └→ get_crew(tenant=)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `TargetResolver` | modifies | one optional keyword |
| `BotManager.get_crew` | uses | already accepts `tenant` |
| `resolve_session_tenant` | uses | same identity crews are saved under |

### Data Models

None. `ServiceSchedule.tenant` and `JobDefinition.tenant` already exist.

### New Public Interfaces

None beyond the optional `tenant` keyword of `resolve()`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Tenant-aware crew resolution | R6 | `BotManager.get_crew(tenant=)` — verified: `packages/ai-parrot-server/src/parrot/manager/manager.py:4010`; `JobDefinition.tenant` — verified: `packages/ai-parrot-server/src/parrot/scheduler/models.py:177` | G1, G2, AC1, AC2, AC3, AC4 | one keyword and its call sites | ~15 |
| M2: Tenant check on the scheduler API | R2 | `resolve_session_tenant` — verified: `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:41` | G3, AC5, AC6 | call sites only | ~20 |
| M3: Report variable name | R6 | `AbstractBot._chatbot_id_explicit` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:650` | G4, AC7, AC8 | one condition | ~5 |

Totals: 3 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 2 · new 0 · deferred 1 · est. new LOC 40

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | §2 Overview; signatures below | |
| M2 | no | | touches a trust boundary |
| M3 | yes | §2 Overview | |

### Module 1: Tenant-aware crew resolution
- **Path**: `packages/ai-parrot-server/src/parrot/scheduler/base.py`, `scheduler/manager.py`, `scheduler/models.py`
  (DDL comment), `handlers/crew/saved_execution_service.py`
- **Responsibility**: carry the schedule's tenant to the crew lookup and store it from the execution history
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies scheduler/base.py:127 (Protocol), :226 (RegistryResolver); scheduler/manager.py:296, :352
  async def resolve(self, name: str, *, target_id: str | None = None, tenant: str | None = None) -> Any | None:
      """CrewResolver: look the crew up under ``tenant``; None means the default tenant. Others ignore it."""
  # call sites, verified: scheduler/base.py:478 and :1003 — ``tenant`` is passed only when it is set
  ```

### Module 2: Tenant check on the scheduler API
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/scheduler.py`, `handlers/crew/_tenancy.py` (docstring)
- **Responsibility**: reject a schedule tenant that is not the caller's
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies handlers/scheduler.py:103 (SchedulerJobsHandler)
  async def _check_tenant(self, tenant: str | None) -> None:
      """Raise the helper's web.HTTPBadRequest / web.HTTPForbidden unless ``tenant`` is unset or the caller's.

      Must run before the manager is called; the HTTP exception must not become a 500 in ``_map_error``.
      """
  ```

### Module 3: Report variable name
- **Path**: `packages/ai-parrot-server/src/parrot/scheduler/manager.py`
- **Responsibility**: build the variable name from an id that is stable across restarts
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # modifies scheduler/manager.py:418 (body and docstrings only; no signature change)
  def register_bot_schedules(self, bot: Any) -> int: ...
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_crew_resolver_uses_tenant` | M1 | same crew name in two tenants resolves to each tenant's own crew |
| `test_schedule_tenant_reaches_resolver` | M1 | `add_schedule` and the fire both pass the stored tenant |
| `test_resolver_without_tenant_keyword_still_works` | M1 | old-signature resolver, schedule without tenant |
| `test_schedule_execution` | M1 | the execution's tenant is stored |
| `test_post_foreign_tenant_rejected` | M2 | 400 and the manager is not called |
| `test_patch_foreign_tenant_rejected` | M2 | declared tenant, and any update of another tenant's schedule |
| `test_report_env_without_explicit_chatbot_id` | M3 | a real bot with no `chatbot_id` reads its variable |
| `test_report_env_explicit_chatbot_id_wins` | M3 | explicit id keeps precedence |

### Integration Tests
| Test | Description |
|---|---|
| `test_saved_executions_flow.py` | existing history → schedule flow stays green |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/scheduler/test_resolvers.py
- packages/ai-parrot-server/tests/scheduler/test_base_fire.py
- packages/ai-parrot-server/tests/scheduler/test_base_crud.py
- packages/ai-parrot-server/tests/handlers/test_scheduler_handlers.py
- tests/unit/test_saved_execution_service.py
- tests/integration/test_saved_executions_flow.py
markers: none

### Test Data / Fixtures

Existing `StubBotManager`, `_handler` and `mock_scheduler_manager` helpers in the files above.

---

## 5. Acceptance Criteria

- [ ] **AC1** A crew schedule with a tenant resolves the crew of that tenant when a same-named crew exists in another tenant.
- [ ] **AC2** The stored tenant is used both when the schedule is created and when it fires.
- [ ] **AC3** Scheduling a saved execution stores the execution's tenant in the schedule.
- [ ] **AC4** A schedule without a tenant resolves as before, including through a resolver whose `resolve()` has no `tenant` keyword.
- [ ] **AC5** `POST` of a schedule whose declared tenant differs from the session's tenant returns 400 and creates nothing.
- [ ] **AC6** A `PATCH` that sets another tenant, or updates a schedule owned by another tenant, is rejected with 400 and changes nothing.
- [ ] **AC7** A bot created without a `chatbot_id` gets its report time from the variable named after its `agent_id`.
- [ ] **AC8** A bot with an explicit `chatbot_id` still gets its report time from the variable named after that id.
- [ ] **AC9** The two wiki pages in §10 describe the new behaviour.
- [ ] **AC10** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.handlers.crew._tenancy import resolve_session_tenant  # verified: packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:41
from parrot.scheduler.manager import AgentResolver, AgentSchedulerManager, CrewResolver  # verified: packages/ai-parrot-server/tests/scheduler/test_resolvers.py:12
```

### Existing Class Signatures
```python
# packages/ai-parrot-server/src/parrot/manager/manager.py
async def get_crew(self, identifier: str, as_new: bool = False, tenant: Optional[str] = None) -> Optional[Tuple[AgentCrew, CrewDefinition]]  # line 4010
def _normalize_tenant(tenant: Optional[str]) -> str  # line 361 — ``tenant or "global"``
# packages/ai-parrot-server/src/parrot/scheduler/models.py
class JobDefinition(BaseModel): tenant: Optional[str] = None  # line 177
# packages/ai-parrot-server/src/parrot/scheduler/base.py
async def add_schedule(self, target_kind, target_name, schedule_type, schedule_config, *, tenant: str | None = None, ...)  # line 441
async def get_schedule(self, schedule_id: str) -> JobDefinition  # line 588
async def update_schedule(self, schedule_id: str, updates: dict[str, Any]) -> JobDefinition  # line 663 — ``tenant`` is editable
# packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py
async def resolve_session_tenant(request: web.Request, *, declared: str | None = None) -> str  # line 41 — raises web.HTTPBadRequest / web.HTTPForbidden
# packages/ai-parrot/src/parrot/bots/abstract.py
self._chatbot_id_explicit: bool  # line 650
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `CrewResolver.resolve(tenant=)` | `BotManager.get_crew()` | method call | `packages/ai-parrot-server/src/parrot/scheduler/manager.py:360` |
| `SchedulerJobsHandler._check_tenant` | `resolve_session_tenant()` | method call | `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py:41` |

### Does NOT Exist (Anti-Hallucination)
- ~~`TargetResolver.resolve(..., tenant=...)`~~ — no resolver takes a tenant today
- ~~`JobDefinition.metadata["tenant"]`~~ — `metadata` is spread into the target call as keyword arguments; never store the tenant there
- ~~`AbstractBot.chatbot_id is None`~~ — never true after `__init__`; use `_chatbot_id_explicit`

### Edit Sites (Blueprint Anchors)

Verified against: 3d89049411

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | `async def resolve(self, name: str, *, target_id: str \| None = None) -> Any \| None:` (Protocol; RegistryResolver) | `base.py:127`, `base.py:226` | 2 |
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | `target = await resolver.resolve(target_name, target_id=target_id)` | `base.py:478` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/base.py` | MODIFY | `target = await resolver.resolve(definition.target_name, target_id=definition.target_id)` | `base.py:1003` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/manager.py` | MODIFY | `entry = await bot_manager.get_crew(name)` | `manager.py:360` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/manager.py` | MODIFY | `getattr(bot, "chatbot_id", None)` | `manager.py:435` | 1 |
| `packages/ai-parrot-server/src/parrot/scheduler/models.py` | MODIFY | `-- reserved; enforcement is §8 Q1` | `models.py:38` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/saved_execution_service.py` | MODIFY | `target_kind="crew",` | `saved_execution_service.py:278` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scheduler.py` | MODIFY | `schedule = await self.manager.add_schedule(` | `scheduler.py:141` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/scheduler.py` | MODIFY | `action = str(payload.get("action", "update")).lower()` | `scheduler.py:166` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/_tenancy.py` | MODIFY | `the core `TenantContext` + a per-route decorator; nothing outside` | `_tenancy.py:8` | 1 |
| `wiki/flows/scheduler/multi-worker.md` | MODIFY | `-- reserved; enforcement is §8 Q1` | `multi-worker.md:194` | 1 |
| `wiki/integrations/multi-repo-git-agent.md` | MODIFY | `- **Report times need a fixed `chatbot_id`.** The variable names are built from` | `multi-repo-git-agent.md:364` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Tenant identity comes from the session (`resolve_session_tenant`), never from the request body.
- Keep the resolver keyword optional; `SchedulerManager.register_resolver()` is public.

### Known Risks / Gotchas
- `web.HTTPException` is an `Exception`: raised inside the handler's `try`, `_map_error` would turn it into a 500.
- On a host without `PARROT_SAAS_MODE` and with no tenant in the session, the caller's tenant is `"global"`, so
  declaring any other tenant is now a 400. The crew handlers already behave this way.
- PR #2477 (FEAT-1078) edits the lines around `base.py:1003`; whichever merges second has a small textual conflict.
- A crew definition whose own tenant differs from the requested one is treated as missing: the legacy Redis key lets
  the name `acme:sales` reach acme's crew from the default tenant.
- A host-registered crew (`register_target(kind="crew")`) still wins over the tenant lookup, as before.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:53cb7f4a7a269a13d31fe0950e73e5019ec6a9f96b1fccb4751c10477e6e3f17 evaluation_digest=sha256:3652558c842d70f069fc25fbb1ccb2ca1d37407c5d4e0ad155a1b01fd7304c74 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/scheduler-manager-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: crews, multi-tenant, reports, scheduler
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
      "server"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "crews",
      "multi-tenant",
      "reports",
      "scheduler"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/scheduler-manager-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:3652558c842d70f069fc25fbb1ccb2ca1d37407c5d4e0ad155a1b01fd7304c74",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:53cb7f4a7a269a13d31fe0950e73e5019ec6a9f96b1fccb4751c10477e6e3f17",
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

- [ ] Rows saved before this change keep `tenant = NULL` and resolve as `"global"`. Should an operator script assign them? — *Owner: Jesus Lara*
- [ ] Per-schedule authorization for list, read, pause, delete and run-now stays open in `scheduler-manager-base` §8 Q1. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the spec comes from ledger issues)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/flows/scheduler/multi-worker.md` — update: what the `tenant` column does
  - `wiki/integrations/multi-repo-git-agent.md` — update: report variables no longer need a fixed `chatbot_id`
- **API modules**: none

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | Jesus Lara | Initial draft from `issue:93db42a9e418` and `issue:c16ea76d7037` |
| 0.3 | 2026-12-30 | Jesus Lara | After review: AC6 covers every update; crew tenant re-checked after lookup |
| 0.2 | 2026-12-30 | Jesus Lara | Validation Contract: drop `test_scheduler_report_decorators.py`; six of its tests already fail on `dev` |
