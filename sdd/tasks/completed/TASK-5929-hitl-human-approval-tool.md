# TASK-5929: `HumanApprovalTool` — policy-bound approval tool (BLOCK / SUSPEND)

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5921, TASK-5923
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6. Every HITL agent today copies `_TeamsApprovalToolBase` (~150 lines in `agents/expense_approval.py`):
building the APPROVAL interaction, preflight checks, BLOCK vs SUSPEND, result formatting. This task moves that into core
as one reusable `HumanApprovalTool` bound to an `EscalationPolicy` and to one exact manager instance. The LLM supplies
only the fields of the agent's `args_schema`; the requester address comes from the authenticated session
(`current_context()` + `resolve_session_email`, TASK-5923), never from a tool argument.

---

## Scope

**Ladder**: R7 · reuses `AbstractTool` (verified: `tools/abstract.py:418`), wait-strategy flow of `HumanTool._execute` (verified: `human/tool.py:252`), `current_context` (verified: `utils/helpers.py:62`) · est. ~180 LOC

- Create `parrot/human/approval.py` with `HumanApprovalTool` exactly as the spec §3 M6 Interface Skeleton.
- `bind_policy(policy, *, manager=None)` stores `policy_id`, first tier's `target_humans`, `timeout`, `channel_type`, and
  the manager instance (supplied, or `get_default_human_manager()` resolved **once**).
- `_execute` uses only `self._manager`; actionable error strings (never exceptions) for no manager, no policy, channel
  not registered on that manager.
- `format_result` with the six prefixes; conflict dicts / non-boolean decisions never produce `[approved]`.
- Unit tests in `tests/human/test_approval_tool.py`.

**NOT in scope**: `setup_hitl_policy` and the lazy exports (TASK-5930); the agent (TASK-5931); any import from
`parrot.human.channels.teams` (AC16).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/approval.py` | CREATE | `HumanApprovalTool` |
| `packages/ai-parrot/tests/human/test_approval_tool.py` | CREATE | M6 unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.core.exceptions import HumanInteractionInterrupt   # verified: core/exceptions.py:12
from parrot.tools.abstract import AbstractTool                  # verified: tools/abstract.py:418
from parrot.utils.helpers import current_context, RequestContext  # verified: utils/helpers.py:62, :7
from parrot.human import get_default_human_manager, set_default_human_manager  # verified: human/__init__.py:99, :93
from parrot.human.models import (                               # verified: human/models.py
    EscalationPolicy,      # :325
    EscalationTier,        # :278
    HumanInteraction,      # :380
    InteractionResult,     # :541
    InteractionStatus,     # :73 (PENDING, DELIVERED, PARTIAL, COMPLETED, TIMEOUT, ESCALATED, CANCELLED)
    InteractionType,       # APPROVAL member exists
    Severity,              # LOW, NORMAL, HIGH, CRITICAL
    TimeoutAction,         # ESCALATE member exists
    WaitStrategy,          # :31 (BLOCK, SUSPEND, HOT_THEN_SUSPEND)
)
# created by TASK-5923 — must exist before this task starts:
from parrot.auth.session_identity import resolve_session_email  # resolve_session_email(request, session=None) -> str | None
# created by TASK-5921 — used in tests only:
#   EscalationTier.interact(name, targets, *, channel="teams", timeout=300, on_event=None)
#   EscalationTier.notify(name, to, *, provider="email", cc_originator=False, subject_template=None, on_event=None)
#   EscalationPolicy.build(name, tiers, *, on_event=None)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/abstract.py
class AbstractTool(EventEmitterMixin, ABC):                    # line 418
    name: str = None; description: str = None                  # class attrs
    args_schema: Type[BaseModel] = AbstractToolArgsSchema     # line 435 — read as self.args_schema (lines 815, 921)
    def __init__(self, name=None, description=None, output_dir=None, base_url=None, static_dir=None,
                 routing_meta=None, executor=None, webhook_callback_url=None, remote_timeout_seconds=300, **kwargs)  # line 505
        # sets self.name, self.description, self.logger = logging.getLogger(f"{self.name}.Tool")
    async def _execute(self, **kwargs) -> Any                  # abstract; return value must not be None

# packages/ai-parrot/src/parrot/human/manager.py
self.channels: Dict[str, HumanChannel]                         # line 80 — "channel registered" means `name in manager.channels`
async def request_human_input(self, interaction, channel="telegram") -> InteractionResult          # line 321
async def request_human_input_async(self, interaction, channel="telegram", schedule_timeout=True) -> str  # line 502

# packages/ai-parrot/src/parrot/core/exceptions.py
class HumanInteractionInterrupt(ParrotError):
    def __init__(self, prompt: str, interaction_id: Optional[str] = None, policy_id: Optional[str] = None, *args, **kwargs)

# packages/ai-parrot/src/parrot/human/models.py — HumanInteraction fields used
question, context: Optional[str] (387), interaction_type, target_humans, timeout, timeout_action (399),
policy_id: Optional[str] (403), severity (406), source_agent (415), originator (433), notify_channel (441), notify_recipient (450)
InteractionResult: status, responses, consolidated_value, timed_out, escalated, tier_level, action_metadata: Dict  # line 541

# Reference for the BLOCK/SUSPEND shape: human/tool.py:338-376 (HumanTool._execute)
```

### Does NOT Exist
- ~~`parrot.human.approval`~~ — created here
- ~~a generic approval tool in `parrot.human`~~ — only `HumanTool` (`ask_human`), which lets the LLM pick targets/policy
- ~~`HumanApprovalTool.manager` (public attr)~~ — the binding lives in `self._manager`
- ~~reading the requester from `_permission_context`~~ — `AbstractTool.execute()` pops it before `_execute()`
  (`tools/abstract.py:1124`); use `current_context()` only
- ~~an `args_schema` constructor parameter on `AbstractTool`~~ — set `self.args_schema` after `super().__init__`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/approval.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/human/test_approval_tool.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool",
    "sym:packages/ai-parrot/src/parrot/human/tool.py#HumanTool._execute",
    "sym:packages/ai-parrot/src/parrot/utils/helpers.py#current_context",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.request_human_input",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.request_human_input_async",
    "sym:packages/ai-parrot/src/parrot/core/exceptions.py#HumanInteractionInterrupt",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction",
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionResult",
    "sym:packages/ai-parrot/src/parrot/human/__init__.py#get_default_human_manager"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Manager binding (AC18, AC34)**: `bind_policy` stores the manager in `self._manager`; `_execute` never calls
  `get_default_human_manager()`. An unbound tool starts with `self._manager = None`, `self._policy_id = None`.
  Rebinding replaces policy fields **and** manager together.
- **Requester (AC15)**: `_requester_email()` → `ctx = current_context()`; `ctx is None` or `ctx.request is None` or no
  email ⇒ `None` and **one** `self.logger.warning`. The LLM-supplied `requestor` argument may appear in the question text
  but is never used as `originator` / `notify_recipient`.
- **Interaction (spec skeleton)**: `InteractionType.APPROVAL`, `timeout_action=TimeoutAction.ESCALATE`, `policy_id`,
  `target_humans` and `timeout` from the bound first tier, `source_agent`, `severity` from `kwargs.get("severity")`
  (invalid / missing ⇒ `Severity.NORMAL`), `question = question_template.format(**kwargs)`,
  `context = str(kwargs[context_field]).strip()[:500]` when `context_field` is set. Only when `requester` is set:
  `originator`, `notify_recipient` = requester, `notify_channel = self.notify_channel`.
- **format_result order (AC32)**: escalated (`result.escalated` or status ESCALATED) → TIMEOUT → CANCELLED → then the
  decision: literal `True` ⇒ `[approved]`, literal `False` ⇒ `[denied]`, anything else (conflict dict, `None`, other
  values) ⇒ `[no-response] No se alcanzó un consenso.` (with a `self`-less logger it may not log — it is a staticmethod).
  `[escalated]` appends `" " + result.action_metadata["message"]` when present.
- **SUSPEND**: `request_human_input_async(interaction, channel=self._channel, schedule_timeout=True)` then raise
  `HumanInteractionInterrupt(prompt=interaction.question, interaction_id=..., policy_id=self._policy_id)` — `schedule_timeout=True`
  keeps tier timeouts firing while the agent is suspended (current agent behaviour, spec §7 Known Risks).
- Logging via `self.logger`; Google-style docstrings; strict type hints.

---

## Implementation Blueprint

### Steps (in order)
1. Write part 1 (imports, class, `__init__`, `bind_policy`) — *why*: the binding contract is the core of AC18/AC34.
2. Write part 2 (`_requester_email`, `build_interaction`, `format_result`, `_execute`) — *why*: AC15, AC17, AC32.
3. Write the tests with fake managers (`MagicMock` with `channels={"teams": object()}` and `AsyncMock` request methods)
   and a bound `RequestContext` — *why*: no network, no Redis.

### `packages/ai-parrot/src/parrot/human/approval.py` (CREATE) — part 1
```python
"""Policy-bound approval tool for Human-in-the-Loop escalation chains."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional, Type

from pydantic import BaseModel

from ..auth.session_identity import resolve_session_email
from ..core.exceptions import HumanInteractionInterrupt
from ..tools.abstract import AbstractTool
from ..utils.helpers import current_context
from .models import (
    EscalationPolicy,
    HumanInteraction,
    InteractionResult,
    InteractionStatus,
    InteractionType,
    Severity,
    TimeoutAction,
    WaitStrategy,
)

if TYPE_CHECKING:
    from .manager import HumanInteractionManager

_CONTEXT_LIMIT = 500


class HumanApprovalTool(AbstractTool):
    """Ask the first tier of a bound escalation policy to approve or reject a request.

    The LLM supplies only the fields of ``args_schema``; policy, targets, channel, timeout and
    requester identity are wiring and never appear in the schema.
    """

    def __init__(
        self,
        *,
        name: str,
        description: str,
        args_schema: Type[BaseModel],
        question_template: str,
        context_field: Optional[str] = None,
        wait_strategy: WaitStrategy = WaitStrategy.BLOCK,
        notify_channel: Optional[str] = "teams",
        source_agent: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        """``question_template`` is formatted with the validated tool arguments
        (``str.format(**kwargs)``). ``context_field`` names the argument used as the
        interaction context (truncated to 500 characters)."""
        super().__init__(name=name, description=description, **kwargs)
        self.args_schema = args_schema
        self.question_template = question_template
        self.context_field = context_field
        self.wait_strategy = wait_strategy
        self.notify_channel = notify_channel
        self.source_agent = source_agent
        self._manager: Optional["HumanInteractionManager"] = None
        self._policy_id: Optional[str] = None
        self._targets: List[str] = []
        self._timeout: Optional[float] = None
        self._channel: Optional[str] = None

    def bind_policy(
        self, policy: EscalationPolicy, *, manager: Optional["HumanInteractionManager"] = None
    ) -> None:
        """Store ``policy_id`` and the first tier's targets, timeout and channel. Bind the
        supplied manager, or resolve the default once when omitted. Store that exact instance
        in ``self._manager``; do not re-resolve it during execution. Rebinding replaces both
        policy fields and manager. An unbound tool starts with ``self._manager = None``."""
        if manager is None:
            from . import get_default_human_manager  # resolved once, here only

            manager = get_default_human_manager()
        # FILL IN: first = the tier with the lowest `level` in policy.tiers; set self._policy_id,
        #   self._targets = list(first.target_humans), self._timeout = first.timeout,
        #   self._channel = first.channel_type, self._manager = manager — all in one step so a
        #   rebind never leaves a mixed binding — bounded by AC34
```
**Why this shape**: the skeleton in spec §3 M6 fixes every signature; `self._manager` is the single source of truth, so
replacing the global default later cannot reroute an already-bound tool (AC34).

### `packages/ai-parrot/src/parrot/human/approval.py` (CREATE) — part 2 (same class, appended)
```python
    async def _requester_email(self) -> Optional[str]:
        """``resolve_session_email(current_context().request)``; ``None`` (and one warning)
        when there is no bound context, no request, or no email."""
        ctx = current_context()
        request = getattr(ctx, "request", None) if ctx is not None else None
        email = resolve_session_email(request) if request is not None else None
        if not email:
            self.logger.warning(
                "%s: no requester email in the session; the requester will not be notified.", self.name
            )
        return email or None

    def build_interaction(self, requester: Optional[str], **kwargs: Any) -> HumanInteraction:
        """APPROVAL interaction with ``timeout_action=ESCALATE``, the bound policy, severity from
        ``kwargs.get("severity")`` (invalid ⇒ NORMAL), and — only when ``requester`` is set —
        ``originator``, ``notify_recipient`` = requester and ``notify_channel``."""
        # FILL IN: severity parse (str(...).lower(), ValueError/TypeError ⇒ Severity.NORMAL);
        #   question = self.question_template.format(**kwargs); context from self.context_field (strip, [:500]);
        #   build HumanInteraction(...) per Implementation Notes — bounded by spec §3 M6 skeleton, AC15

    @staticmethod
    def format_result(result: InteractionResult) -> str:
        """One line starting with ``[approved]``, ``[denied]``, ``[escalated]``, ``[timeout]``,
        ``[cancelled]`` or ``[no-response]``. Only literal True / False are decisions."""
        # FILL IN: branch order and texts per Implementation Notes "format_result order" — bounded by AC32
        #   (a conflict dict is truthy and must still give "[no-response] No se alcanzó un consenso.")

    async def _execute(self, **kwargs: Any) -> str:
        """Use ``self._manager`` for channel checks and both request modes; never fall back to
        a different default manager. SUSPEND raises ``HumanInteractionInterrupt``."""
        if self._manager is None:
            return (f"{self.name}: approval system unavailable — no HumanInteractionManager is bound "
                    "to this tool. Please try again later.")
        if self._policy_id is None:
            return f"{self.name}: approval system not configured — no escalation policy is bound."
        if self._channel not in getattr(self._manager, "channels", {}):
            return (f"{self.name}: approval channel '{self._channel}' is not connected on the bound "
                    "manager. Please contact an administrator.")
        requester = await self._requester_email()
        interaction = self.build_interaction(requester, **kwargs)
        if self.wait_strategy == WaitStrategy.SUSPEND:
            # FILL IN: request_human_input_async(..., channel=self._channel, schedule_timeout=True), log at info,
            #   raise HumanInteractionInterrupt(prompt=interaction.question, interaction_id=..., policy_id=self._policy_id)
            #   — bounded by AC17
            ...
        result = await self._manager.request_human_input(interaction, channel=self._channel)
        return self.format_result(result)
```
**Why this shape**: the three preflight strings are the actionable errors of AC18 (the LLM reads them); BLOCK and
SUSPEND mirror `HumanTool._execute` (`tool.py:338-376`) but with the policy wiring fixed by the binding.

### `packages/ai-parrot/tests/human/test_approval_tool.py` (CREATE)
```python
"""Unit tests for parrot.human.approval.HumanApprovalTool (FEAT-940 M6)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import Field

from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.human import set_default_human_manager
from parrot.human.approval import HumanApprovalTool
from parrot.human.models import (EscalationPolicy, EscalationTier, InteractionResult, InteractionStatus,
                                 InteractionType, Severity, TimeoutAction, WaitStrategy)
from parrot.tools.abstract import AbstractToolArgsSchema
from parrot.utils.helpers import RequestContext


class _Args(AbstractToolArgsSchema):
    amount: float = Field(..., gt=0)
    reason: str
    requestor: str
    currency: str = "USD"
    severity: str = "normal"


# FILL IN: fixtures — `policy` (EscalationPolicy.build("expense test", [interact("t1", ["a@x.com"], timeout=60),
#   interact("t2", ["b@x.com"]), notify("t3", ["a@x.com", "b@x.com"])])), `fake_manager` (MagicMock with
#   channels={"teams": object()}, request_human_input=AsyncMock, request_human_input_async=AsyncMock(return_value="iid")),
#   a `make_tool(**overrides)` factory; reset set_default_human_manager(None) after each test
# FILL IN: binding a RequestContext — `async with RequestContext(...)` does NOT bind it (helpers.py:48 only returns
#   self); bind with `token = parrot.utils.helpers._current_ctx.set(RequestContext(request=req))` and
#   `_current_ctx.reset(token)` in a fixture (the ContextVar AbstractBot.session() sets, helpers.py:57), where `req`
#   carries an email the way TASK-5923's resolver reads it (see tests/auth/test_session_email.py)
# FILL IN: test_approval_tool_unbound_or_no_manager, test_approval_tool_builds_interaction,
#   test_approval_tool_requester_from_session, test_approval_tool_no_email_skips_notify,
#   test_approval_tool_block_and_suspend, test_format_result_variants, test_bound_manager_is_stable
#   — one test per spec §4 row (M6)
```

### FILL IN checklist
- [ ] `bind_policy` body — bounded by AC34
- [ ] `build_interaction` body — bounded by spec skeleton + AC15
- [ ] `format_result` body — bounded by AC32
- [ ] SUSPEND branch — bounded by AC17
- [ ] fixtures, context binding, and the seven tests — bounded by spec §4 M6 rows

---

## Acceptance Criteria

- [ ] AC15: requester from the session only; no email ⇒ request still sent, no originator fields, one warning
- [ ] AC16: `parrot/human/approval.py` imports nothing from `parrot.human.channels.teams`
- [ ] AC17: BLOCK returns the formatted result; SUSPEND raises `HumanInteractionInterrupt`
- [ ] AC18: unbound tool / no bound manager / channel missing on that manager ⇒ actionable string; never a different default
- [ ] AC32 (tool part): a completed conflict dict formats as `[no-response]`, never `[approved]`
- [ ] AC34 (tool part): default captured at bind time; replacing it later does not reroute; rebind replaces both
- [ ] `ruff check` clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_approval_tool.py -q`

---

## Test Specification

See the test block and FILL IN checklist above; one test per spec §4 M6 row.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 6, §5 AC15–AC18, AC32, AC34) and check `Depends-on` in the per-spec index.
3. Confirm `resolve_session_email` (TASK-5923) and the builders (TASK-5921) exist; re-verify the contract above.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5929 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 413s · Tokens: n/a
Review: coder-review:1b18268845058554082fc702

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 159 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
