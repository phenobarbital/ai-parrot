# TASK-5931: Rewrite `ExpenseApprovalAgent` on the new HITL building blocks

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5930
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 9 (reference implementation, G8) and §8 Q18/Q19. The agent drops from ~590 to ~230 lines: no
`_notify_cfg`, `_tier3_emails`, `_TeamsApprovalToolBase`, `QuickTeamsApprovalTool`, `EscalatingTeamsApprovalTool` or
`_build_policy`, no `EXPENSE_TIER*` variables. Approvers are hardcoded in the tier definitions; the requester's email
comes from the session (inside `HumanApprovalTool`); a policy callback logs the decision.

**`agents/expense_approval.py` is not in the worktree.** `.gitignore:297` ignores `/agents/*` and the file was removed
from git in `1fac04add8`; it exists only in local checkouts. Write the whole file from the blueprint below (it carries
the verbatim `_BACKSTORY` and `_ExpenseApprovalArgs` you would otherwise copy) and commit it with
**`git add -f agents/expense_approval.py`** — the same way the other tracked agents (`agents/echo_agent.py`, …) are
tracked. If your seat cannot commit, report the path so the orchestrator force-adds it.

---

## Scope

**Ladder**: R2 · reuses M2 builders, M4 `NotifyConfig`, M6 `HumanApprovalTool`, M7 `setup_hitl_policy` (this spec); `Agent`, `register_agent` (verified: local `agents/expense_approval.py:76,78`) · est. ~230 LOC (net reduction from 590)

- Write `agents/expense_approval.py` whole (CREATE in the worktree; the file is re-tracked).
- Rewrite `packages/ai-parrot/tests/agents/test_expense_approval.py` in place: keep its load-by-path helper and its
  module-level skip; replace every test with the three spec §4 M9 tests (plus the AC25 absence checks).

**NOT in scope**: Postgres persistence of decisions (later feature); any change to `_BACKSTORY` or `_ExpenseApprovalArgs`
(spec: they stay); changes to core modules.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/expense_approval.py` | CREATE | whole rewritten agent; `git add -f` (gitignored path) |
| `packages/ai-parrot/tests/agents/test_expense_approval.py` | MODIFY | rewritten in place against the new agent |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots import Agent                                  # verified: local agents/expense_approval.py:76
from parrot.registry import register_agent                     # verified: local agents/expense_approval.py:78
from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema   # verified: tools/abstract.py:418
from parrot.human import WaitStrategy, set_default_human_manager          # verified: human/__init__.py:25, :93
# created by earlier tasks of this feature:
from parrot.human import (EscalationPolicy, EscalationTier, HitlTierEvent,   # lazy exports — TASK-5930
                          HumanApprovalTool, setup_hitl_policy)
from parrot.human.actions.notify import NotifyConfig           # TASK-5922
```

### Existing Signatures to Use
```python
# created by TASK-5921 (parrot/human/models.py)
EscalationTier.interact(name: str, targets: List[str], *, channel: str = "teams", timeout: float = 300.0, on_event=None)
EscalationTier.notify(name: str, to: List[str], *, provider: str = "email", cc_originator: bool = False,
                      subject_template: Optional[str] = None, on_event=None)
EscalationPolicy.build(name: str, tiers: List[EscalationTier], *, on_event=None)   # policy_id = slug of name
# created by TASK-5920 (parrot/human/events.py)
class HitlTierEvent(BaseModel): kind, interaction_id, policy_id, tier_level, tier_name, cause, respondent, value,
                                originator, source_agent, question, action_metadata, timestamp
# created by TASK-5929 (parrot/human/approval.py)
HumanApprovalTool(*, name, description, args_schema, question_template, context_field=None,
                  wait_strategy=WaitStrategy.BLOCK, notify_channel="teams", source_agent=None, **kwargs)
# created by TASK-5930 (parrot/human/bootstrap.py)
async def setup_hitl_policy(policy, *, app=None, manager=None, notify=None, tools=()) -> bool
# created by TASK-5922 (parrot/human/actions/notify.py)
class NotifyConfig(BaseModel)   # NotifyConfig() reads HITL_NOTIFY_PROVIDER / HITL_SMTP_* from the environment

# Current agent (local checkout only) — preserved pieces are reproduced verbatim in the blueprint:
#   @register_agent(name="expense_approval", at_startup=True); agent_id = "expense_approval";
#   __init__ builds the tools BEFORE super().__init__(*args, name=kwargs.pop("name", "expense_approval"),
#   backstory=_BACKSTORY, **kwargs) and then sets self.logger; configure(self, app=None) awaits super().configure(app)

# packages/ai-parrot/tests/agents/test_expense_approval.py (current)
_REPO_ROOT = Path(__file__).resolve().parents[4]               # line 35
_AGENT_PATH = _REPO_ROOT / "agents" / "expense_approval.py"   # line 36
if not _AGENT_PATH.is_file(): pytest.skip(..., allow_module_level=True)   # lines 43-48 — keep
def _load_agent_module():                                      # line 51 (anchor, occurrences: 1) — keep
m = _load_agent_module()                                       # line 60 — keep
```

### Does NOT Exist
- ~~`agents/expense_approval.py` in the worktree~~ — write it whole; it is gitignored and needs `git add -f`
- ~~`agents/expenses_approval.py`~~ — the file is `agents/expense_approval.py`
- ~~`EXPENSE_TIER1_APPROVER`, `EXPENSE_TIER2_APPROVER`, `EXPENSE_TIER3_EMAILS`, `EXPENSE_TIER*_TIMEOUT`~~ — removed (AC25)
- ~~`navconfig` / `TeamsHitlConfig` / `setup_teams_hitl` / `NotifyAction` imports in the agent~~ — `setup_hitl_policy`
  and `NotifyConfig` own them now
- ~~`tests/human/test_expense_approval_agent.py`~~ — dropped by §8 Q19; the M9 tests live in `tests/agents/`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/expense_approval.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/agents/test_expense_approval.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractToolArgsSchema",
    "sym:packages/ai-parrot/src/parrot/human/__init__.py#set_default_human_manager"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **AC21/AC22**: tier 1 `interact("Teams Approval (Manager A)", [TIER1_APPROVER])`, tier 2
  `interact("Teams Approval (Manager B)", [TIER2_APPROVER])` — both keep the 300 s factory default — tier 3
  `notify("Notification Escalation", [TIER1_APPROVER, TIER2_APPROVER], provider="email",
  subject_template="Expense escalation: {question}")`. Escalation on timeout and on the Escalate button is manager
  behaviour (TASK-5928); nothing in the agent implements it.
- **AC23**: `audit_expense_decision` logs `info` for `approved`, `warning` for `rejected`, ignores every other kind. Log
  the interaction id, tier level/name and respondent only — never `question` or free-text context (spec §7 Known Risks).
- **AC24**: `llm = "google"`, `model = "gemini-3.6-flash"` (literal; no env override). Tool names stay
  `request_quick_approval` (BLOCK) and `request_approval_with_escalation` (SUSPEND).
- **Requester confirmation**: both tools keep `notify_channel="teams"` (default) so the requester's session email gets
  the final MS Teams notice through the registered `teams` channel.
- `configure` passes `app or getattr(self, "app", None)` and `notify=NotifyConfig()`, as the skeleton says.

---

## Implementation Blueprint

### Steps (in order)
1. Write block 1, then 2, then 3 into `agents/expense_approval.py` (one file) — *why*: spec §3 M9 skeleton.
2. `git add -f agents/expense_approval.py` — *why*: the path is gitignored (§8 Q18).
3. Rewrite the tests — *why*: §8 Q19; the old tests target removed classes and would fail.

### `agents/expense_approval.py` (CREATE) — block 1 of 3: header, imports, constants, backstory
```python
"""ExpenseApprovalAgent — reference Human-in-the-Loop (HITL) agent (FEAT-940).

Routes expense / refund approvals through a three-tier escalation policy:

- **Tier 1** — Microsoft Teams Adaptive Card to ``jlara@trocglobal.com`` (5 minutes).
- **Tier 2** — on Tier 1 timeout or the Escalate button, Teams card to ``jleon@trocglobal.com`` (5 minutes).
- **Tier 3** — when Tiers 1 and 2 both time out, an email to both approvers (async-notify).

The employee who asked (via AgentTalk) gets an MS Teams confirmation of the decision, addressed to the email of
their authenticated session — never to an address the model supplies. ``audit_expense_decision`` logs every
decision (``info`` approved, ``warning`` rejected).

Two tools: ``request_quick_approval`` (BLOCK) and ``request_approval_with_escalation`` (SUSPEND).

Environment: Teams HITL bot ``MSTEAMS_HITL_*`` (see ``TeamsHitlConfig``); email ``HITL_NOTIFY_PROVIDER`` and
``HITL_SMTP_*`` (see ``NotifyConfig``).
"""
from __future__ import annotations

import logging
from typing import Any, List

from pydantic import Field

from parrot.bots import Agent
from parrot.human import (
    EscalationPolicy,
    EscalationTier,
    HitlTierEvent,
    HumanApprovalTool,
    WaitStrategy,
    setup_hitl_policy,
)
from parrot.human.actions.notify import NotifyConfig
from parrot.registry import register_agent
from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema

logger = logging.getLogger(__name__)

TIER1_APPROVER = "jlara@trocglobal.com"
TIER2_APPROVER = "jleon@trocglobal.com"
_POLICY_NAME = "expense-tiered-approval"

_BACKSTORY = """
You are the Expense Approval Concierge. You help employees get expense and
refund requests approved by routing each decision to a human manager — you
NEVER approve or reject a request on your own.

How you work:
- Collect the essentials first: the amount, the currency, who is requesting it,
  and a short business justification (the reason). Ask follow-up questions until
  you have all four.
- Decide which approval tool to use:
    * For small, routine, low-risk amounts (a quick yes/no the manager can
      answer immediately), call `request_quick_approval`. This waits for the
      manager's reply in Microsoft Teams and returns the decision right away.
    * For larger, sensitive, or escalation-prone amounts, call
      `request_approval_with_escalation`. This suspends the conversation while
      the manager reviews; the user will be resumed once a decision is made.
- Pick a sensible `severity`: 'low' or 'normal' for routine spend, 'high' or
  'critical' for large or unusual requests.

When you receive the outcome, explain it clearly to the user:
- approved  -> tell them it was approved by the manager.
- denied    -> tell them the manager declined, and (if given) the reason.
- escalated -> explain the manager did not respond in time (or chose to
  escalate), so the request was forwarded to the finance team by email and a
  decision will follow out of band.
- timed out -> no decision was reached in the allotted window.

Never fabricate an approval. If the approval system is unavailable, say so
plainly and tell the user to try again later.
"""
```
**Why**: `_BACKSTORY` is reproduced byte-for-byte from the current file (spec: it stays). `_POLICY_NAME` is a private
module constant used twice (policy and log); it is not a new public API of the framework.

### `agents/expense_approval.py` — block 2 of 3: args schema, callback, policy, tools
```python
class _ExpenseApprovalArgs(AbstractToolArgsSchema):
    """Arguments shared by both expense-approval tools."""

    amount: float = Field(
        ..., gt=0, description="The expense / refund amount to be approved."
    )
    reason: str = Field(
        ...,
        description="Short business justification for the expense or refund.",
    )
    requestor: str = Field(
        ...,
        description="Name or email of the employee requesting the expense.",
    )
    currency: str = Field(
        default="USD", description="ISO 4217 currency code (e.g. USD, EUR)."
    )
    severity: str = Field(
        default="normal",
        description=(
            "Declared criticality: one of 'low', 'normal', 'high', 'critical'. "
            "Drives the starting tier of the escalation policy."
        ),
    )


async def audit_expense_decision(event: HitlTierEvent) -> None:
    """``logger.info`` when ``event.kind == "approved"``, ``logger.warning`` when ``"rejected"``;
    other kinds are ignored. Persistence to Postgres comes later."""
    # FILL IN: two branches; message carries event.interaction_id, event.tier_level, event.tier_name and
    #   event.respondent only — never event.question — bounded by AC23 and spec §7 Known Risks


def build_expense_policy() -> EscalationPolicy:
    """Teams (Manager A) → Teams (Manager B) → email to both, with the audit callback."""
    # FILL IN: EscalationPolicy.build(_POLICY_NAME, [three tiers per Implementation Notes AC21],
    #   on_event=audit_expense_decision) — bounded by AC21, spec §3 M9 skeleton


def _build_approval_tools() -> List[HumanApprovalTool]:
    """The BLOCK and SUSPEND approval tools (unbound until ``setup_hitl_policy``)."""
    common = dict(
        args_schema=_ExpenseApprovalArgs,
        question_template="Approve {currency} {amount:,.2f} expense for {requestor}?",
        context_field="reason",
        source_agent="expense_approval",
    )
    return [
        HumanApprovalTool(
            name="request_quick_approval",
            description=(
                "Request a quick yes/no approval and BLOCK until the manager answers in Microsoft Teams. "
                "If the manager does not answer in time, or taps Escalate, the request escalates to a second "
                "manager and finally by email. Best for small, routine amounts."
            ),
            wait_strategy=WaitStrategy.BLOCK,
            **common,
        ),
        HumanApprovalTool(
            name="request_approval_with_escalation",
            description=(
                "Request an approval and SUSPEND the conversation until a decision is made. Escalation to a "
                "second manager and then by email still fires while suspended. Best for larger or sensitive amounts."
            ),
            wait_strategy=WaitStrategy.SUSPEND,
            **common,
        ),
    ]
```
**Why**: `_ExpenseApprovalArgs` is verbatim (spec: it stays). `_build_approval_tools` is private and lets the tests
check both tools without constructing the full `Agent` (which would build an LLM client).

### `agents/expense_approval.py` — block 3 of 3: the agent
```python
@register_agent(name="expense_approval", at_startup=True)
class ExpenseApprovalAgent(Agent):
    """Human-in-the-loop expense / refund approval agent (three-tier escalation)."""

    agent_id: str = "expense_approval"
    llm: str = "google"
    model: str = "gemini-3.6-flash"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._quick_tool, self._escalating_tool = _build_approval_tools()
        super().__init__(
            *args,
            name=kwargs.pop("name", "expense_approval"),
            backstory=_BACKSTORY,
            **kwargs,
        )
        self.logger = logging.getLogger(__name__)

    def agent_tools(self) -> List[AbstractTool]:
        """Expose the two HITL approval tools."""
        return [self._quick_tool, self._escalating_tool]

    async def configure(self, app: Any = None) -> None:
        """Wire the escalation policy, notify config and both tools on the HITL manager."""
        await super().configure(app)
        # FILL IN: ok = await setup_hitl_policy(build_expense_policy(), app=app or getattr(self, "app", None),
        #   notify=NotifyConfig(), tools=[self._quick_tool, self._escalating_tool]); log info when ok, warning when
        #   not (the tools then answer with their actionable "unavailable" string) — bounded by spec §3 M9 skeleton
```
**Why**: tools are built before `super().__init__` because the base class may call `agent_tools()` during init (current
agent does the same).

### `packages/ai-parrot/tests/agents/test_expense_approval.py` (MODIFY — rewrite in place)
```python
# occurrences: 1 (verified: grep -c 'def _load_agent_module():' test_expense_approval.py) — line 51
# KEEP lines 1-60 structure: module docstring (update the summary line), _REPO_ROOT, _AGENT_PATH, the module-level
#   skip when the file is absent (FEAT-617 comment included), _load_agent_module(), `m = _load_agent_module()`.
# REPLACE the imports with only what the new tests use (pytest, logging, Path, importlib.util) and DELETE every test
#   and helper below `m = ...` (fake_manager, _wire_tool, test_build_policy_*, test_quick_tool_*, test_escalating_*,
#   test_tool_names_and_schema).

# FILL IN: test_expense_policy_shape — build_expense_policy(): 3 tiers levels 1..3; tier 1 targets [TIER1_APPROVER],
#   tier 2 [TIER2_APPROVER], both channel_type "teams" and timeout 300; tier 3 action_type NOTIFY with
#   action_metadata provider "email" and to == [TIER1_APPROVER, TIER2_APPROVER]; policy_id equal across two calls
#   and == "expense-tiered-approval"; policy.on_event is m.audit_expense_decision (AC21, AC7)
# FILL IN: test_expense_audit_callback_logs — caplog at INFO: HitlTierEvent(kind="approved", ...) ⇒ one INFO record;
#   kind="rejected" ⇒ one WARNING record; kind="entered" ⇒ none (AC23)
# FILL IN: test_expense_agent_model — ExpenseApprovalAgent.llm == "google", .model == "gemini-3.6-flash";
#   m._build_approval_tools() names == ["request_quick_approval", "request_approval_with_escalation"] with
#   wait strategies BLOCK / SUSPEND and {"amount","reason","requestor"} in the args schema properties;
#   AC25: not hasattr(m, name) for _notify_cfg, _TeamsApprovalToolBase, QuickTeamsApprovalTool,
#   EscalatingTeamsApprovalTool, _tier3_emails; "EXPENSE_TIER" not in _AGENT_PATH.read_text()
```

### FILL IN checklist
- [ ] `audit_expense_decision` — bounded by AC23
- [ ] `build_expense_policy` — bounded by AC21
- [ ] `configure` body — bounded by spec §3 M9 skeleton
- [ ] the three rewritten tests — bounded by spec §4 M9 rows and AC25

---

## Acceptance Criteria

- [ ] AC21: tier 1 Teams → jlara, tier 2 Teams → jleon, tier 3 email → both; addresses hardcoded
- [ ] AC23: `info` on approval, `warning` on rejection
- [ ] AC24: `llm = "google"`, `model = "gemini-3.6-flash"`, the two existing tool names
- [ ] AC25: no `_notify_cfg`, `_TeamsApprovalToolBase`, `_build_policy`; no `EXPENSE_TIER*` read
- [ ] `agents/expense_approval.py` committed with `git add -f`; its tests run (no skip) in the worktree
- [ ] `ruff check` clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/agents/test_expense_approval.py -q`

---

## Test Specification

See the test block and FILL IN checklist above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§3 Module 9, §5 AC21–AC25, §8 Q18/Q19) and check `Depends-on` in the per-spec index.
3. Confirm the lazy exports (TASK-5930) resolve: `python -c "from parrot.human import HumanApprovalTool, setup_hitl_policy"`
   with `PYTHONPATH=packages/ai-parrot/src`.
4. Mark the task `in-progress`, write the file from the three blocks, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` — the tests must run, not skip.
6. Commit with `git add -f agents/expense_approval.py` plus the test file; close with
   `parrot sdd task close TASK-5931 hitl-interaction-actions-callbacks verified` (from inside a worktree use
   `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note


- Task: TASK-5931
- Feature: hitl-interaction-actions-callbacks
- Implementation SHA: eb630b7b7353ec0933dc70734e753229c66738a6
- Closed at (UTC): 2026-12-03T00:19:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 307s · Tokens: n/a |
| validation | merge tier 8be53e1d:TASK-5931:merge outcome=completed, 180 passed, 0 skipped |
