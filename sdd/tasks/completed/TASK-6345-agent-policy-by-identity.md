# TASK-6345: Agent policy by identity (no HTTP request)

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2 "Reglas de autorización" — *llave del destino*: the PBAC policy of the destination agent is
evaluated with the **user's** identity both when searching the directory and when serving. Today
`enforce_agent_access` (auth/agent_guard.py:172) only runs with an HTTP request and fails open
otherwise, so over Roost a restricted agent (the Workday case) would be visible to anyone.

This task implements spec §3 **Module 1**: a request-less evaluation helper, a registry record of
which agents have a policy, and an opt-in policy filter on `AgentRegistry.find_capability`.
Every later task (hosting, PeerToolkit) builds on these three symbols.

---

## Scope

**Ladder**: R7 · reuses `to_eval_context` (auth/permission.py:240), `PolicyEvaluator.check_access` (navigator-auth), `AgentRegistry.find_capability` (registry/registry.py:1676) · est. ~70 LOC

- Add `PEER_ACTION = "agent:chat"` and `agent_access_allowed(...)` to `parrot/auth/agent_guard.py`.
- Add `AgentRegistry._agents_with_policy` and `AgentRegistry.has_agent_policy(name)`; record the
  agent name right after **each** successful `self._evaluator.load_policies(policies)` (two sites).
- Add keyword-only `viewer` and `enforce_agent_policy` to `AgentRegistry.find_capability`; when
  `enforce_agent_policy` is true, drop matches whose agent fails `agent_access_allowed` **before**
  `rank(...)[:limit]`.
- Write `tests/auth/test_agent_access_by_identity.py` and `tests/roost/test_peer_policy_directory.py`.

**NOT in scope**:
- `enforce_agent_access` and every HTTP handler — unchanged (spec Non-Goals: HTTP PBAC incl. fail-open).
- Policies loaded into the PDP from policy files (spec §7 Known Shortcut M1) — not recorded.
- Codec, endpoint, hosting, `PeerToolkit` (TASK-6346 … TASK-6350).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | `PEER_ACTION`, `agent_access_allowed` |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `has_agent_policy`, policy record, `find_capability(viewer=, enforce_agent_policy=)` |
| `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` | CREATE | unit tests for `agent_access_allowed` |
| `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` | CREATE | `has_agent_policy` + filtered `find_capability` |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11).

### Verified Imports
```python
from parrot.auth.permission import PermissionContext, UserSession, build_principal_context, to_eval_context
#   auth/permission.py:88 (PermissionContext), :22 (UserSession), :176, :240
from parrot.registry import AgentRegistry                      # registry/__init__.py:2
from parrot.registry.registry import AgentRegistry, BotConfig  # used by tests/registry/test_register_db_bot_policies.py:14
from parrot.roost import RoostAgentConfig                      # used by tests/roost/test_gate_ls3_directory_lookup.py:7
from parrot.roost.directory import InterAgentGrant, Locality   # roost/directory.py:13,22
from parrot.bots.abstract import AbstractBot                   # used by test_gate_ls3_directory_lookup.py:5
# Lazy, inside the function body only (pattern of auth/agent_guard.py:216-217):
from navigator_auth.abac.policies.resources import ResourceType
from navigator_auth.abac.policies.environment import Environment
# Real PDP for tests (used by tests/registry/test_register_db_bot_policies.py:17):
from navigator_auth.abac.policies.evaluator import PolicyEvaluator
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/auth/agent_guard.py
from typing import Optional                                    # line 17 (only typing import)
logger = logging.getLogger("parrot.auth.agent_guard")          # line 24
async def enforce_agent_access(evaluator: object | None, bot_name: str,
                               request: Optional[web.Request]) -> None:   # line 172
    # call shape to mirror (lines 232-238):
    # result = evaluator.check_access(ctx=eval_ctx, resource_type=ResourceType.AGENT,
    #                                 resource_name=bot_name, action="agent:resolve", env=env)
    # result.allowed

# packages/ai-parrot/src/parrot/auth/permission.py
def to_eval_context(context: "PermissionContext") -> "EvalContext": ...   # line 240; raises ImportError w/o navigator-auth
def build_principal_context(principal: str, *, channel: str, tenant_id: Optional[str] = None,
                            roles: Optional[frozenset[str]] = None) -> "PermissionContext": ...  # line 176
# PermissionContext.session.user_id / .tenant_id / .roles / .metadata

# packages/ai-parrot/src/parrot/registry/registry.py
from typing import TYPE_CHECKING, Dict, Iterable, List, ...    # line 16
if TYPE_CHECKING:                                              # line 18
    from .capabilities.registry import CapabilityRegistry      # line 19
class AgentRegistry:
    self._evaluator: Any = None                                # line 388 (in __init__)
    @property
    def evaluator(self) -> Any: ...                            # line 424
    def _collect_and_register_policies(self, name: str, factory: type,
                                       bot_config: Optional["BotConfig"]) -> None: ...  # line 457
        # returns early when self._evaluator is None; load_policies at line 534 inside try/except
    def register_db_bot_policies(self, name: str, permissions: "dict | list | None") -> int: ...  # line 546
        # load_policies at line 593 inside try; `except Exception` logs and returns 0
    def register(self, name, factory, ..., roost=...)          # line 616 (tests: registry.register("hr", Bot, roost=RoostAgentConfig(...)))
    def find_capability(self, query: str, *, caller: Optional[str] = None, limit: int = 5,
                        include_remote: bool = True) -> List[CapabilityMatch]: ...  # line 1676
        # `include_remote: bool = True,` line 1682; `if not include_remote:` line 1730;
        # `return rank(matches)[:limit]` line 1732
```

### Does NOT Exist
- ~~`parrot.auth.agent_guard.agent_access_allowed`~~, ~~`PEER_ACTION`~~ — created by this task.
- ~~`AgentRegistry.has_agent_policy`~~, ~~`AgentRegistry._agents_with_policy`~~ — created by this task.
- ~~`find_capability(viewer=..., enforce_agent_policy=...)`~~ — added by this task.
- ~~a public navigator-auth "policies for resource" lookup~~ — none is used (spec §7 Known Shortcuts).
- ~~`EvalContext.from_userinfo`~~ — does not exist (see the HACK note in `to_eval_context`).
- ~~`AgentRegistry.evaluator` setter~~ — the property is read-only; tests set `registry._evaluator`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/agent_guard.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/registry/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/auth/test_agent_access_by_identity.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/roost/test_peer_policy_directory.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/agent_guard.py#enforce_agent_access",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#to_eval_context",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#build_principal_context",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.find_capability",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry._collect_and_register_policies",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.register_db_bot_policies"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Lazy navigator-auth import and its `ImportError` handling: `auth/agent_guard.py:214-219` — but
  here an `ImportError` **denies** when the agent has a policy (spec §7 Patterns).
- Real-PDP test flow: `tests/registry/test_register_db_bot_policies.py:34-75`.

### Key Constraints
- `agent_access_allowed` never raises (AC 5). It is synchronous: `check_access` is synchronous.
- Decision table (spec §2, user decisions 2026-12-11):
  `has_policy=False` → allow (even with evaluator/context `None`); `has_policy=True` → deny on missing
  evaluator, missing context, missing navigator-auth or any exception; else `result.allowed`.
- The WARNING on denial carries bot name and user id only — never the matched policy or reason
  (spec §7 "Existence leak").
- `find_capability` with `enforce_agent_policy=False` must behave exactly as today (AC 13).
- Lazy-import `agent_access_allowed` inside `find_capability` (registry.py already lazy-imports
  `parrot.auth.agent_guard` at registry.py:579) to avoid an import cycle.

### References in Codebase
- `packages/ai-parrot/src/parrot/auth/agent_guard.py:172-260` — HTTP-scoped guard to mirror.
- `packages/ai-parrot/tests/roost/test_gate_ls3_directory_lookup.py:12-40` — registering agents with a Roost advert.

---

## Implementation Blueprint

### Steps (in order)
1. Change `from typing import Optional` to `from typing import TYPE_CHECKING, Optional` in
   `agent_guard.py` and add a `TYPE_CHECKING` import of `PermissionContext` — *why*: ruff F821 checks
   string annotations.
2. Insert `PEER_ACTION` + `agent_access_allowed` immediately above `async def enforce_agent_access(` —
   *why*: keeps both agent guards together; `enforce_agent_access` itself is not touched.
3. In `registry.py` add `self._agents_with_policy: set[str] = set()` below `self._evaluator: Any = None` —
   *why*: one in-memory record per registry instance.
4. Add `self._agents_with_policy.add(name)` directly after **each** `self._evaluator.load_policies(policies)`
   (inside the `try`) — *why*: a failed load must not mark the agent (test `test_has_agent_policy_recorded_on_registration`).
5. Add `has_agent_policy` right above `def _collect_and_register_policies(` — *why*: next to the code that feeds it.
6. Extend `find_capability`'s signature and insert the policy filter between the `include_remote`
   filter and `return rank(matches)[:limit]` — *why*: a denied agent must not consume a result slot (AC 3).
7. Write both test files; run the Validation Commands.

### `packages/ai-parrot/src/parrot/auth/agent_guard.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from typing import Optional' agent_guard.py)
# REPLACE line 17 `from typing import Optional` WITH:
from typing import TYPE_CHECKING, Optional

# AFTER — insert below `from parrot.auth.models import PolicyRuleConfig` (verified: agent_guard.py:22, the
# last top-level import):
if TYPE_CHECKING:
    from parrot.auth.permission import PermissionContext
```
```python
# occurrences: 1 (verified: grep -c 'async def enforce_agent_access(' agent_guard.py)
# BEFORE — insert above `async def enforce_agent_access(` (verified: agent_guard.py:172)
PEER_ACTION = "agent:chat"
"""PBAC action evaluated for peer consultation — the action the HTTP chat routes evaluate."""


def agent_access_allowed(
    evaluator: object | None,
    bot_name: str,
    context: "PermissionContext | None",
    *,
    has_policy: bool,
    action: str = PEER_ACTION,
) -> bool:
    """Whether ``context`` may consult agent ``bot_name``, without an HTTP request. Never raises.

    Args:
        evaluator: Shared ``PolicyEvaluator`` (``AgentRegistry.evaluator``) or ``None``.
        bot_name: Agent name, evaluated as resource ``agent:<bot_name>``.
        context: Identity of the user the consultation acts for, or ``None``.
        has_policy: Whether policy rules are registered for this agent.
        action: PBAC action to evaluate.

    Returns:
        ``True`` for an agent without a registered policy. With a policy: ``False`` when the
        evaluator or the context is missing, navigator-auth is absent or evaluation raises;
        otherwise the evaluator's ``allowed``.
    """
    if not has_policy:
        return True
    if evaluator is None or context is None:
        return False
    try:
        from navigator_auth.abac.policies.resources import ResourceType  # noqa: PLC0415
        from navigator_auth.abac.policies.environment import Environment  # noqa: PLC0415

        from parrot.auth.permission import to_eval_context  # noqa: PLC0415
    except ImportError:
        return False
    try:
        # FILL IN: eval_ctx = to_eval_context(context); result = evaluator.check_access(ctx=eval_ctx,
        #   resource_type=ResourceType.AGENT, resource_name=bot_name, action=action, env=Environment());
        #   allowed = bool(result.allowed) — bounded by the call shape at agent_guard.py:232-238
        raise NotImplementedError
    except Exception:  # noqa: BLE001 — fail closed when the agent has a policy (spec §2, AC 5)
        logger.warning("PBAC PEER DENY: bot=%s (policy evaluation failed)", bot_name)
        return False
    # FILL IN: on a denial log WARNING "PBAC PEER DENY: bot=%s user=%s" with bot_name and
    #   context.session.user_id only (never policy name or reason); return allowed
```
**Why this shape**: the decision table is fixed by the user decisions in spec §2; the `except` must
wrap both the context build and the call, because either can raise.

### `packages/ai-parrot/src/parrot/registry/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if TYPE_CHECKING:' — line 18)
# AFTER — insert below `    from .capabilities.registry import CapabilityRegistry` (line 19)
    from parrot.auth.permission import PermissionContext

# occurrences: 1 (verified: grep -c 'self._evaluator: Any = None' — line 388)
# AFTER — insert below `self._evaluator: Any = None`
        self._agents_with_policy: set[str] = set()

# occurrences: 2 — disambiguate (verified: grep -c 'self._evaluator.load_policies(policies)' → 534, 593)
# Site 1 (line 534) — the one followed by `self.logger.info(` /
#   `"AgentRegistry: registered %d policy rule(s) for agent '%s'",`
# Site 2 (line 593) — the one followed by `except Exception as exc:  # pylint: disable=broad-except` /
#   `"AgentRegistry: failed to register DB policies for %s: %s",`
# AT BOTH SITES — insert directly below the load line, same indentation (inside the `try`):
            self._agents_with_policy.add(name)

# occurrences: 1 (verified: grep -c '    def _collect_and_register_policies(' — line 457)
# BEFORE — insert above `    def _collect_and_register_policies(`
    def has_agent_policy(self, name: str) -> bool:
        """Whether policy rules were loaded into the PDP for agent ``name`` by this registry.

        Recorded by ``_collect_and_register_policies`` and ``register_db_bot_policies`` after
        ``load_policies`` succeeds. Policies loaded from policy files are not recorded (spec §7).
        """
        return name in self._agents_with_policy
```
```python
# occurrences: 1 (verified: grep -c 'include_remote: bool = True,' — line 1682)
# AFTER — insert below `include_remote: bool = True,` inside `def find_capability(`
        viewer: "PermissionContext | None" = None,
        enforce_agent_policy: bool = False,
# FILL IN: document both new args in the find_capability docstring Args section.

# occurrences: 1 (verified: grep -c 'return rank(matches)\[:limit\]' — line 1732)
# BEFORE — insert above `        return rank(matches)[:limit]` (after the `if not include_remote:` block, line 1730)
        if enforce_agent_policy:
            from parrot.auth.agent_guard import agent_access_allowed  # noqa: PLC0415

            # FILL IN: evaluate agent_access_allowed(self._evaluator, name, viewer,
            #   has_policy=self.has_agent_policy(name)) ONCE per distinct match.agent_name (dict cache),
            #   keep only matches of allowed agents — bounded by AC 3/AC 4 (filter before rank/limit)
```
**Why**: the record lives where the load succeeds; the filter sits before `rank(...)[:limit]` so a
hidden agent never takes a slot; defaults keep today's behaviour (AC 13).

### `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` (CREATE)
```python
"""agent_access_allowed — PBAC by identity without an HTTP request (FEAT-1009 M1)."""
from __future__ import annotations

from typing import Any

import pytest

from parrot.auth.agent_guard import PEER_ACTION, agent_access_allowed
from parrot.auth.permission import build_principal_context


class _Result:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed


class FakeEvaluator:
    """Records check_access calls; returns a fixed decision or raises."""

    def __init__(self, allowed: bool = True, error: Exception | None = None) -> None:
        self.allowed, self.error, self.calls = allowed, error, []

    def check_access(self, **kwargs: Any) -> _Result:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return _Result(self.allowed)


@pytest.fixture
def ctx():
    return build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))


def test_no_policy_is_allowed() -> None:
    assert agent_access_allowed(None, "hr", None, has_policy=False) is True


def test_policy_denies_without_identity_or_evaluator(ctx) -> None:
    # FILL IN: context=None with FakeEvaluator() -> False; evaluator=None with ctx -> False
    raise NotImplementedError


def test_policy_denies_when_evaluator_raises(ctx) -> None:
    # FILL IN: FakeEvaluator(error=RuntimeError("boom")) -> False, no exception escapes
    raise NotImplementedError


def test_policy_follows_evaluator_result(ctx) -> None:
    # FILL IN: allowed True/False follows FakeEvaluator; calls[0]["action"] == PEER_ACTION == "agent:chat";
    #   calls[0]["resource_name"] == "hr"
    raise NotImplementedError
```
**Why**: one test per row of the decision table (spec §4 M1 rows).

### `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` (CREATE)
```python
"""has_agent_policy and policy-filtered find_capability (FEAT-1009 M1)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from parrot.auth.permission import build_principal_context
from parrot.bots.abstract import AbstractBot
from parrot.registry import AgentRegistry
from parrot.roost import RoostAgentConfig

RULES = {"permissions": [{"action": "agent:chat", "roles": ["hr_admin"]}]}


class _DummyBot(AbstractBot):
    """Registration-only bot."""


def _registry(tmp_path: Path) -> AgentRegistry:
    registry = AgentRegistry(agents_dir=tmp_path / "agents")
    for name in ("workday-agent", "hr-public"):
        registry.register(name, _DummyBot, roost=RoostAgentConfig(capabilities=[f"hr.{name}"], keywords=["hr"]))
    return registry


def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:
    # FILL IN: registry._evaluator = MagicMock(); register_db_bot_policies("workday-agent", RULES) records it;
    #   _collect_and_register_policies(...) records another name (class with policy_rules); a load_policies
    #   raising (side_effect=RuntimeError) does NOT record — bounded by spec §4 M1 row
    raise NotImplementedError


def test_find_capability_hides_denied_agent(tmp_path: Path) -> None:
    # FILL IN: evaluator whose check_access denies "workday-agent" for a viewer without hr_admin;
    #   find_capability("hr", limit=1, viewer=..., enforce_agent_policy=True) returns hr-public, proving
    #   the denied agent did not consume the single slot
    raise NotImplementedError


def test_find_capability_unchanged_without_flag(tmp_path: Path) -> None:
    # FILL IN: same registry; find_capability("hr") with and without viewer (flag False) equals today's
    #   result (both agents); the evaluator is never called
    raise NotImplementedError
```

### FILL IN checklist
- [ ] `agent_guard.py::agent_access_allowed` — evaluation body + denial log; bounded by AC 5 and the call shape at agent_guard.py:232-238
- [ ] `agent_guard.py` — TYPE_CHECKING block below line 22 (verified last top-level import)
- [ ] `registry.py::find_capability` — docstring args + per-agent cached filter; bounded by AC 3/AC 4/AC 13
- [ ] test bodies in both test files; bounded by spec §4 M1 rows

---

## Acceptance Criteria

- [ ] AC 4 — an agent with no registered policy stays allowed (`has_policy=False`).
- [ ] AC 5 — with a registered policy, missing identity, missing evaluator or evaluator error denies.
- [ ] AC 3 (directory half) — a denied agent is absent from `find_capability(..., enforce_agent_policy=True)` and does not consume `limit`.
- [ ] AC 13 — `enforce_agent_policy=False` returns today's result; `enforce_agent_access` unchanged.
- [ ] `ruff check packages/ai-parrot/src/parrot/auth/agent_guard.py packages/ai-parrot/src/parrot/registry/registry.py` is clean.
- [ ] All Validation Commands pass.
- [ ] Regression suites outside the spec's Validation Contract also pass (run as one command): pytest packages/ai-parrot/tests/registry/test_register_db_bot_policies.py -q

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_agent_access_by_identity.py -q`
- `pytest packages/ai-parrot/tests/roost/test_peer_policy_directory.py -q`
- `pytest packages/ai-parrot/tests/auth/test_agent_guard.py -q`
- `pytest packages/ai-parrot/tests/roost/test_directory.py -q`
- `pytest packages/ai-parrot/tests/roost/test_gate_ls3_directory_lookup.py -q`

---

## Test Specification

See the two CREATE blocks above: `test_no_policy_is_allowed`,
`test_policy_denies_without_identity_or_evaluator`, `test_policy_denies_when_evaluator_raises`,
`test_policy_follows_evaluator_result`, `test_has_agent_policy_recorded_on_registration`,
`test_find_capability_hides_denied_agent`, `test_find_capability_unchanged_without_flag`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug roost-governed-peer-consultation --feature-id FEAT-1009`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/roost-governed-peer-consultation.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/roost-governed-peer-consultation.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6345 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6345
- Feature: roost-governed-peer-consultation
- Implementation SHA: c3b38a755f91e5f982019d457d2038d7672251f8
- Closed at (UTC): 2026-12-11T16:12:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 204.7s · Tokens: 1061383/8098 |
