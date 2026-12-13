---
type: feature
base_branch: dev
projects:
  - ai-parrot
tags:
  - auth
  - pbac
  - roost
docs:
  policy: required
  pages:
    - wiki/mcp/roost/governed-peer-consultation.md
  api_modules:
    - parrot.auth.agent_guard
---

# Feature Specification: agent policy detection that agrees with the policy engine

**Feature ID**: FEAT-1018
**Date**: 2026-12-12
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.0
**Discovered-from**: `issue:670172159d21`

---

## 1. Motivation & Business Requirements

### Problem Statement

Peer consultation (FEAT-1009) treats an agent as public only when no loaded policy covers it.
`_has_agent_resource_policy` (`agent_guard.py:179`) decides that with navigator-auth's Python
helper `ResourcePolicy.covers_resource`. The real decision is made by navigator-auth's Rust engine,
which compiles resource patterns differently. Where the two disagree, the detector reports "no
policy" and `agent_access_allowed` returns `True` without asking the engine.

Measured on navigator-auth 0.29.0, with an allow policy restricted to the role `hr_admin` and a
caller without that role:

| Policy resource | Engine, `agent:chat` | Peer consultation today |
|---|---|---|
| `agent:hr-agent` | denied | denied |
| `agent:[h]r-agent` | denied | **allowed** |
| `[h]r-agent` (unqualified) | denied | **allowed** |
| `resources: []` (covers everything) | denied | **allowed** |

`covers_resource` builds a regular expression only for patterns holding `*` or `?`, so a pattern
with only a bracket class is compared literally; a policy without resources has no pattern to
match at all. The engine's dialect is not `fnmatch` either (`[^x]` negates and `[!x]` does not), so
no standard-library matcher reproduces it.

The ledger issue proposed the opposite change for a second point: require the covering policy to
also cover the action `agent:chat`. That was tested and **rejected by the owner**: with the same
`hr_admin` policy, the actions `*`, `agent:resolve` and `agent:configure` would each turn a denied
peer consultation into an allowed one, while the engine keeps denying. (`covers_action` does not
know the `*` action the engine honours, and `agent:resolve` is the action HTTP bot resolution
checks.) It would also contradict the FEAT-1009 amendment: public access requires a confirmed
absence of agent-targeting policy.

### Goals

- G1. Any loaded policy the engine applies to `agent:<name>` protects that agent for peer
  consultation, whatever syntax its resources use, including a policy without resources.
- G2. The change only makes access stricter: every agent the current check protects stays protected.
- G3. A policy protects the agent whatever its actions. The rule and its reason are written in the
  code and in the wiki, and pinned by tests.
- G4. An engine failure during the check denies, as policy inspection errors already do.

### Non-Goals (explicitly out of scope)

- Replaying declarations when the evaluator attaches: the first point of the ledger issue, already
  shipped by FEAT-1009 (commit `8786551175`).
- Making the detector action-aware (rejected by the owner, see above).
- Moving the readiness check into one registry wrapper. Both callers already check it; it is a
  refactor with no behaviour change.
- HTTP enforcement (`enforce_agent_access` and the chat handlers): they ask the engine directly.
- Policies whose pattern the engine matches against no real agent (`agent:{hr,it}-agent`, wrong
  letter case). The engine applies them to nothing; they are authoring errors.
- Deferred: fixing `ResourcePolicy.covers_resource` in navigator-auth — worth doing when that
  package next changes its matcher; this detector does not depend on it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d2c2a9137c71a840c4e4a70c988abb3ef3ca8973188d6c61d1cde3564d6b39de evaluation_digest=sha256:1d081df1c753523c65fa098d547c5ea8a32f13de998eae322197afed8e738375 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One module changes: `agent_guard.py`. `_has_agent_resource_policy` keeps its current
`covers_resource` loop as a first, cheap check. When that loop finds nothing, it returns the result
of a new private helper, `_engine_covers_agent`, instead of `False`.

The helper asks the engine one question: "does any of these policies' resources match
`agent:<name>`?". It builds a throwaway `PolicyEvaluator` holding:

1. One **deny** probe, priority 1, per loaded policy that could apply to an agent. The probe copies
   the policy's resources, names no actions (no action restriction) and applies to everyone
   (`groups: ["*"]`). Subjects, conditions, effect, actions and tenant of the original are dropped
   on purpose: the question is whether a policy covers the agent, not whom it lets in.
2. One **allow** probe on `agent:*`, priority 0, for everyone.

It then calls `check_access` for the agent. `allowed` is `True` only when no deny probe matched.
The inversion is the point: `check_access` reports an internal engine error as "not allowed", so an
error reads as "covered", and the caller goes on to the real evaluation, which denies.

A policy is skipped when it has resources and all of them are of a known type other than `agent`
(`tool:`, `kb:`, …): the engine never matches those to an agent. With no candidate left the helper
returns `False` without calling the engine, so ordinary tool policies cost nothing.

### Component Diagram
```
agent_access_allowed(has_policy=False)
   └─→ _has_agent_resource_policy(evaluator, name)
          ├─ covers_resource loop (unchanged) ── match ─→ True
          └─→ _engine_covers_agent(policies, name)
                 └─ throwaway PolicyEvaluator: deny probes + one allow probe
                        └─ check_access ─→ covered = not allowed
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `_has_agent_resource_policy` | modified | final `return False` becomes the helper's result |
| `agent_access_allowed` | none | already fails closed on any exception the detector raises |
| navigator-auth `PolicyEvaluator`, `ResourcePolicy` | uses | public constructors, `load_policies`, `check_access` |
| `build_principal_context`, `to_eval_context` | uses | identity for the probe call |

### Data Models

None.

### New Public Interfaces

None. The new function is module-private.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Engine-backed coverage check | R7 | `PolicyEvaluator.check_access` and `ResourcePolicy` (navigator-auth, `packages/ai-parrot/pyproject.toml:116`); `build_principal_context` — verified: `packages/ai-parrot/src/parrot/auth/permission.py:176`; `to_eval_context` — verified: `permission.py:240`. `ResourcePolicy.covers_resource` disagrees with the engine (§1), and nothing else answers the question: Does NOT Exist `_engine_covers_agent` (query: `grep -rn "def _engine_covers" packages/ai-parrot/src/`) | G1–G4, AC1–AC6 | 1 private function, 1 changed return, docstrings | ~60 |
| M2: Documentation | R6 | `wiki/mcp/roost/governed-peer-consultation.md:37` — existing "PBAC rule" entry | AC7 | one paragraph | ~4 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 1 · est. new LOC ~64

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Engine-backed coverage check | no | — | security-sensitive; the tests need judgement |
| M2: Documentation | no | — | prose |

### Module 1: Engine-backed coverage check
- **Path**: `packages/ai-parrot/src/parrot/auth/agent_guard.py`
- **Responsibility**: detect every policy the engine applies to `agent:<name>`, failing closed.
- **Depends on**: existing `_has_agent_resource_policy`, navigator-auth
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/auth/agent_guard.py
  # (modifies; new helper goes immediately above `def _has_agent_resource_policy(`, line 179)

  def _engine_covers_agent(policies: "Sequence[ResourcePolicy]", bot_name: str) -> bool:
      """Ask the policy engine whether any of ``policies`` applies to ``agent:<bot_name>``.

      Only resources count: subjects, conditions, effect, actions and tenant of each policy are
      ignored. An engine error counts as covered, so the caller fails closed.
      """
  ```

### Module 2: Documentation
- **Path**: `wiki/mcp/roost/governed-peer-consultation.md`
- **Responsibility**: state which policies protect an agent: any action, any pattern syntax the
  engine accepts, and policies without resources.
- **Depends on**: Module 1

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_bracket_pattern_policy_is_enforced` | M1 | `agent:[h]r-agent` and `[h]r-agent`, allow for `hr_admin`: the role is allowed, a caller without it is denied |
| `test_policy_without_resources_is_enforced` | M1 | `resources: []`, allow for `hr_admin`: same two outcomes |
| `test_policy_protects_whatever_its_actions` | M1 | actions `*`, `agent:resolve` and `agent:configure`: a caller without the role is denied |
| `test_detector_agrees_with_engine` | M1 | over a table of resource patterns and agent names, every pair the engine matches is detected |
| `test_unrelated_policies_keep_agent_public` | M1 | `tool:*`, `agent:other` and `agent:[x]y` leave `hr` public |
| `test_engine_error_during_coverage_check_denies` | M1 | the engine raising inside the coverage check denies |

### Integration Tests
| Test | Description |
|---|---|
| existing `test_peer_policy_directory.py`, `test_hosting.py` | discovery and serving keep their behaviour with the stricter detector |

### Validation Contract

tests:
- packages/ai-parrot/tests/auth/test_agent_access_by_identity.py
- packages/ai-parrot/tests/auth/test_agent_guard.py
- packages/ai-parrot/tests/roost/test_peer_policy_directory.py
- packages/ai-parrot/tests/roost/test_hosting.py
- packages/ai-parrot/tests/registry/test_register_db_bot_policies.py
markers: none

### Test Data / Fixtures
```python
# Reuse `_file_evaluator(tmp_path, policies)` (test_agent_access_by_identity.py:37): a real
# PolicyEvaluator loaded from a YAML file. No engine mocks except in the engine-error test, which
# patches `navigator_auth.abac.policies.evaluator.evaluate_single`.
```

---

## 5. Acceptance Criteria

- [ ] AC1. With an allow policy for role `hr_admin` on `agent:[h]r-agent`, `[h]r-agent` or
      `resources: []`, `agent_access_allowed(..., has_policy=False)` is `False` for a caller without
      the role and for a missing identity, and `True` for a caller with the role.
- [ ] AC2. A policy on the agent whose only action is `*`, `agent:resolve` or `agent:configure`
      still denies a caller it does not admit.
- [ ] AC3. For every pattern and name of the test table, if the engine matches the pair, the
      detector returns `True`.
- [ ] AC4. Every agent the previous check protected stays protected: the `covers_resource` loop is
      kept and its positive result is returned unchanged.
- [ ] AC5. An agent no policy covers stays public, including when the evaluator holds only policies
      on other resource types or other agents.
- [ ] AC6. An engine error inside the coverage check denies; policy names, patterns and exception
      text are never logged.
- [ ] AC7. `wiki/mcp/roost/governed-peer-consultation.md` states that a policy protects an agent
      whatever its actions and whatever pattern syntax it uses, and that a policy without resources
      protects every agent (`parrot sdd techwiki check`).
- [ ] Every pre-existing test of the five files in the Validation Contract passes unmodified.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] `ruff check` is clean on the changed Python files.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.

### Verified Imports
```python
# already at the top of agent_guard.py (lines 15-27)
from typing import TYPE_CHECKING, Optional

# lazy imports inside the helper (navigator-auth is optional at import time; mirror line 203)
from navigator_auth.abac.policies.abstract import PolicyEffect
from navigator_auth.abac.policies.environment import Environment
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
from navigator_auth.abac.policies.resource_policy import ResourcePolicy
from navigator_auth.abac.policies.resources import ResourceType
from parrot.auth.permission import build_principal_context, to_eval_context

# tests (test_agent_access_by_identity.py:5-13)
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
from parrot.auth.agent_guard import PEER_ACTION, agent_access_allowed
from parrot.auth.permission import PermissionContext, build_principal_context
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/auth/agent_guard.py
PEER_ACTION = "agent:chat"                                                    # line 175
def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool: ...  # line 179
#   line 211: `if policy.covers_resource(ResourceType.AGENT, bot_name) or policy.covers_resource("*", bot_name):`
#   line 213: `return False`  — the only line of the body that changes
def agent_access_allowed(                                                     # line 216
    evaluator: object | None, bot_name: str, context: "PermissionContext | None", *,
    has_policy: bool, action: str = PEER_ACTION) -> bool: ...

# packages/ai-parrot/src/parrot/auth/permission.py
def build_principal_context(principal: str, *, channel: str, tenant_id: Optional[str] = None,
                            roles: Optional[frozenset[str]] = None) -> "PermissionContext": ...  # line 176
def to_eval_context(context: "PermissionContext") -> "EvalContext": ...       # line 240

# navigator_auth/abac/policies/resource_policy.py (0.29.0)
class ResourcePolicy(AbstractPolicy):                                         # line 7
    def __init__(self, name, effect=PolicyEffect.ALLOW, description=None, resources=None, actions=None,
                 subjects=None, conditions=None, environment=None, priority=0, enforcing=False,
                 org_id=1, client_id=1, **kwargs): ...
    _resource_patterns: List[ResourcePattern]        # .resource_type (ResourceType or str), .pattern (str)

# navigator_auth/abac/policies/evaluator.py (0.29.0)
evaluate_single                                      # module-level name check_access calls (line 20, 483)
class PolicyEvaluator:                               # line 194
    def load_policies(self, policies: List[ResourcePolicy]) -> None: ...      # line 240
    def check_access(self, ctx, resource_type, resource_name, action, env=None, ...) -> EvaluationResult: ...  # line 410
    #   an engine exception is caught and returned as allowed=False
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_engine_covers_agent` | `_has_agent_resource_policy` | replaces the final `return False` | `agent_guard.py:213` |

### Does NOT Exist (Anti-Hallucination)
- ~~`_engine_covers_agent`~~ — this spec creates it
- ~~`PolicyEvaluator.covers()`~~ / ~~`PolicyEvaluator.find_policies()`~~ / ~~`PolicyIndex.get_for_resource()`~~ — no public coverage query exists
- ~~`PolicyEvaluator(default_effect=...)`~~ — the constructor takes only `cache_size` and `cache_ttl_seconds`
- ~~`EvaluationResult.error`~~ — an engine error is visible only as `allowed=False`

### Edit Sites (Blueprint Anchors)

Verified against: `9f546e2d08`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | `def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool:` | `agent_guard.py:179` | 1 |
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | `if policy.covers_resource(ResourceType.AGENT, bot_name) or policy.covers_resource("*", bot_name):` | `agent_guard.py:211` | 1 |
| `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` | MODIFY | `def test_policy_inspection_error_fails_closed(ctx: PermissionContext, caplog: pytest.LogCaptureFixture) -> None:` | `test_agent_access_by_identity.py:232` | 1 |
| `wiki/mcp/roost/governed-peer-consultation.md` | MODIFY | `- **PBAC rule**:` | `governed-peer-consultation.md:37` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Lazy navigator-auth imports inside the function, as `_has_agent_resource_policy` does.
- Let exceptions propagate: `agent_access_allowed` logs only the exception class and denies.
- `agent_access_allowed` is synchronous and runs in the event loop. The helper does no I/O; measured
  cost is 0.06 ms with 200 tool policies and about 4 ms with 200 agent policies.

### Known Risks / Gotchas
- **Do not invert the probes back.** With allow probes and a deny default, an engine error would
  read as "not covered" and make the agent public.
- **Do not replace the engine with `fnmatch`.** It disagrees in both directions (`[!x]`, `[^x]`, `]`).
- **Stricter on deploy.** A policy without resources now protects every agent, because the engine
  already applies it to every agent. None of the 33 policies in `policies/` is of that kind.
- **`_resource_patterns` is private** in navigator-auth, like `_index`, which this function already
  reads. A rename raises `AttributeError`, which denies.
- **The engine logs.** `PolicyEvaluator.load_policies` logs one INFO line with a count. It names no
  policy; leave it.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:d2c2a9137c71a840c4e4a70c988abb3ef3ca8973188d6c61d1cde3564d6b39de evaluation_digest=sha256:1d081df1c753523c65fa098d547c5ea8a32f13de998eae322197afed8e738375 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/998128594480/scratchpad/dev-clone/sdd/specs/auth-agent-guard-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: pbac, roost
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
      "pbac",
      "roost"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/998128594480/scratchpad/dev-clone/sdd/specs/auth-agent-guard-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:1d081df1c753523c65fa098d547c5ea8a32f13de998eae322197afed8e738375",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d2c2a9137c71a840c4e4a70c988abb3ef3ca8973188d6c61d1cde3564d6b39de",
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

- [x] Should a policy protect the agent only when it covers `agent:chat`? — *Owner: Jesus Lara*:
      No. Any policy targeting the agent protects it; fix the detection gap instead (2026-12-12).

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `—` · Status: skipped (ledger-sourced fix, no exploration doc)
> · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/mcp/roost/governed-peer-consultation.md` — update: the "PBAC rule" entry (which policies
    protect an agent).
- **API modules** (informational — docstring completeness expectation):
  - `parrot.auth.agent_guard`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-12 | Jesus Lara | Initial spec from `issue:670172159d21` |
