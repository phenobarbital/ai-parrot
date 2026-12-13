# TASK-6387: Detect every policy the engine applies to an agent

**Feature**: FEAT-1018 — agent policy detection that agrees with the policy engine
**Spec**: `sdd/specs/auth-agent-guard-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:670172159d21`

---

## Context

`_has_agent_resource_policy` decides whether a loaded policy covers an agent. When it answers "no",
`agent_access_allowed` makes the agent public for peer consultation. It uses navigator-auth's Python
helper `covers_resource`, which misses bracket patterns (`agent:[h]r-agent`) and policies without
resources, although the Rust engine applies both. An unauthorized caller can then consult an agent
the policy protects (spec §1). This is access control: every doubtful case must deny.

---

## Scope

**Ladder**: R7 · reuses `PolicyEvaluator.check_access`, `ResourcePolicy`, `build_principal_context`, `to_eval_context` · est. 60 LOC

- Add the private function `_engine_covers_agent` immediately above `_has_agent_resource_policy`.
- Return its result from `_has_agent_resource_policy` when the existing loop finds nothing.
- Extend the docstring of `_has_agent_resource_policy`: the engine fallback, and the rule that a
  policy protects the agent whatever its actions, with the reason.
- Add the tests listed in the Test Specification.

**NOT in scope**: checking `covers_action` (rejected by the owner: it makes protected agents public),
`enforce_agent_access`, `registry.py`, `roost/hosting.py`, the wiki page (TASK-6388), any change to
navigator-auth.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | new private helper, one changed return, docstring |
| `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` | MODIFY | six new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/src/parrot/auth/agent_guard.py:15-27 (existing; the first line gains `Sequence`)
from typing import TYPE_CHECKING, Optional
if TYPE_CHECKING:
    from parrot.auth.permission import PermissionContext

# lazy, inside the helper (verified by running the blueprint against navigator-auth 0.29.0)
from navigator_auth.abac.policies.abstract import PolicyEffect
from navigator_auth.abac.policies.environment import Environment
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
from navigator_auth.abac.policies.resource_policy import ResourcePolicy
from navigator_auth.abac.policies.resources import ResourceType
from parrot.auth.permission import build_principal_context, to_eval_context

# packages/ai-parrot/tests/auth/test_agent_access_by_identity.py:5-13 (existing)
import logging
from pathlib import Path
from typing import Any
import pytest
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
from parrot.auth.agent_guard import PEER_ACTION, agent_access_allowed
from parrot.auth.permission import PermissionContext, build_principal_context
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/agent_guard.py
PEER_ACTION = "agent:chat"                                                     # line 175
def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool: ...  # line 179
def agent_access_allowed(evaluator, bot_name, context, *, has_policy, action=PEER_ACTION) -> bool: ...  # line 216
#   any exception from _has_agent_resource_policy is logged by class name only, and denies (lines 242-252)

# packages/ai-parrot/src/parrot/auth/permission.py
def build_principal_context(principal: str, *, channel: str, tenant_id: Optional[str] = None,
                            roles: Optional[frozenset[str]] = None) -> "PermissionContext": ...  # line 176
def to_eval_context(context: "PermissionContext") -> "EvalContext": ...        # line 240

# packages/ai-parrot/tests/auth/test_agent_access_by_identity.py
def _file_evaluator(tmp_path: Path, policies: str) -> PolicyEvaluator: ...     # line 37 (YAML items, 2-space indent)

# navigator_auth/abac/policies/evaluator.py — check_access calls the module-level name `evaluate_single`
# (line 483), catches any exception from it and returns allowed=False.
```

### Does NOT Exist
- ~~`_engine_covers_agent`~~ — this task creates it
- ~~`PolicyEvaluator.covers()`~~, ~~`PolicyIndex.get_for_resource()`~~ — no public coverage query exists
- ~~`PolicyEvaluator(default_effect=...)`~~ — the constructor takes only `cache_size`, `cache_ttl_seconds`
- ~~`EvaluationResult.error`~~ — an engine error is visible only as `allowed=False`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/agent_guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/auth/test_agent_access_by_identity.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#_has_agent_resource_policy",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#build_principal_context",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep the `covers_resource` loop and its early `return True`: it guarantees no agent loses the
  protection it has today, and it is the cheap path.
- Keep the probes as **deny** with one lower-priority allow. With allow probes an engine error would
  read as "not covered" and make the agent public.
- Do not replace the engine with `fnmatch` or a regular expression: the engine's dialect differs
  (`[^x]` negates, `[!x]` does not).
- Do not catch exceptions in the helper: `agent_access_allowed` already denies on them.
- Never log policy names, patterns or exception text.
- `agent_guard.py` is not `black`-clean on the base branch: format only the lines you add, never the whole file.

---

## Implementation Blueprint

### Steps (in order)
1. Add `Sequence` to the `typing` import and the `ResourcePolicy` import under `TYPE_CHECKING` — *why*:
   the annotation needs both, and navigator-auth must stay a lazy runtime import.
2. Insert the helper above `_has_agent_resource_policy` — *why*: it is its only caller.
3. Change the final return and extend the docstring — *why*: a policy the Python helper misses must
   still protect the agent.
4. Write the tests, then confirm the first two fail without step 3 — *why*: a test that passes on the
   old code does not prove the hole is closed.

### `packages/ai-parrot/src/parrot/auth/agent_guard.py` (MODIFY — imports)
```python
# occurrences: 1 (verified: grep -c 'from typing import TYPE_CHECKING, Optional' packages/ai-parrot/src/parrot/auth/agent_guard.py)
# REPLACE `from typing import TYPE_CHECKING, Optional` with:
from typing import TYPE_CHECKING, Optional, Sequence

# occurrences: 1 (verified: grep -c '^if TYPE_CHECKING:' packages/ai-parrot/src/parrot/auth/agent_guard.py)
# AFTER — insert below `if TYPE_CHECKING:`
    from navigator_auth.abac.policies.resource_policy import ResourcePolicy

```
**Why**: annotations are lazy in this module (`from __future__ import annotations`).

### `packages/ai-parrot/src/parrot/auth/agent_guard.py` (MODIFY — helper)
```python
# occurrences: 1 (verified: grep -c 'def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool:' packages/ai-parrot/src/parrot/auth/agent_guard.py)
# BEFORE — insert above `def _has_agent_resource_policy(evaluator: object, bot_name: str) -> bool:` (verified: agent_guard.py:179)
def _engine_covers_agent(policies: Sequence[ResourcePolicy], bot_name: str) -> bool:
    """Ask the policy engine whether any of ``policies`` applies to ``agent:<bot_name>``.

    ``ResourcePolicy.covers_resource`` does not implement the engine's pattern dialect (bracket
    classes, policies without resources), so the engine itself is asked. Every candidate becomes a
    deny probe for everyone, next to one lower-priority allow probe on ``agent:*``: access is
    allowed only when no candidate matched. Only resources count: subjects, conditions, effect,
    actions and tenant of each policy are ignored.

    Args:
        policies: Loaded policies, as returned by the evaluator's policy index.
        bot_name: Agent name, matched as resource ``agent:<bot_name>``.

    Returns:
        ``True`` when the engine applies at least one policy to the agent. An engine error is
        reported by ``check_access`` as not allowed, so it also counts as covered (fail closed).
    """
    from navigator_auth.abac.policies.abstract import PolicyEffect  # noqa: PLC0415
    from navigator_auth.abac.policies.environment import Environment  # noqa: PLC0415
    from navigator_auth.abac.policies.evaluator import PolicyEvaluator  # noqa: PLC0415
    from navigator_auth.abac.policies.resource_policy import ResourcePolicy  # noqa: PLC0415
    from navigator_auth.abac.policies.resources import ResourceType  # noqa: PLC0415

    from parrot.auth.permission import build_principal_context, to_eval_context  # noqa: PLC0415

    everyone = {"groups": ["*"]}
    probes = []
    for position, policy in enumerate(policies):
        patterns = policy._resource_patterns
        if patterns and all(
            isinstance(pattern.resource_type, ResourceType) and pattern.resource_type is not ResourceType.AGENT
            for pattern in patterns
        ):
            # Only other known resource types (tool:, kb:, ...): the engine never matches an agent.
            continue
        resources = [f"{getattr(p.resource_type, 'value', p.resource_type)}:{p.pattern}" for p in patterns]
        probes.append(
            ResourcePolicy(
                name=f"covers_{position}",
                effect=PolicyEffect.DENY,
                resources=resources,
                subjects=everyone,
                priority=1,
            )
        )
    if not probes:
        return False
    probes.append(ResourcePolicy(name="uncovered", effect=PolicyEffect.ALLOW, resources=["agent:*"], subjects=everyone))
    probe = PolicyEvaluator()
    probe.load_policies(probes)
    identity = build_principal_context("policy-coverage", channel="internal", tenant_id="internal")
    result = probe.check_access(
        ctx=to_eval_context(identity),
        resource_type=ResourceType.AGENT,
        resource_name=bot_name,
        action=PEER_ACTION,
        env=Environment(),
    )
    return not result.allowed
```
**Why this shape**: compared with the engine over 90,072 pattern/name pairs with no disagreement. The
skipped policies are those whose resources are all of another known type, which the engine never
matches to an agent; a policy with no resources must **not** be skipped, because the engine applies it
to everything.

### `packages/ai-parrot/src/parrot/auth/agent_guard.py` (MODIFY — detector)
```python
# occurrences: 1 (verified: grep -c 'if policy.covers_resource(ResourceType.AGENT, bot_name) or policy.covers_resource("\*", bot_name):' packages/ai-parrot/src/parrot/auth/agent_guard.py)
# The loop stays as it is; only the `return False` that follows it (agent_guard.py:213) changes:
        if policy.covers_resource(ResourceType.AGENT, bot_name) or policy.covers_resource("*", bot_name):
            return True
    return _engine_covers_agent(all_policies, bot_name)

# FILL IN: docstring of _has_agent_resource_policy — add two facts, bounded by AC2 and AC4:
#   (a) when `covers_resource` finds nothing the engine is asked, because the helper does not know
#       bracket patterns or policies without resources;
#   (b) the policy's actions are ignored on purpose: a policy limited to another action
#       (`agent:resolve`, `agent:configure`, `*`) still protects the agent, because treating it as
#       absent would make the agent public while the engine denies `agent:chat`.
```
**Why**: the previous answer "no policy" made the agent public without asking the engine.

### `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_policy_inspection_error_fails_closed' packages/ai-parrot/tests/auth/test_agent_access_by_identity.py)
# BEFORE — insert above `def test_policy_inspection_error_fails_closed(` (verified: test_agent_access_by_identity.py:232)
# FILL IN: the six tests of the Test Specification — bounded by AC1-AC3, AC5, AC6
```
**Why**: the file already holds the real-evaluator fixture (`_file_evaluator`) these tests need.

### FILL IN checklist
- [ ] `agent_guard.py::_has_agent_resource_policy` docstring — engine fallback and the any-action rule; bounded by AC2, AC4
- [ ] `test_agent_access_by_identity.py` — six tests; bounded by AC1–AC3, AC5, AC6

---

## Acceptance Criteria

- [ ] `agent:[h]r-agent`, `[h]r-agent` and `resources: []`, allowed for `hr_admin` only: role allowed, other caller denied, missing identity denied (spec AC1)
- [ ] Actions `*`, `agent:resolve`, `agent:configure` on the agent still deny a caller the policy does not admit (AC2)
- [ ] Every pair of the agreement table the engine matches is detected (AC3)
- [ ] The `covers_resource` loop is unchanged (AC4); agents no policy covers stay public (AC5)
- [ ] An engine error inside the coverage check denies, with no policy text in the log (AC6)
- [ ] Pre-existing tests pass unmodified
- [ ] `ruff check packages/ai-parrot/src/parrot/auth/agent_guard.py packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_agent_access_by_identity.py -q`
- `pytest packages/ai-parrot/tests/auth/test_agent_guard.py -q`
- `pytest packages/ai-parrot/tests/roost/test_peer_policy_directory.py -q`
- `pytest packages/ai-parrot/tests/roost/test_hosting.py -q`

---

## Test Specification

| Test | What it proves |
|---|---|
| `test_bracket_pattern_policy_is_enforced` | parametrized over `agent:[h]r-agent` and `[h]r-agent` for agent `hr-agent`: `hr_admin` allowed; a caller without the role and `None` denied |
| `test_policy_without_resources_is_enforced` | `resources: []`: the same three outcomes |
| `test_policy_protects_whatever_its_actions` | parametrized over `*`, `agent:resolve`, `agent:configure` on `agent:hr-agent`: a caller without the role is denied |
| `test_detector_agrees_with_engine` | for a table of at least 15 resource patterns (exact, `*`, `?`, `[ab]`, `[^x]`, `[!x]`, unqualified, `tool:`) and several names, `check_access` with an allow-everyone policy reporting a `matched_policy` implies `_has_agent_resource_policy(...) is True` |
| `test_unrelated_policies_keep_agent_public` | an evaluator with `tool:*`, `agent:other` and `agent:[x]y` leaves `hr` public, with and without identity |
| `test_engine_error_during_coverage_check_denies` | an evaluator holding only `agent:other`; `monkeypatch.setattr("navigator_auth.abac.policies.evaluator.evaluate_single", <raises RuntimeError("secret")>)`; access to `hr` is `False` and `secret` is not in this module's log records (`parrot.auth.agent_guard`) |

Use the real engine everywhere except the last test.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug auth-agent-guard-tech-debt --feature-id FEAT-1018`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/auth-agent-guard-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/auth-agent-guard-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6387 auth-agent-guard-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6387
- Feature: auth-agent-guard-tech-debt
- Implementation SHA: 2eec9020171ab144b3506620683b2f25f0b960a1
- Closed at (UTC): 2026-12-12T00:26:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 316.9s · Tokens: 2505904 in / 22524 out |
