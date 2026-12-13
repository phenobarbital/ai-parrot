# TASK-5815: Mount brain admin tools per request, only when PBAC allows — plus the deny policy

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

The brain administrator toolkit must be **mounted only when allowed** (spec §8 Q2): it is never
registered on the agent; on each request the agent HTTP handler asks PBAC whether the user may
execute the `brain_admin_*` tools; if so it registers the toolkit on the session-scoped
`ToolManager`, and in every other case — denied, PBAC not configured, an error, no
`brain_service` — it makes sure those tools are absent. The existing `_filter_tools_for_user`
(fail-OPEN) stays as a second check right after. This task implements that handler half of spec
**Module 6** and the policy rule in `policies/tools.yaml`.

**Policy finding (verified 2026-12-01 against navigator-auth 0.29.0 with the shipped
`policies/*.yaml`):** the spec's rule at priority 90 modelled on `deny_tool_configure_non_admin`
(`enforcing: false`) still lets the **`admin`** group through, because `allow_superuser_all`
(`policies/defaults.yaml:93`, priority 100, groups `superuser` + `admin`, `tool:*`) wins. With
`enforcing: true` at priority 90, `devops`, `engineering` and `admin` are denied and only
`superuser` is allowed, and unrelated tools are unaffected (`devops` still gets `jira_search`).
So the rule MUST be `enforcing: true` to satisfy the AC "denied to every group except superuser,
including groups that are allowed `tool:*`".

This task has no code dependency on the toolkit: the handler reaches it duck-typed through
`agent.brain_service.admin_toolkit()` and recognises its tools by the fixed `brain_admin_` prefix
(spec §3 M6), so its tests use a small fake toolkit with that prefix. The real toolkit is TASK-5814.

---

## Scope

- Add `AgentTalk._sync_brain_admin_tools(agent, tool_manager)` to `handlers/agent.py`, placed right
  after `_filter_tools_for_user`.
- Call it immediately before `await self._filter_tools_for_user(user_tool_manager)` (inside the
  same `isinstance(user_tool_manager, ToolManager)` guard).
- Add the `deny_brain_admin_non_superuser` rule to `policies/tools.yaml`.
- Write `packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py` (spec §4 M6 mount
  tests + the policy integration test).

**NOT in scope**:
- `BrainAdminToolkit` itself (TASK-5814).
- Any channel other than the AgentTalk HTTP handler — Telegram/Slack/etc. never mount these tools
  (spec §7, intended).
- Changing `_filter_tools_for_user` (it stays fail-open, untouched).
- User-defined bots (`is_user_bot` → `user_tool_manager is None` → nothing is mounted; correct).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_sync_brain_admin_tools` + call site |
| `policies/tools.yaml` | MODIFY | `deny_brain_admin_non_superuser` rule |
| `packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py` | CREATE | Mount + policy tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01).

### Verified Imports
```python
# Already imported in packages/ai-parrot-server/src/parrot/handlers/agent.py:
#   from navigator_auth.abac.policies.resources import ResourceType   # :29 (inside try; None when unavailable)
#   _PBAC_DECORATORS_AVAILABLE: bool                                   # :31 / :33
#   from ..tools.manager import ToolManager, get_toolkit_owner        # :43
# Test-side:
from parrot.tools.manager import ToolManager                          # tools/manager.py:293 — ToolManager(logger=None, debug=False, ...)
from parrot.tools.toolkit import AbstractToolkit                      # tools/toolkit.py:225 (fake toolkit in tests)
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader  # as tests/auth/test_pbac.py:53
from navigator_auth.abac.policies.resources import ResourceType       # as tests/auth/test_pbac.py:54
from navigator_auth.abac.context import EvalContext                   # as tests/auth/test_pbac.py:83
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(BaseView):
    async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:      # :237  (fail-open; leave untouched)
        guardian = self.request.app.get("security")                                    # :249  (None -> PBAC not configured)
        if hasattr(guardian, "filter_resources") and _PBAC_DECORATORS_AVAILABLE:       # :258
            filtered = await guardian.filter_resources(resources=tool_names, request=self.request,
                                                       resource_type=ResourceType.TOOL, action="tool:execute")  # :260-265
            filtered.denied  # iterable of denied names                                 # :286
    async def _filter_datasets_for_user(self, dataset_manager: Any) -> None:            # :298  <- insert the new method above this
    # call site in the POST handler:
        if user_tool_manager is not None and isinstance(user_tool_manager, ToolManager):  # :1613
            await self._filter_tools_for_user(user_tool_manager)                       # :1614 <- insert the sync call above

# packages/ai-parrot/src/parrot/tools/manager.py
    def register_toolkit(self, toolkit, **kwargs) -> List[AbstractTool]   # :1194 — keep-first: same class + same
                                                                         #   tool_prefix already registered -> returns those tools, no-op
    def list_tools(self) -> List[str]                                     # :1416
    def remove_tool(self, tool_name: str) -> None                         # :1451 (warns when missing)
    def _registered_toolkit_owners(self)                                  # derived from self._tools, so once every
                                                                         #   brain_admin_* tool is removed the toolkit can be registered again

# policies/tools.yaml
  - name: deny_tool_configure_non_admin    # :121 (priority 40 at :136, enforcing false) — insert the new rule after this block
  - name: devops_all_tools                 # :54  allows "tool:*" to devops/sre/infrastructure at priority 30
# policies/defaults.yaml
  - name: allow_superuser_all              # :93  allows "tool:*" to superuser AND admin at priority 100

# Test pattern for calling a handler method without aiohttp (packages/ai-parrot-server/tests/handlers/test_agenttalk_tenant_metadata.py:87-97):
#   handler = SimpleNamespace(request=SimpleNamespace(app={...}), logger=MagicMock())
#   await agent_module.AgentTalk.<method>(handler, ...)
```

### Does NOT Exist
- ~~`agent.brain_service` on every agent~~ — only agents using the FEAT-892 mixin with
  `enable_brain=True` have a non-`None` one; use `getattr(agent, "brain_service", None)`.
- ~~`ToolManager.unregister_toolkit`~~ / ~~`remove_toolkit`~~ — removal is per tool via `remove_tool`.
- ~~`filtered.allowed` being guaranteed~~ — only `.denied` is used by existing code (`agent.py:286`);
  decide from `.denied` alone.
- ~~a PolicyEvaluator fallback for this check~~ — when the Guardian lacks `filter_resources` (or
  `_PBAC_DECORATORS_AVAILABLE` is False), treat PBAC as not configured → tools absent (fail-closed).
- ~~importing the real admin toolkit in this task's tests~~ — use the local `_FakeBrainAdminToolkit`;
  TASK-5814's class may not exist in your sub-worktree (this task has no dependency on it).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "policies/tools.yaml", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_tools_for_user",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_toolkit",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.remove_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.list_tools"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Fail-closed, never raises.** Allowed only when ALL hold: `brain_service` present, Guardian
  present with `filter_resources`, `_PBAC_DECORATORS_AVAILABLE`, the toolkit yields ≥1 tool, and
  none of its tool names is in `filtered.denied`. Anything else — including any exception while
  checking — removes every tool whose name starts with `"brain_admin_"`.
- **Strip on register failure too**: if `register_toolkit` raises (e.g. a name collision), log an
  ERROR and remove every `brain_admin_*` tool, so a half-mounted toolkit never survives.
- **Idempotent**: mounting twice is a no-op (`register_toolkit` keep-first); revoking removes tools
  previously mounted on a CACHED session manager (session managers persist across requests).
- **Only the session-scoped manager is touched**, never the agent's own `ToolManager` (R9). The call
  is inside the existing `isinstance(user_tool_manager, ToolManager)` guard.
- **Policy rule must be `enforcing: true`** (see Context — verified finding).
- `self.logger` only; no `print`.

---

## Implementation Blueprint

### Steps (in order)
1. Insert `_sync_brain_admin_tools` above `_filter_datasets_for_user` — *why*: keeps the two PBAC
   tool helpers adjacent.
2. Insert the call above the `_filter_tools_for_user(user_tool_manager)` call — *why*: spec §3 M6
   ("called immediately before"; the existing filter remains a second check).
3. Add the policy rule — *why*: `devops_all_tools` and `allow_superuser_all` would otherwise allow it.
4. Write the tests; run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '    async def _filter_datasets_for_user(self, dataset_manager: Any) -> None:' packages/ai-parrot-server/src/parrot/handlers/agent.py)
# BEFORE — insert above `    async def _filter_datasets_for_user(self, dataset_manager: Any) -> None:` (verified: agent.py:298)
    async def _sync_brain_admin_tools(self, agent: Any, tool_manager: "ToolManager") -> None:
        """Mount the agent's BrainAdminToolkit on the session ToolManager only when PBAC allows it.

        Allowed  -> every brain_admin_* tool is registered (idempotent).
        Anything else (denied, no Guardian/PDP, no brain_service, any exception) -> every
        brain_admin_* tool is removed. Never raises.

        Args:
            agent: The resolved bot; its ``brain_service`` (FEAT-892 mixin) may be absent or None.
            tool_manager: Session-scoped ToolManager (never the agent's own manager).
        """
        prefix = "brain_admin_"
        allowed = False
        toolkit = None
        try:
            service = getattr(agent, "brain_service", None)
            guardian = self.request.app.get("security")
            if (
                service is not None
                and guardian is not None
                and hasattr(guardian, "filter_resources")
                and _PBAC_DECORATORS_AVAILABLE
            ):
                toolkit = service.admin_toolkit()
                names = [tool.name for tool in toolkit.get_tools_sync()]
                # FILL IN: filtered = await guardian.filter_resources(resources=names, request=self.request,
                #   resource_type=ResourceType.TOOL, action="tool:execute"); allowed = bool(names) and
                #   not (set(names) & set(filtered.denied or ())). — bounded by "Fail-closed" above.
        except Exception as exc:  # noqa: BLE001 - fail closed, never break the request
            self.logger.warning("Brain admin tool check failed (fail-closed): %s", exc)
            allowed = False
        # FILL IN: if allowed: tool_manager.register_toolkit(toolkit) inside try — on exception ERROR log
        #   and fall through to stripping. When not allowed (or registration failed): remove every name in
        #   tool_manager.list_tools() that startswith(prefix). Never raises. — bounded by "Strip on
        #   register failure too" and "Idempotent".

```
```python
# occurrences: 1 (verified: grep -cxF '            await self._filter_tools_for_user(user_tool_manager)' agent.py)
# BEFORE — insert above `            await self._filter_tools_for_user(user_tool_manager)` (verified: agent.py:1614)
            # FEAT-889: mount brain admin tools only when PBAC allows them (fail-closed).
            await self._sync_brain_admin_tools(agent, user_tool_manager)
```
**Why**: the variable `agent` is in scope at that point (`agent: AbstractBot = agent_or_response`,
`agent.py:1592`).

### `policies/tools.yaml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -cxF '    priority: 40' policies/tools.yaml)
# AFTER — insert below the `    enforcing: false` line that directly follows `    priority: 40`
#   (verified: tools.yaml:136-137), i.e. at the end of the deny_tool_configure_non_admin block:

  # -----------------------------------------------------------------------
  # FEAT-889: brain administrator tools are for superusers only.
  # Enforcing, because allow_superuser_all (defaults.yaml, priority 100) also
  # allows the admin group and devops_all_tools allows tool:* at priority 30.
  # -----------------------------------------------------------------------
  - name: deny_brain_admin_non_superuser
    effect: deny
    description: >
      Brain administrator tools (bulk inspection of an agent's brain and
      triggering dream cycles) are restricted to the superuser group.
    resources:
      - "tool:brain_admin_*"
    actions:
      - "tool:execute"
      - "tool:list"
      - "tool:configure"
    subjects:
      groups:
        - "*"
      exclude_groups:
        - superuser
    priority: 90
    enforcing: true
```

### `packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py` (CREATE)
```python
"""FEAT-889 M6 — brain admin tools mounted per request only when PBAC allows; shipped policy."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit

agent_module = pytest.importorskip("parrot.handlers.agent")
_REPO_ROOT = Path(__file__).resolve().parents[4]
_AGENT_SRC = _REPO_ROOT / "packages" / "ai-parrot-server" / "src" / "parrot" / "handlers" / "agent.py"


class _FakeBrainAdminToolkit(AbstractToolkit):
    """Stand-in with the real prefix (the real toolkit is TASK-5814)."""

    tool_prefix = "brain_admin"

    async def search(self, query: str) -> str:
        """Search the brain."""
        return ""

    async def cycle_status(self) -> dict:
        """Cycle status."""
        return {}


# FILL IN: helpers — _Guardian(denied: list[str] | None, raises: bool = False) with
#   async filter_resources(**kw) -> SimpleNamespace(denied=...); _handler(guardian) ->
#   SimpleNamespace(request=SimpleNamespace(app={"security": guardian} if guardian else {}),
#   logger=MagicMock()); _agent(toolkit | None) -> SimpleNamespace(brain_service=
#   SimpleNamespace(admin_toolkit=lambda: toolkit) if toolkit else None); call via
#   await agent_module.AgentTalk._sync_brain_admin_tools(handler, agent, manager).


async def test_mount_only_when_allowed() -> None:
    """Allowed user: tools registered; denied user: absent."""
    # FILL IN


async def test_mount_fails_closed() -> None:
    """No Guardian, no brain_service, or a raising Guardian: tools absent, no exception."""
    # FILL IN: pre-mount the tools first so "absent" proves removal, not just non-addition.


async def test_mount_revokes_cached_session() -> None:
    """Tools mounted on a cached session manager are removed once the user is no longer allowed."""
    # FILL IN: same ToolManager across two calls (allowed, then denied); also a third allowed call re-mounts.


def test_sync_runs_before_filter() -> None:
    """The sync call sits immediately before the PBAC tool filter in the POST handler."""
    # FILL IN: in _AGENT_SRC text, "await self._sync_brain_admin_tools(agent, user_tool_manager)"
    #   appears and its index < the index of "await self._filter_tools_for_user(user_tool_manager)".


def test_brain_admin_policy_superuser_only() -> None:
    """With the shipped policies loaded, tool:brain_admin_search is denied to devops/admin and allowed to superuser."""
    # FILL IN: pytest.importorskip("navigator_auth.abac.policies.evaluator"); evaluator = PolicyEvaluator();
    #   evaluator.load_policies(PolicyLoader.load_from_directory(_REPO_ROOT / "policies")); build EvalContext
    #   like tests/auth/test_pbac.py::_make_ctx (EvalContext.__new__ + store with userinfo groups);
    #   check_access(ctx, ResourceType.TOOL, "brain_admin_search", "tool:execute").allowed is False for
    #   ["devops"], ["admin"], ["engineering"] and True for ["superuser"]; and devops + "jira_search" stays True.
```

### FILL IN checklist
- [ ] `agent.py::_sync_brain_admin_tools` — PBAC check + register/strip; bounded by Key Constraints
- [ ] `agent.py` call site (two lines, as given)
- [ ] `policies/tools.yaml` rule (as given)
- [ ] `test_brain_admin_mount.py` — helpers + five tests

---

## Acceptance Criteria

- [ ] `brain_admin_*` tools are present on a session `ToolManager` only for a user PBAC allows; they
      are absent when PBAC is not configured, when the check raises, and after the user stops being
      allowed (spec §5).
- [ ] Under the shipped policies, `tool:brain_admin_*` is denied to every group except `superuser`,
      including groups that are allowed `tool:*` (`devops`, `admin`) (spec §5).
- [ ] The agent's own `ToolManager` is never modified.
- [ ] `_filter_tools_for_user` is unchanged and still runs right after.
- [ ] `ruff check` passes on the changed Python files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_brain_admin_mount.py -q`

---

## Test Specification

See the `test_brain_admin_mount.py` block. Run with
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` (spec Worktree Strategy). The
policy test loads the repository's real `policies/` directory (`parents[4]` of the test file is the
repo/worktree root).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 Exposure, §3 Module 6, §8 Q1/Q2)
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** before coding
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5815 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: AgentTalk._sync_brain_admin_tools (fail-closed) and the enforcing deny_brain_admin_non_superuser policy added; merge-tier validation green; no review fixes. Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 236s · Tokens: n/a

**Deviations from spec**: none
