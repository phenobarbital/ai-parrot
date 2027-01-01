---
jira: NAV-11117
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [registry, roost, pbac, bugfix]
docs:
  policy: required
  pages: [wiki/bots/testing/stateful-testing.md]
  api_modules: [parrot.registry.registry]
---

# Feature Specification: AgentRegistry.unregister clears roost and policy state

**Feature ID**: FEAT-1105
**Date**: 2027-01-01
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch release

---

## 1. Motivation & Business Requirements

### Problem Statement

`AgentRegistry.unregister(name)` removes the agent's `BotMetadata` and its cached instance, and
nothing else (ledger `issue:6f13e42a0e90`, found by FEAT-1103's stateful tests). Two kinds of
per-agent state survive the removal:

1. **Roost capability entries.** `register()` mirrors `metadata.roost.capabilities` into the
   capability index. After `unregister`, `capability_registry.find_exact(...)` still returns the
   removed agent, so routing can pick a target that no longer exists.
2. **Policy-source state.** `_policy_source_failures[name]` and `_pending_db_permissions[name]`
   stay. `agent_policy_ready(name)` keeps returning `False` for a name that is gone, and a later
   registration under the same name inherits the old failure and the old pending DB permissions
   (which `setup()` would then replay for the new agent).

### Goals
- G1: after a successful `unregister(name)`, the capability index holds no entry for `name`.
- G2: after a successful `unregister(name)`, `name` carries no policy-source failure and no
  pending DB permissions, so a later registration under that name starts from a clean state.
- G3: the two FEAT-1103 directed tests for this issue run as ordinary regression tests.

### Non-Goals (explicitly out of scope)
- `_agents_with_policy` and the policies already loaded into the PDP evaluator are not touched:
  the evaluator has no per-agent unload in this code path, and keeping the record is the
  fail-closed side (a re-registered name is still treated as policy-protected).
- `clear_registry()` is unchanged.
- `unregister` of a name that is not registered changes nothing and still returns `False`.
- Deferred: unloading an agent's policies from the PDP on unregister — a confirmed report that a
  removed agent's PDP rules grant or deny access they should not.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0d13520bbae86a137d69a97c847f7267434d1c6e60bcd6bc58997c1f2ca27570 evaluation_digest=sha256:a159cb5d8d76c0f74494678ad62e4cf7675e83488907eacc5a5caed47863d70a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One change inside `AgentRegistry.unregister`, after the metadata entry has been popped and found
to exist:

1. Drop the agent's mirrored entries with the existing `CapabilityRegistry.unregister_agent(name)`.
   The capability registry is created lazily by the `capability_registry` property; `unregister`
   must not create it just to empty it, so it reads the `_capability_registry` attribute with
   `getattr(self, "_capability_registry", None)` and calls `unregister_agent` only when it exists.
2. `self._policy_source_failures.pop(name, None)`.
3. `self._pending_db_permissions.pop(name, None)`.

The return contract (`True` removed / `False` unknown, never raises) and the log line stay as
they are. No new public symbol.

### Component Diagram
```
AgentRegistry.unregister(name)
   ├── _registered_agents.pop(name)          (existing)
   ├── metadata._instance = None             (existing)
   ├── _capability_registry.unregister_agent(name)   (new call, only if the registry exists)
   ├── _policy_source_failures.pop(name)     (new)
   └── _pending_db_permissions.pop(name)     (new)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `CapabilityRegistry.unregister_agent` | uses | Already used by `_mirror_roost(replace=True)` |
| `AgentRegistry.agent_policy_ready` | behaviour change | Returns `True` again for a removed name |

### Data Models
None.

### New Public Interfaces
None.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: unregister cleanup | R6 | `CapabilityRegistry.unregister_agent` — verified: `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:257` | G1, G2, AC1, AC2, AC3 | three statements at the existing site | ~6 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 1 · est. new LOC 6

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: unregister cleanup | yes | Statements, order and the no-lazy-creation rule are fixed in §2 Overview | — |

### Module 1: unregister cleanup
- **Path**: `packages/ai-parrot/src/parrot/registry/registry.py`
- **Responsibility**: make `unregister` remove the agent's capability entries, policy-source
  failures and pending DB permissions; turn the two strict-xfail tests into plain tests; add
  directed cases; update the wiki paragraph that describes the xfails.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/registry/registry.py  (modifies registry.py:822)
  class AgentRegistry:  # verified: packages/ai-parrot/src/parrot/registry/registry.py:337
      def unregister(self, name: str) -> bool:  # verified: registry.py:822 — signature unchanged
          """Remove a single agent from the registry.

          Drops the BotMetadata entry, its cached ``_instance``, the agent's mirrored roost
          capability entries, its policy-source failures and its pending DB permissions.
          Policies already loaded into the PDP and the ``has_agent_policy`` record are kept.

          Returns ``True`` if an entry was removed, ``False`` (and no state change) if ``name``
          was not registered. Never raises for an unknown name.
          """
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_unregister_removes_roost_entry` (existing, marker removed) | M1 | No capability entry for the removed agent |
| `test_unregister_clears_policy_failure` (existing, marker removed) | M1 | `agent_policy_ready(name)` is `True` after removal |
| `test_unregister_clears_pending_db_permissions` (new, `test_unregister.py`) | M1 | `register_db_bot_policies(name, <non-empty>)` with no evaluator, then `unregister`: `name` is absent from `_pending_db_permissions` and `agent_policy_ready(name)` is `True` |
| `test_reregister_after_unregister_starts_policy_ready` (new) | M1 | Register a bot class declaring `policy_rules` (not ready), unregister, register a plain bot under the same name: `agent_policy_ready(name)` is `True` |
| `test_unregister_unknown_leaves_policy_state` (new) | M1 | Policy failure recorded for a never-registered name survives `unregister(name)`, which returns `False` |
| `test_unregister_does_not_create_capability_registry` (new) | M1 | On a fresh registry with one plain agent and no `_capability_registry` attribute set, `unregister` leaves that attribute unset |

`test_unregister_does_not_create_capability_registry` must first check whether `register()` of an
agent without `roost` already creates the capability registry (`_mirror_roost` is called with
`replace=` and touches the property when `replace=True`). If it does, the test deletes the
attribute before calling `unregister` so the assertion is about `unregister` alone.

### Integration Tests
| Test | Description |
|---|---|
| `test_agent_registry_machine` (existing) | The FEAT-1103 lifecycle machine still passes |

### Validation Contract

tests:
- packages/ai-parrot/tests/registry/test_unregister.py
- packages/ai-parrot/tests/registry/test_agent_registry_stateful.py
markers: none

### Test Data / Fixtures
Reuse the `registry` fixture of `test_unregister.py` and `PolicyBot` / `_fresh_registry` of
`test_agent_registry_stateful.py`. A new test in `test_unregister.py` that needs a policy-declaring
bot defines its own small `AbstractBot` subclass with a `policy_rules` class attribute, as
`PolicyBot` does.

---

## 5. Acceptance Criteria

- [ ] **AC1** After `unregister(name)` returns `True` for an agent registered with roost capabilities, `capability_registry.find_exact(<capability>)` returns no entry whose `metadata["agent_name"]` is `name`.
- [ ] **AC2** After `unregister(name)` returns `True`, `agent_policy_ready(name)` is `True` and `name` is in neither `_policy_source_failures` nor `_pending_db_permissions`.
- [ ] **AC3** `unregister` of an unregistered name returns `False`, raises nothing and leaves `_policy_source_failures` and `_pending_db_permissions` unchanged.
- [ ] **AC4** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC5** `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` contains no `xfail` marker, and both files of the Validation Contract pass.
- [ ] **AC6** `wiki/bots/testing/stateful-testing.md` no longer describes the two registry tests as strict xfails and states that they are regression tests for `issue:6f13e42a0e90`.
- [ ] **AC7** `unregister` does not create the capability registry when it does not exist yet.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.registry.registry import AgentRegistry  # verified: packages/ai-parrot/src/parrot/registry/registry.py:337
from parrot.bots.abstract import AbstractBot  # verified: packages/ai-parrot/tests/registry/test_unregister.py (import in use)
from parrot.roost.directory import RoostAgentConfig  # verified: packages/ai-parrot/tests/registry/test_agent_registry_stateful.py:13
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/registry/registry.py
class AgentRegistry:  # line 337
    self._policy_source_failures: Dict[str, set[str]] = {}  # line 394
    self._pending_db_permissions: Dict[str, Any] = {}  # line 396
    def agent_policy_ready(self, name: str) -> bool:  # line 503
    def register_db_bot_policies(self, name, permissions) -> int:  # line 639 — with no evaluator it records
        # the "db" failure and the pending permissions, then returns 0 (lines 672-677)
    def unregister(self, name: str) -> bool:  # line 822
    @property
    def capability_registry(self) -> "CapabilityRegistry":  # line 1744 — lazily creates self._capability_registry
    def _mirror_roost(self, name: str, metadata: BotMetadata, *, replace: bool) -> None:  # line 1753
    def clear_registry(self) -> None:  # line 1866

# packages/ai-parrot/src/parrot/registry/capabilities/registry.py
class CapabilityRegistry:
    def unregister_agent(self, agent_name: str) -> int:  # line 257 — drops every AGENT entry of agent_name
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| cleanup in `unregister` | `CapabilityRegistry.unregister_agent()` | method call on `self._capability_registry` when set | `capabilities/registry.py:257` |

### Does NOT Exist (Anti-Hallucination)
- ~~`AgentRegistry._pending_permissions`~~ — the attribute is `_pending_db_permissions`
- ~~`AgentRegistry.clear_agent_policy()` / `AgentRegistry.unregister_policies()`~~ — no per-agent policy removal method exists
- ~~`CapabilityRegistry.unregister(name)`~~ for agents — the per-agent call is `unregister_agent(agent_name)`
- ~~`fakeredis` / any new fixture module~~ — not needed; the tests use plain in-memory registries

### Edit Sites (Blueprint Anchors)

Verified against: 848d090ce2

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `        self.logger.info("Unregistered bot: %s", name)` | `registry.py:843` | 1 |
| `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` | MODIFY | `@pytest.mark.xfail(` | `test_agent_registry_stateful.py:98` and `:123` | 2 — each is followed by `strict=True,` and a `raises=_StaleRoostEntry,` (first) or `raises=_StalePolicyFailure,` (second) line; remove both five-line decorators |
| `packages/ai-parrot/tests/registry/test_unregister.py` | MODIFY | `    def test_unregister_never_raises_for_missing(self, registry):` | `test_unregister.py:62` | 1 |
| `wiki/bots/testing/stateful-testing.md` | MODIFY | `  - Registry: two directed tests, ` + "`test_unregister_removes_roost_entry`" + ` and` | `stateful-testing.md:193` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Insert the three cleanup statements between `metadata._instance = None` (line 842) and the
  log line (line 843).
- In `test_agent_registry_stateful.py`, after removing both decorators, also remove the now-unused
  `import pytest` (line 8) and the `PRODUCTION_ISSUE` constant (line 17) so `ruff check` stays
  clean. Keep the `_StaleRoostEntry` / `_StalePolicyFailure` classes and the `raise` statements:
  the tests keep their bodies and now fail plainly if the leak returns. Update the module
  docstring only if it mentions xfail.
- The wiki paragraph (lines 193-198) is rewritten to say: the two directed tests are regression
  tests for `issue:6f13e42a0e90` (fixed in FEAT-1105); the registry machine still does not model
  roost or policy state.

### Known Risks / Gotchas
- `register_db_bot_policies` may be called for a name before or after `register`. Clearing the
  pending permissions on unregister means a DB bot that is unregistered and later re-registered
  needs its loader to declare the permissions again, which `BotManager` does on every DB load.
- The capability registry must not be created by `unregister` (AC7): the property imports numpy
  lazily on first access.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:0d13520bbae86a137d69a97c847f7267434d1c6e60bcd6bc58997c1f2ca27570 evaluation_digest=sha256:a159cb5d8d76c0f74494678ad62e4cf7675e83488907eacc5a5caed47863d70a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/registry-registry-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: bugfix, pbac, registry, roost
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "bugfix",
      "pbac",
      "registry",
      "roost"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/registry-registry-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a159cb5d8d76c0f74494678ad62e4cf7675e83488907eacc5a5caed47863d70a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:0d13520bbae86a137d69a97c847f7267434d1c6e60bcd6bc58997c1f2ca27570",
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

None.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document — spec authored from ledger issue:6f13e42a0e90 by /sdd-fix)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/testing/stateful-testing.md` — update: the registry bullet under "Known production gaps are pinned, not hidden"
- **API modules** (informational):
  - `parrot.registry.registry`

---

## Worktree Strategy

- **Isolation**: one feature worktree `feat-FEAT-1105-registry-registry-fixes`.
- **Module dependency graph**: one module, no edges.
- **Shared files**: none across modules.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: FEAT-1103 (merged to `dev` in PR #2523) — it supplies the two directed tests.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-01 | Jesus Lara | Initial spec from ledger issue:6f13e42a0e90 |
