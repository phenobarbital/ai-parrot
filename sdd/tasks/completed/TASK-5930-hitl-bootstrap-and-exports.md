# TASK-5930: `setup_hitl_policy` bootstrap helper and `parrot.human` lazy exports

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5928, TASK-5929
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 and Module 8 (one task: M8 is a dozen dict entries that export the M7 function, so splitting them
would only add a serial edge). Today the agent wires everything inline in `configure()` (`agents/expense_approval.py`,
~100 lines: Teams channel setup, `set_action(NOTIFY, ...)`, `register_policy`, tool injection). `setup_hitl_policy`
does it in one call, resolving the manager **once** and binding every tool to that exact instance (AC19, AC34). The
lazy exports make the new public names importable from `parrot.human` without eager imports.

---

## Scope

**Ladder**: M7 R7 · reuses `setup_teams_hitl` (verified: integrations `channels/teams.py:713`), `get_default_human_manager` (verified: `human/__init__.py:99`) · est. ~75 LOC; M8 R6 · reuses `_LAZY_EXPORTS` (verified: `human/__init__.py:24`) · est. ~12 LOC

- Create `parrot/human/bootstrap.py` with `setup_hitl_policy` exactly as the spec §3 M7 skeleton (4 steps).
- Add seven `_LAZY_EXPORTS` entries, the matching `TYPE_CHECKING` imports and `__all__` names in `parrot/human/__init__.py`.
- Tests in `tests/human/test_hitl_bootstrap.py`, including the integration test `test_custom_manager_bootstrap_to_tool`.

**NOT in scope**: changing `set_default_human_manager` / the global default (the helper never replaces it); the agent
(TASK-5931); any change to `setup_teams_hitl`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/bootstrap.py` | CREATE | `setup_hitl_policy` |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | lazy exports, `TYPE_CHECKING` imports, `__all__` |
| `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` | CREATE | M7 unit tests + custom-manager integration test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.human import get_default_human_manager, set_default_human_manager   # verified: human/__init__.py:99, :93
from parrot.human.models import EscalationActionType, EscalationPolicy, EscalationTier  # verified: models.py:270, :325, :278
from parrot.human.manager import HumanInteractionManager       # verified: manager.py:51
from parrot.core.exceptions import HumanInteractionInterrupt   # verified: core/exceptions.py:12
# lazily, inside the function only (integrations package, optional):
from parrot.human.channels.teams import TeamsHitlConfig, setup_teams_hitl   # verified: teams.py:635, :713
# created by earlier tasks of this feature — must exist before this task starts:
from parrot.human.approval import HumanApprovalTool            # TASK-5929
from parrot.human.actions.notify import NotifyConfig           # TASK-5922
from parrot.human.events import HitlTierEvent, TierCallback    # TASK-5920
# HumanInteractionManager.register_policy(policy, *, notify: Optional[NotifyConfig] = None)   # TASK-5924
# EscalationTier.interact / EscalationTier.notify / EscalationPolicy.build                     # TASK-5921
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py
self.channels: Dict[str, HumanChannel]                         # line 80
def register_channel(self, name: str, channel: HumanChannel) -> None   # line 266
async def startup(self) -> None                                # line 270 — registers response/cancel handlers on every channel

# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
class TeamsHitlConfig(BaseModel):                              # line 635
    app_id: str = Field(default_factory=lambda: navconfig.get("MSTEAMS_HITL_APP_ID", ""))   # line 669
async def setup_teams_hitl(app: Any, manager: Any, config: TeamsHitlConfig, channel_name: str = "teams") -> "TeamsHumanChannel"  # line 713
    # registers the channel itself (manager.register_channel(channel_name, channel), ~line 789); caller then awaits manager.startup()

# packages/ai-parrot/src/parrot/human/__init__.py
_LAZY_EXPORTS: dict[str, str] = {                              # line 24
    "HumanTool": ".tool",                                      # line 40 (anchor, occurrences: 1)
if TYPE_CHECKING:
    from .tool import HumanTool                                # line 80 (anchor, occurrences: 1)
__all__ = [ ... "HumanDecisionNode",                           # line 129 (anchor `    "HumanDecisionNode",` + newline + `]`)

# tests/human/conftest.py (TASK-5924): FakeHumanChannel, InMemoryRedis, tier_events, hitl_manager (channel "fake")
# Reference wiring being replaced: agents/expense_approval.py configure() — Teams branch:
#   cfg = TeamsHitlConfig(); if target_app is not None and getattr(cfg, "app_id", None):
#       await setup_teams_hitl(target_app, manager, cfg, "teams"); await manager.startup()
#   except ImportError -> warning; except Exception -> error(exc_info=True)
```

### Does NOT Exist
- ~~`parrot.human.bootstrap`~~ — created here
- ~~a manager argument on `setup_teams_hitl` that defaults~~ — it requires the manager explicitly
- ~~`HumanInteractionManager.has_channel()`~~ — check `name in manager.channels`
- ~~any export of `NotifyConfig` from `parrot.human`~~ — not in the spec M8 list; import it from `parrot.human.actions.notify`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/bootstrap.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/human/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_hitl_bootstrap.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/__init__.py#get_default_human_manager",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.register_channel",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.startup",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.register_policy",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHitlConfig",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#setup_teams_hitl"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **One manager (AC19, AC34)**: `resolved = manager if manager is not None else get_default_human_manager()`. Use
  `resolved` for the Teams check/setup, `register_policy` and every `bind_policy(policy, manager=resolved)`. Never call
  `set_default_human_manager`.
- **No manager**: one `logger.warning`, return `False`; do **not** call `bind_policy` (fresh tools stay unbound, an
  existing binding is untouched).
- **Teams (AC20)**: only when some tier has `channel_type == "teams"` and `"teams" not in resolved.channels`. Import
  inside a `try`; `ImportError` ⇒ warning; missing `app` or empty `app_id` ⇒ warning; any other exception ⇒
  `logger.error(..., exc_info=True)`. None of these aborts: steps 3 and 4 still run.
- **Idempotent**: a second identical call finds `"teams"` registered, re-registers the same policy (dict overwrite) and
  rebinds the same manager.
- Module logger: `logger = logging.getLogger(__name__)` (a module function has no `self.logger`).
- `bootstrap.py` imports `parrot.human.channels.teams` only inside the function (AC16 spirit: core never needs integrations).

---

## Implementation Blueprint

### Steps (in order)
1. Create `bootstrap.py` — *why*: AC19/AC20.
2. Add the lazy exports — *why*: `from parrot.human import HumanApprovalTool, setup_hitl_policy, EscalationPolicy, ...`.
3. Write the tests — *why*: spec §4 rows for M7 and the integration test.

### `packages/ai-parrot/src/parrot/human/bootstrap.py` (CREATE)
```python
"""One-call wiring of a HITL escalation policy: channel, notify config, policy and tools."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Optional, Sequence

from .models import EscalationPolicy

if TYPE_CHECKING:
    from .actions.notify import NotifyConfig
    from .approval import HumanApprovalTool

logger = logging.getLogger(__name__)


async def setup_hitl_policy(
    policy: EscalationPolicy,
    *,
    app: Any = None,
    manager: Any = None,
    notify: Optional["NotifyConfig"] = None,
    tools: Sequence["HumanApprovalTool"] = (),
) -> bool:
    """Wire ``policy`` on ``manager`` (default: ``get_default_human_manager()``).

    1. Resolve the supplied manager, or the default only when the argument is ``None``. No manager ⇒
       warning, ``False``; fresh tools stay unbound and an existing binding is not changed.
    2. When a tier uses ``channel_type == "teams"`` and ``"teams"`` is not registered on that manager,
       set up the Teams HITL channel (best effort; failures are logged and do not abort).
    3. ``manager.register_policy(policy, notify=notify)``.
    4. ``tool.bind_policy(policy, manager=manager)`` for each tool.

    Args:
        policy: The escalation policy to register.
        app: The aiohttp application, needed only to register the Teams webhook.
        manager: The manager to wire; ``None`` resolves the process-wide default once.
        notify: Per-policy async-notify configuration for NOTIFY tiers.
        tools: Approval tools to bind to ``policy`` and the resolved manager.

    Returns:
        ``True`` when the policy was registered and the tools bound, ``False`` without a manager.
    """
    if manager is None:
        from . import get_default_human_manager

        manager = get_default_human_manager()
    if manager is None:
        logger.warning(
            "setup_hitl_policy: no HumanInteractionManager available; policy %s not registered.",
            policy.policy_id,
        )
        return False

    needs_teams = any(t.channel_type == "teams" for t in policy.tiers)
    if needs_teams and "teams" not in getattr(manager, "channels", {}):
        await _setup_teams(app, manager)

    manager.register_policy(policy, notify=notify)
    for tool in tools:
        tool.bind_policy(policy, manager=manager)
    logger.info(
        "setup_hitl_policy: policy %s registered (%d tiers, %d tools).",
        policy.policy_id, len(policy.tiers), len(tools),
    )
    return True


async def _setup_teams(app: Any, manager: Any) -> None:
    """Register the Teams HITL channel on ``manager``; log and return on any failure."""
    # FILL IN: try: from .channels.teams import TeamsHitlConfig, setup_teams_hitl; cfg = TeamsHitlConfig();
    #   app is None or not cfg.app_id ⇒ logger.warning (Teams tiers disabled) and return;
    #   else await setup_teams_hitl(app, manager, cfg, "teams"); await manager.startup(); logger.info.
    #   except ImportError ⇒ logger.warning; except Exception ⇒ logger.error(..., exc_info=True)
    #   — bounded by AC20 and the reference wiring in the Codebase Contract
```
**Why this shape**: the four steps and their order are the spec §3 M7 skeleton; the private `_setup_teams` keeps the
public function short and is not a public symbol (AC29).

### `packages/ai-parrot/src/parrot/human/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    "HumanTool": ".tool",' __init__.py) — line 40
# AFTER — insert below `    "HumanTool": ".tool",`
    "HumanApprovalTool": ".approval",
    "setup_hitl_policy": ".bootstrap",
    "EscalationTier": ".models",
    "EscalationPolicy": ".models",
    "EscalationActionType": ".models",
    "HitlTierEvent": ".events",
    "TierCallback": ".events",

# occurrences: 1 (verified: grep -c '    from .tool import HumanTool' __init__.py) — line 80
# AFTER — insert below `    from .tool import HumanTool`
    from .approval import HumanApprovalTool
    from .bootstrap import setup_hitl_policy
    from .models import EscalationActionType, EscalationPolicy, EscalationTier
    from .events import HitlTierEvent, TierCallback

# occurrences: 1 (verified: grep -c '^    "HumanDecisionNode",$' __init__.py) — line 129, the last entry of __all__
# AFTER — insert below `    "HumanDecisionNode",` (before the closing `]`)
    "HumanApprovalTool",
    "setup_hitl_policy",
    # Escalation
    "EscalationTier",
    "EscalationPolicy",
    "EscalationActionType",
    "HitlTierEvent",
    "TierCallback",
```
**Why**: PEP 562 `__getattr__` (line 47) resolves on first access, so `import parrot.human` stays free of `navconfig`
and channel modules (the reason documented at the top of `__init__.py`).

### `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` (CREATE)
```python
"""Tests for parrot.human.bootstrap.setup_hitl_policy and the parrot.human lazy exports (FEAT-940 M7/M8)."""
from __future__ import annotations

import sys
from unittest.mock import MagicMock

import pytest

from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.human import get_default_human_manager, set_default_human_manager
from parrot.human.actions.notify import NotifyConfig
from parrot.human.approval import HumanApprovalTool
from parrot.human.bootstrap import setup_hitl_policy
from parrot.human.models import EscalationPolicy, EscalationTier, WaitStrategy

# FILL IN: autouse fixture resetting set_default_human_manager(None) after each test
# FILL IN: test_setup_hitl_policy_no_manager — default None, manager=None ⇒ False; a fresh tool keeps _manager None;
#   a tool bound earlier to manager A keeps A after the failed call (AC19)
# FILL IN: test_setup_hitl_policy_registers_and_binds — MagicMock manager with channels={"teams": object()} ⇒ True;
#   register_policy called with (policy, notify=cfg); every tool's _manager is that manager and _policy_id the policy id;
#   a second identical call gives the same state (idempotent)
# FILL IN: test_setup_hitl_policy_custom_manager — with no default AND with a different default set: manager=custom ⇒
#   registration, channel check and both tools' BLOCK/SUSPEND requests reach `custom`; get_default_human_manager()
#   is unchanged afterwards (AC34)
# FILL IN: test_setup_hitl_policy_teams_unavailable — monkeypatch.setitem(sys.modules, "parrot.human.channels.teams", None)
#   ⇒ ImportError logged (caplog) and register_policy still called; and app=None with the module present ⇒ warning,
#   policy still registered (AC20)
# FILL IN: test_custom_manager_bootstrap_to_tool (integration) — use the `hitl_manager` fixture (real manager,
#   InMemoryRedis, FakeHumanChannel "fake") with a policy built from EscalationTier.interact(..., channel="fake"),
#   a policy callback (`tier_events`) and NotifyConfig(default_provider="email", provider_options={}); set a
#   *different* global default; run setup_hitl_policy(manager=hitl_manager, ...); SUSPEND tool raises
#   HumanInteractionInterrupt and the FakeHumanChannel recorded the send; BLOCK tool resolves after a
#   receive_response(...) fed concurrently; tier_events saw `entered` — spec §4 Integration row
# FILL IN: test_lazy_exports — `import parrot.human as h`; each of the seven new names resolves via getattr(h, name)
```

### FILL IN checklist
- [ ] `_setup_teams` body — bounded by AC20
- [ ] six tests above — bounded by spec §4 M7 rows, the integration row and AC19/AC20/AC34

---

## Acceptance Criteria

- [ ] AC19: one manager resolution; Teams only when needed and absent; policy registered with its notify config; tools bound
      to the same manager; idempotent; global default unchanged
- [ ] AC20: missing integrations package, app or `MSTEAMS_HITL_APP_ID` is logged and does not prevent registration
- [ ] AC34: `manager=custom` binds BLOCK and SUSPEND tools to `custom`, with or without another global default
- [ ] AC29: no public symbol beyond `setup_hitl_policy` and the seven M8 export names
- [ ] `ruff check` clean on all touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_hitl_bootstrap.py -q`

---

## Test Specification

See the test block and FILL IN checklist above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Modules 7 and 8, §5 AC19, AC20, AC34) and check `Depends-on` in the per-spec index.
3. Re-grep the three `__init__.py` anchors; fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5930 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 681s · Tokens: n/a
Review: coder-review:b0ed660d3e8c388f8d3487b0

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 177 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
