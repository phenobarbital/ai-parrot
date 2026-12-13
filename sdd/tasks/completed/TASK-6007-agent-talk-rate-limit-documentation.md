# TASK-6007: Documentation — wiki/bots/agent-talk-rate-limiting.md

**Feature**: FEAT-953 — AgentTalk HTTP and WebSocket Rate Limiting
**Spec**: `sdd/specs/agent-talk-ratelimit.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6003, TASK-6004, TASK-6005
**Assigned-to**: unassigned

## Context

The spec docs.policy is required. Create exactly one authored wiki page from the repository techwiki template, documenting implemented APIs and transport guarantees rather than copying planning placeholders.

## Scope

**Ladder**: R7 · M1 documentation slice · reuses shared Redis and scope (packages/ai-parrot-server/src/parrot/handlers/scope.py:145); gap N1 · AC10/AC11 · M1 estimate 250 non-test LOC; docs task adds 0 runtime LOC.

Create the declared wiki page; append one documentation-contract test to the already-declared M1 unit file to execute the required techwiki validation through pytest. Preserve existing unit tests. Do not edit the spec, runner registry, global wiki index or another page.

**NOT in scope**: other tasks' deliverables, new runtime APIs/files/dependencies, per-agent overrides,
in-memory fallback, provider token budgets, or a new authentication implementation.

**Parallelism**: TASK-6003 supplies all documented limiter public symbols and creates test_agent_rate_limit.py, whose named documentation check is appended here. TASK-6004 supplies actual HTTP admission/accounting behavior; TASK-6005 supplies actual WebSocket identity/error/setup behavior. Only wiki page and the scoped unit-test addition are written; concurrent integration tests use a different file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/agent-talk-rate-limiting.md` | CREATE | Authored configuration/API/HTTP/WS/operations page |
| `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` | MODIFY | Append only test_agent_talk_rate_limit_documentation_contract and required stdlib imports |

## Codebase Contract (Anti-Hallucination)

Verified authoring base: `84a1816174a170da3d996f655ff08804c95e3ab4`. Dependency-created symbols are explicitly marked;
they do not exist on this base and must be checked after their producer lands.

### Verified Imports

```python
from pathlib import Path
import subprocess
# Documentation validation uses stdlib only. Runtime imports in examples are dependency-created:
from parrot.handlers.agent_rate_limit import (
    AgentTalkRateLimitConfig, AgentTalkPrincipal, AgentTalkRateLimitDecision,
    AgentTalkRateLimiter, install_agent_talk_rate_limit,
    resolve_agent_talk_principal, enforce_agent_talk_rate_limit,
)  # TASK-6003; check after dependency lands
```

Standard-library imports are runtime facilities. Pydantic validators/configuration,
aiohttp test utilities and redis.asyncio imports were checked in the installed environment.
No packages may be installed by this task. Relative new-module imports below refer to the
same dependency-created public symbols named here, not pre-existing exports.

### Existing Signatures to Use

- `sdd/templates/techwiki-page.md:1`: title/summary frontmatter, Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related sections.
- `packages/ai-parrot-server/src/parrot/handlers/agent.py:1586`: AgentTalk.post; TASK-6004 adds admission before upload.
- `packages/ai-parrot-server/src/parrot/handlers/stream.py:66`: StreamHandler; TASK-6005 adds setup/principal/admission behavior.
- TASK-6003 creates the seven exact public declarations from spec §3 M1 and `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py`. Its module docstring is fixed in that task's blueprint; re-read and count after it lands.
- Required documentation validation: `parrot sdd techwiki check --spec sdd/specs/agent-talk-ratelimit.spec.md --root .`. It is not a registered SDD runner; execute it from the named pytest check without modifying runners.

### Does NOT Exist

- The target wiki page and unit file do not exist on the authoring base; TASK-6003 creates the unit file first.
- No standalone techwiki runner adapter is configured in .parrot/test_runners.toml.
- Do not invent public symbol links or a deployment-wide protection guarantee for excluded endpoints.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/agent-talk-rate-limiting.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler"
  ]
}
```

## Implementation Notes

Use the shared activated environment; worktree imports must use
`PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`. Never run `uv sync`
in the worktree. Save logs under the primary checkout's `artifacts/logs/FEAT-953/`.
Use async I/O, existing aiohttp/Pydantic/Redis facilities, black and ruff. No dependency
changes or edits outside this task's file table. Preserve other workers' changes.
Blueprint FILL IN markers are planning instructions; remove every one from completed code.
No Delegation Contract is emitted: implementation branches/test bodies remain for the worker.


## Implementation Blueprint

### Steps (in order)

1. Read completed M1/M2/M3 code and copy the techwiki template to the declared wiki path — why: docs must reflect actual public API and transport handling.
2. Document all configuration, identity, accounting/error, failure/retry and excluded-route contracts — why: users need accurate bounds on what enabling the feature protects.
3. Append one documentation-contract test to the existing unit suite and run techwiki check there — why: the workflow requires a registered validation command and this reuses an existing declared test file.
4. Assert page/API/configuration coverage in addition to command exit — why: techwiki check itself is informational, so exit 0 alone is not proof of complete documentation.

### `wiki/bots/agent-talk-rate-limiting.md` (CREATE)

```markdown
---
title: AgentTalk HTTP and WebSocket Rate Limiting
summary: Opt-in shared per-user and tenant quotas enforced atomically in Redis.
---

# AgentTalk HTTP and WebSocket Rate Limiting

## Purpose

<!-- FILL IN: exact ingress scope and exclusions; AC10, spec §1/§2. -->

## Public API

- [AgentTalkRateLimitConfig](ref:parrot.handlers.agent_rate_limit.AgentTalkRateLimitConfig)
- [AgentTalkPrincipal](ref:parrot.handlers.agent_rate_limit.AgentTalkPrincipal)
- [AgentTalkRateLimitDecision](ref:parrot.handlers.agent_rate_limit.AgentTalkRateLimitDecision)
- [AgentTalkRateLimiter](ref:parrot.handlers.agent_rate_limit.AgentTalkRateLimiter)
- [install_agent_talk_rate_limit](ref:parrot.handlers.agent_rate_limit.install_agent_talk_rate_limit)
- [resolve_agent_talk_principal](ref:parrot.handlers.agent_rate_limit.resolve_agent_talk_principal)
- [enforce_agent_talk_rate_limit](ref:parrot.handlers.agent_rate_limit.enforce_agent_talk_rate_limit)

## Configuration & Parameters

<!-- FILL IN: all three env keys/defaults/bounds, restart, shared Redis, installer ordering. -->

## Usage Examples

<!-- FILL IN: complete opt-in/custom-host setup and exact HTTP 429/503 and WS frames. -->

## Gotchas

<!-- FILL IN: trusted canonical identity, charged/free actions, retries/no refunds,
outage and failover limits, independent-worker settings, PARROT_TEST_REDIS_URL. -->

## Related

<!-- FILL IN: verified repository links; describe separate HTTP stream exclusions explicitly. -->
```

**Why**: The template fixes documentation shape; every marker must become complete operational guidance.

### `packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py` (MODIFY)

```python
# Dependency-created file: packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py, produced by TASK-6003.
# Planned anchor: """Behavioral unit coverage for FEAT-953 shared admission."""
# Expected occurrences: 1 per TASK-6003's CREATE blueprint; not yet present on base.
# At execution, re-read file and run grep -Fc for this exact docstring; require 1.
# Add stdlib imports near imports and append only the named test at EOF:
from pathlib import Path
import subprocess

def test_agent_talk_rate_limit_documentation_contract() -> None:
    """Validate authored API/config/error docs and run the required techwiki command."""
    # FILL IN: discover repository root from this test path; read the declared wiki page.
    # FILL IN: assert all seven API ref links, three env keys, retry/outage/excluded-route coverage.
    # FILL IN: subprocess.run with explicit argv/cwd, captured diagnostics and timeout=60:
    # ["parrot", "sdd", "techwiki", "check", "--spec", "sdd/specs/agent-talk-ratelimit.spec.md", "--root", "."]
    # Require command success and independently assert no FILL IN markers remain in the page.
```

**Why**: This narrow test makes the mandated techwiki command runnable without inventing a runner or adding a new test path. The file overlap is serialized by TASK-6003.


### FILL IN checklist

- [ ] Complete all wiki template sections and valid public API links.
- [ ] Verify examples/response grammar/defaults against implemented code.
- [ ] Re-count dependency-created unit anchor and append one narrow documentation check.
- [ ] Run techwiki via pytest and inspect diagnostics; remove all page planning markers.

## Acceptance Criteria

- [ ] AC10: exactly the declared wiki page exists, all seven API refs resolve to implemented symbols and all config defaults/bounds are accurate.
- [ ] HTTP/WS examples describe exact retries/accounting, trusted identity, disabled behavior and excluded ingress routes.
- [ ] Redis outage/failover limits, custom-host install and dedicated validation service are documented.
- [ ] The required `parrot sdd techwiki check --spec sdd/specs/agent-talk-ratelimit.spec.md --root .` succeeds through the scoped pytest check; content coverage independently asserted.
- [ ] Existing M1 tests are preserved and no unrelated doc/runtime file is modified.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_agent_rate_limit.py::test_agent_talk_rate_limit_documentation_contract -q`

## Test Specification

One named documentation check validates actual public API links, all three env names, required response/operations guidance and absence of planning markers, then invokes techwiki with explicit argv and cwd. No Redis or LLM service is needed. Avoid running unrelated unit nodes as the documentation validation command.

## Agent Instructions

1. Use `$sdd-start` to provision the FEAT-953 feature worktree; never implement on dev.
2. Read `sdd/specs/agent-talk-ratelimit.spec.md` and verify dependency completion in `sdd/tasks/index/agent-talk-ratelimit.json`.
3. Reverify each source/import anchor, and dependency-created contracts after those tasks land.
4. Implement only this task's declared files from its blueprint and complete the FILL IN checklist.
5. Run its narrow Validation Commands and configured formatting/lint checks. Store evidence under artifacts/logs/FEAT-953/.
6. Commit only scoped implementation files. Complete through `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
7. Let finalization own the Completion Note, active-to-completed move and SDD state; do not manually mark completion or use legacy task-close commands.


## Completion Note


- Task: TASK-6007
- Feature: agent-talk-ratelimit
- Implementation SHA: 9067acd245303a5011342930ab7cdd2e90465de1
- Closed at (UTC): 2026-12-04T01:27:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 428s · Tokens: n/a |
| task_commit | 16eadee1d8 (merged by 9067acd245) |
