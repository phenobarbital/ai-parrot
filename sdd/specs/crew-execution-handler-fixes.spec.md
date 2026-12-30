---
jira: NAV-11090
type: feature
base_branch: dev
projects: [ai-parrot-server]
tags: [crew, tenancy, security]
docs:
  policy: none
---

# Feature Specification: Crew Execution Handler Fixes

**Feature ID**: FEAT-1098
**Date**: 2026-12-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.5

---

## 1. Motivation & Business Requirements

### Problem Statement

Source: `issue:e98226daa7d1` (vulnerability, major).

`CrewExecutionHandler.put` compares the caller's tenant with the job's tenant only when
`job_manager.get_job(job_id)` returns a job. `JobManager` drops finished jobs from memory after `job_ttl`
(24 h by default), but `CrewExecutionHandler._active_crews` never evicts. Once the job is gone and the crew is
still cached, the request is not tenant-checked: a logged-in user of another tenant who holds the job id can run
`ask` and `summary` on that crew.

The per-job branch of `CrewExecutionHandler.get` has the same condition, which exposes agent statuses and
results. The issue names only `put`; `get` was found while triaging it and the owner approved fixing both.
`patch` already denies unknown jobs.

### Goals
- G1: `put` answers 404 when the job is unknown to the `JobManager`.
- G2: the per-job branch of `get` answers 404 when the job is unknown to the `JobManager`.

### Non-Goals (explicitly out of scope)
- Changes to `resolve_session_tenant` (`_tenancy.py`), which is being changed by brief `07d89a5ca3bb`.
- Deferred: evicting `_active_crews` together with the job — a memory-growth concern, not needed to close the hole.
- Deferred: falling back to `JobManager.get_job_async` for jobs that survive only in Redis — justified if owners need crews after `job_ttl`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fbc28be9710d95e26ed066d0f6a321c2932c2e99616518b86bf164af08e5d8c9 evaluation_digest=sha256:4a58d462ad19214820cc139bd86eee0622f95149bf4bc321bf6c48c01d3e15df rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Both methods adopt the condition `patch` already uses: a missing job and a foreign job are the same case, and both
return the existing 404 response. The response bodies do not change, so existence is still not disclosed.

Accepted consequence: the owning tenant also gets 404 for `ask`, `summary` and per-job status once its job has
expired from the `JobManager`. Without the job there is no record of who owns the crew, so access fails closed.

### Component Diagram
```
request ──→ resolve_session_tenant ──→ JobManager.get_job ──(None or foreign tenant)──→ 404
                                               └──(own job)──→ _active_crews ──→ ask / summary / status
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `JobManager.get_job` | uses | unchanged |
| `CrewExecutionHandler._job_tenant` | uses | unchanged |

### Data Models
None.

### New Public Interfaces
None.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Deny unknown jobs | R6 | `CrewExecutionHandler.patch` condition — verified: `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py:307` | G1, G2, AC1, AC2 | two conditions changed | ~2 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 2 · est. new LOC 2

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Deny unknown jobs | no | condition copied from `patch` | two-line change, built inline |

### Module 1: Deny unknown jobs
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py`
- **Responsibility**: deny per-job access when the job is unknown or belongs to another tenant.
- **Depends on**: none
- **Interface Skeleton** *(no signature changes)*:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py  (modifies :139 and :586)
  class CrewExecutionHandler(BaseView):
      async def get(self):
          """Per-job branch: 404 when the crew or the job is unknown, or the job's tenant differs."""
      async def put(self):
          """404 when the job is unknown or its tenant differs."""
  ```

---

## 4. Test Specification

### Unit Tests
None; the behaviour is covered over HTTP by the existing tenant-isolation class.

### Integration Tests
| Test | Description |
|---|---|
| `test_get_detail_unknown_job_hidden` | crew cached, job gone: GET per-job status and per-agent result answer 404 |
| `test_put_interact_unknown_job_hidden` | crew cached, job gone: PUT `ask` and `summary` answer 404 and never reach the crew |
| `test_put_interact_same_tenant_allowed` | known job of the caller's tenant: PUT `ask` still answers 200 |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py
- packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py
markers: none

### Test Data / Fixtures

The existing `authenticated_execution_app` and `_plant_job` helpers.

---

## 5. Acceptance Criteria

- [ ] **AC1** A PUT `ask` or `summary` request for a cached crew whose job is unknown answers 404 without calling the crew.
- [ ] **AC2** A GET per-job request (with or without an agent id) for a cached crew whose job is unknown answers 404.
- [ ] **AC3** Requests for a known job of the caller's own tenant keep answering 200 on GET per-job status and PUT `ask`.
- [ ] **AC4** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.handlers.crew.execution_handler import CrewExecutionHandler  # verified: packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:51
```

### Existing Class Signatures
```python
# packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py
class CrewExecutionHandler(BaseView):
    _active_crews: dict = {}  # line 43
    async def _get_crew(self, job_id: str) -> Optional[AgentCrew]:  # line 92
    @staticmethod
    def _job_tenant(job: Any) -> str:  # line 99
    async def patch(self):  # line 273, reference condition at line 307
# packages/ai-parrot/src/parrot/jobs/manager.py
class JobManager:
    def get_job(self, job_id: str) -> Optional[Job]:  # line 349
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| none | `JobManager.get_job()` | existing call | `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py:138`, `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py:585` |

### Does NOT Exist (Anti-Hallucination)
- ~~`CrewExecutionHandler._evict_crew()`~~ — nothing removes entries from `_active_crews`
- ~~`AgentCrew.tenant`~~ as a source of ownership here — the owner is stored only in `job.metadata["tenant"]`

### Edit Sites (Blueprint Anchors)

Verified against: ba4cce3edf

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py` | MODIFY | `if not crew or (job is not None and self._job_tenant(job) != tenant):` | `execution_handler.py:139` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/execution_handler.py` | MODIFY | `if job is not None and self._job_tenant(job) != tenant:` | `execution_handler.py:586` | 1 |
| `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` | MODIFY | `async def test_put_interact_cross_tenant_hidden(` | `test_saas_auth_hardening.py:599` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Same condition and same 404 body as the existing cross-tenant denial.

### Known Risks / Gotchas
- Owners lose `ask`, `summary` and per-job status after `job_ttl`. This is intended (§2).
- Deploy note: a process restart already loses both the crew and the job, so nothing changes there.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:fbc28be9710d95e26ed066d0f6a321c2932c2e99616518b86bf164af08e5d8c9 evaluation_digest=sha256:4a58d462ad19214820cc139bd86eee0622f95149bf4bc321bf6c48c01d3e15df rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/.parrot/worktrees/feat-FEAT-1098-crew-execution-handler-fixes/sdd/specs/crew-execution-handler-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, server
- Unmapped tags: crew, security, tenancy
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
      "crew",
      "security",
      "tenancy"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/.parrot/worktrees/feat-FEAT-1098-crew-execution-handler-fixes/sdd/specs/crew-execution-handler-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:4a58d462ad19214820cc139bd86eee0622f95149bf4bc321bf6c48c01d3e15df",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:fbc28be9710d95e26ed066d0f6a321c2932c2e99616518b86bf164af08e5d8c9",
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

- [x] Fix `get` as well as `put`? — *Resolved by the owner, 2026-12-30*: yes, both.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none` — no page documents the fail-open behaviour being removed.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | Jesus Lara | Initial draft from issue:e98226daa7d1 |
