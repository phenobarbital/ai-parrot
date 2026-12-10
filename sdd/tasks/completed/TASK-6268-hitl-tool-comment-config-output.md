# TASK-6268: Tool configuration and output — comment_mode in HumanTool / HumanApprovalTool

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6266
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. The configuration surface (G8) and the agent/LLM-facing output (G5):

- `HumanTool`: the LLM may pass `comment_mode` (APPROVAL) and a per-option `"comment"` in the
  `options` dicts (SINGLE_CHOICE).
- `HumanApprovalTool`: `comment_mode` / `comment_enforcement` / `notify_comment` are **wiring-only**
  constructor arguments, never part of the LLM `args_schema` (AC14).
- Output stays backward compatible: `HumanTool` returns exactly today's value when no response
  carries a comment; otherwise a dict with the decision, the deciding comment and every vote's comment
  (AC13). `HumanApprovalTool` appends ` Motivo: …` to its `[approved]` / `[denied]` line (AC15).

The comment is untrusted human text: it is returned as a data field (`HumanTool`) or quoted after
`Motivo:` (`HumanApprovalTool`), never placed in instructions (spec §7 Known Risks).

---

## Scope

**Ladder**: R7 · reuses `HumanToolInput` (tool.py:33), option parsing (tool.py:242), `HumanTool._format_result` (tool.py:381), `HumanApprovalTool.__init__` / `build_interaction` / `format_result` (approval.py:37/133/178) · est. 60 LOC

- Add `HumanToolInput.comment_mode` (LLM-facing) and document the option-dict `"comment"` key.
- Parse `"comment"` from option dicts into `ChoiceOption.comment`; pass `comment_mode` to `HumanInteraction`.
- Extend `HumanTool._format_result` with the comment dict shapes.
- Add the three wiring arguments to `HumanApprovalTool.__init__`, record them in `_init_kwargs`, pass
  them in `build_interaction`.
- Extend `HumanApprovalTool.format_result` with the ` Motivo: …` suffix.
- Write `packages/ai-parrot/tests/human/test_tool_comments.py`.

**NOT in scope**:
- Normalizing / discarding / enforcing comments: the manager (phase 2, M2). This task formats whatever
  `InteractionResult.responses[*].comment` holds.
- Adding `comment_mode` to any `HumanApprovalTool` `args_schema`: forbidden (AC14).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/tool.py` | MODIFY | `comment_mode` field, option `comment`, interaction wiring, comment output shapes |
| `packages/ai-parrot/src/parrot/human/approval.py` | MODIFY | 3 constructor args, `build_interaction` wiring, ` Motivo:` suffix |
| `packages/ai-parrot/tests/human/test_tool_comments.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `a0e824922a` (origin/dev). TASK-6266 adds the names marked *(TASK-6266)*.

### Verified Imports
```python
from parrot.human.tool import HumanTool, HumanToolInput            # tool.py:145/33
from parrot.human.approval import HumanApprovalTool                # approval.py:30
from parrot.human.models import (
    ChoiceOption, HumanInteraction, HumanResponse, InteractionResult, InteractionStatus, InteractionType,
    CommentMode, CommentEnforcement,                                # (TASK-6266) models.py, above class ChoiceOption
)
# tool.py:12      — from .models import (   ChoiceOption, HumanInteraction, InteractionResult, InteractionStatus,
#                    InteractionType, Severity, WaitStrategy, )
# approval.py:13  — from .models import (   EscalationPolicy (line 14), HumanInteraction, InteractionResult,
#                    InteractionStatus, InteractionType, Severity, TimeoutAction, WaitStrategy (line 21), )
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/tool.py
class HumanToolInput(AbstractToolArgsSchema):                     # line 33
    options: Optional[List[Union[str, Dict[str, Any]]]] = Field(  # line 74; description ends with
        #   "without inventing a free-text reply."               # line 83
    severity: Literal["low", "normal", "high", "critical"] = Field(...)   # line 128 — last field; class ends before line 145
class HumanTool(AbstractTool):                                     # line 145
    def _parse_options(self, raw) -> Optional[List[ChoiceOption]]  # line 209; dict branch builds
        #   ChoiceOption(key=..., label=label, description=opt.get("description"), metadata=opt.get("metadata") or {})  line 239–244
    async def _execute(self, **kwargs: Any) -> Any:
        raw_severity: str = kwargs.get("severity", "normal")       # line 271
        # HumanInteraction(..., severity=severity_enum,)            line 332; `except ValueError as exc:` returns
        #   f"HumanTool error: invalid interaction — {exc}"        (pydantic ValidationError is a ValueError)
    @staticmethod
    def _format_result(result: InteractionResult) -> Any:          # line 381
        # value = result.consolidated_value; action_metadata["message"] override; `if value is None`;
        # `if not result.escalated:` return value (line 412); escalated non-str → {"escalated": True, "value": value}

# packages/ai-parrot/src/parrot/human/approval.py
class HumanApprovalTool(AbstractTool):                             # line 30
    def __init__(self, *, name, description, args_schema, question_template, context_field=None,
                 wait_strategy=WaitStrategy.BLOCK, notify_channel="teams",
                 source_agent: Optional[str] = None,               # line 47
                 **kwargs) -> None:                                # line 37
        # self._init_kwargs.update(..., source_agent=source_agent,)   line 63
        # self.source_agent = source_agent                            line 70
    def build_interaction(self, requester, **kwargs) -> HumanInteraction:   # line 133
        # HumanInteraction(..., source_agent=self.source_agent, **requester_fields)   line 173
    @staticmethod
    def format_result(result: InteractionResult) -> str:           # line 178
        # if result.consolidated_value is True:  return "[approved] Solicitud aprobada."   line 196–197
        # if result.consolidated_value is False: return "[denied] Solicitud rechazada."    line 198–199

# packages/ai-parrot/src/parrot/human/models.py
class InteractionResult(BaseModel):   # line 714 — interaction_id, status, responses: List[HumanResponse], consolidated_value, escalated, action_metadata
class HumanResponse(BaseModel):       # line 662 — respondent, value, comment (TASK-6266)

# Test patterns
# packages/ai-parrot/tests/human/test_tool_severity.py:21/38 — _make_manager(severity_capture) / _make_tool(): capture the HumanInteraction
# packages/ai-parrot/tests/human/test_approval_tool.py        — HumanApprovalTool construction and build_interaction
```

### Does NOT Exist
- ~~`HumanToolInput.comment_mode`~~, ~~`HumanApprovalTool(comment_mode=…)`~~ — this task adds them (query: `grep -nw comment_mode tool.py approval.py` → 0)
- ~~`InteractionResult.interaction_type`~~ — the result does not know its interaction type; the dict shape follows the value type (see Implementation Notes)
- ~~`InteractionResult.comment`~~ — comments live only on `responses[*].comment`
- ~~a `comment` field in any `HumanApprovalTool` `args_schema`~~ — must stay absent (AC14)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/human/approval.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tool_comments.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/tool.py#HumanToolInput",
    "sym:packages/ai-parrot/src/parrot/human/tool.py#HumanTool._parse_options",
    "sym:packages/ai-parrot/src/parrot/human/tool.py#HumanTool._execute",
    "sym:packages/ai-parrot/src/parrot/human/tool.py#HumanTool._format_result",
    "sym:packages/ai-parrot/src/parrot/human/approval.py#HumanApprovalTool.__init__",
    "sym:packages/ai-parrot/src/parrot/human/approval.py#HumanApprovalTool.build_interaction",
    "sym:packages/ai-parrot/src/parrot/human/approval.py#HumanApprovalTool.format_result"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Shape detection (spec rev 0.3)**: `_format_result` is a static method with no interaction, so the
  dict shape follows the consolidated value — `bool` → APPROVAL shape, anything else → SINGLE_CHOICE
  shape. The manager keeps comments only for those two types (phase 2), so no other type reaches the
  comment branch in production.
- **Deciding comment** = `result.responses[-1].comment`: the last response is the decider today
  (`_persist_result` uses `result.responses[-1]` as "Decided by").
- The comment branch runs only for `InteractionStatus.COMPLETED`, only when some response has a
  comment, and before the `action_metadata["message"]` override (that message still wins, as today).
- Escalated results keep today's wrapping: a dict value becomes `{"escalated": True, "value": <dict>}`.
- An invalid option `"comment"` (e.g. `"always"`) makes `ChoiceOption(...)` raise; `_parse_options`
  already turns `ValueError` into an actionable `HumanTool error: …` string.
- Tests: `PYTHONPATH=packages/ai-parrot/src pytest …`.

### References in Codebase
- `packages/ai-parrot/tests/human/test_tool_severity.py` — capturing the `HumanInteraction` a `HumanTool` call builds.
- `packages/ai-parrot/tests/human/test_approval_tool.py` — `HumanApprovalTool` fixtures.

---

## Implementation Blueprint

### Steps (in order)
1. Import `CommentMode` in `tool.py` and `CommentEnforcement`, `CommentMode` in `approval.py` — *why*: reuse TASK-6266's aliases instead of repeating the Literals.
2. Add `HumanToolInput.comment_mode` as the last field and extend the `options` description — *why*: the LLM can only use what the schema describes (G8).
3. Parse the option `"comment"` and pass `comment_mode` to the interaction — *why*: AC14.
4. Add the comment branch to `_format_result` — *why*: AC13, compat when no comment.
5. Wire the three constructor arguments through `HumanApprovalTool` and add the suffix — *why*: AC14, AC15.
6. Write the tests, run the Validation Commands, `ruff check` the touched files.

### `packages/ai-parrot/src/parrot/human/tool.py` (MODIFY)
```python
# occurrences: 1 — the `from .models import (` block (verified: tool.py:12): add one name, alphabetically
from .models import (
    ChoiceOption,
    CommentMode,
    HumanInteraction,
    # … the existing names stay as they are …
)
```
```python
# occurrences: 1 (verified: grep -c '            "without inventing a free-text reply."' tool.py)
# REPLACE the line `            "without inventing a free-text reply."` (verified: tool.py:83) with:
            "without inventing a free-text reply. For single_choice, a dict may add "
            "'comment': 'optional' | 'required' to ask for a reason when that option is chosen."
```
```python
# occurrences: 1 (verified: grep -c 'class HumanTool(AbstractTool):' tool.py)
# BEFORE — insert above `class HumanTool(AbstractTool):` (verified: tool.py:145), as the LAST field of
#          HumanToolInput (indent 4; keep two blank lines before `class HumanTool`)
    comment_mode: CommentMode = Field(
        default="none",
        description=(
            "approval only: ask the human for a comment/reason with the decision. "
            "'optional' shows a comment box; 'required_on_reject' demands a reason when rejecting; "
            "'required' demands one for any decision. The comment comes back as data in the result."
        ),
    )
```
```python
# occurrences: 1 (verified: grep -c '                        description=opt.get("description"),' tool.py)
# AFTER — insert below `                        description=opt.get("description"),` (verified: tool.py:242)
                        comment=opt.get("comment") or "none",
```
```python
# occurrences: 1 (verified: grep -c '        raw_severity: str = kwargs.get("severity", "normal")' tool.py)
# AFTER — insert below that line (verified: tool.py:271)
        comment_mode: str = kwargs.get("comment_mode", "none")
```
```python
# occurrences: 1 (verified: grep -c '                severity=severity_enum,' tool.py)
# AFTER — insert below `                severity=severity_enum,` (verified: tool.py:332)
                comment_mode=comment_mode,
```
```python
# Inside _format_result (verified: tool.py:381). Occurrences of the anchor `        value = result.consolidated_value`: 1
# (verified: grep -c, at tool.py:400).
# AFTER — insert below `        value = result.consolidated_value`, BEFORE the action_metadata["message"] override:
        if (
            result.status == InteractionStatus.COMPLETED
            and value is not None
            and any(response.comment for response in result.responses)
        ):
            # FEAT-996: decision + deciding comment + every vote's comment. The shape follows the value
            # type because a static method has no interaction to read the type from (spec rev 0.3).
            decider = result.responses[-1]
            key = "approved" if isinstance(value, bool) else "choice"
            value = {
                key: value,
                "comment": decider.comment,
                "comments": [
                    {"respondent": response.respondent, key: response.value, "comment": response.comment}
                    for response in result.responses
                ],
            }
```
**Why**: spec §3 M4 skeleton. Without a comment the function is byte-for-byte today's (AC13). The
dict then flows through the existing `if not result.escalated: return value` and the existing
escalated wrapping. FILL IN: update the `_format_result` docstring with one sentence describing the
comment shapes — bounded by the skeleton docstring.

### `packages/ai-parrot/src/parrot/human/approval.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    EscalationPolicy,' approval.py)
# BEFORE — insert above `    EscalationPolicy,` (verified: approval.py:14), inside `from .models import (`
    CommentEnforcement,
    CommentMode,
```
```python
# occurrences: 1 (verified: grep -c '        source_agent: Optional\[str\] = None,' approval.py)
# AFTER — insert below `        source_agent: Optional[str] = None,` (verified: approval.py:47)
        comment_mode: CommentMode = "none",
        comment_enforcement: CommentEnforcement = "soft",
        notify_comment: bool = True,
```
```python
# occurrences: 1 (verified: grep -c '            source_agent=source_agent,' approval.py)
# AFTER — insert below `            source_agent=source_agent,` (verified: approval.py:63), inside self._init_kwargs.update(
            comment_mode=comment_mode,
            comment_enforcement=comment_enforcement,
            notify_comment=notify_comment,
```
```python
# occurrences: 1 (verified: grep -c '        self.source_agent = source_agent' approval.py)
# AFTER — insert below `        self.source_agent = source_agent` (verified: approval.py:70)
        self.comment_mode = comment_mode
        self.comment_enforcement = comment_enforcement
        self.notify_comment = notify_comment
```
```python
# occurrences: 1 (verified: grep -c '            source_agent=self.source_agent,' approval.py)
# AFTER — insert below `            source_agent=self.source_agent,` (verified: approval.py:173)
            comment_mode=self.comment_mode,
            comment_enforcement=self.comment_enforcement,
            notify_comment=self.notify_comment,
```
```python
# occurrences: 1 — REPLACE the two outcome lines (verified: approval.py:196–199):
        if result.consolidated_value is True:
            return "[approved] Solicitud aprobada." + HumanApprovalTool._comment_suffix(result)
        if result.consolidated_value is False:
            return "[denied] Solicitud rechazada." + HumanApprovalTool._comment_suffix(result)
```
```python
# AFTER format_result (a private helper; no new public symbol):
    @staticmethod
    def _comment_suffix(result: InteractionResult) -> str:
        """Return `` Motivo: <c1> | <c2>`` for the non-empty comments in vote order, or ``""``."""
        comments = [response.comment for response in result.responses if response.comment]
        return f" Motivo: {' | '.join(comments)}" if comments else ""
```
**Why**: wiring-only arguments are recorded in `_init_kwargs` like every other constructor argument,
so copies of the tool keep them; `args_schema` is untouched (AC14). FILL IN: document the three new
arguments in the `__init__` docstring — bounded by spec G8.

### `packages/ai-parrot/tests/human/test_tool_comments.py` (CREATE)
```python
"""FEAT-996: comment configuration and output of HumanTool / HumanApprovalTool."""
from __future__ import annotations

import pytest

from parrot.human.approval import HumanApprovalTool
from parrot.human.models import HumanResponse, InteractionResult, InteractionStatus, InteractionType
from parrot.human.tool import HumanTool


def _result(*responses: HumanResponse, value, escalated: bool = False) -> InteractionResult:
    return InteractionResult(
        interaction_id="i1",
        status=InteractionStatus.COMPLETED,
        responses=list(responses),
        consolidated_value=value,
        escalated=escalated,
    )


def _vote(respondent: str, value, comment=None, kind=InteractionType.APPROVAL) -> HumanResponse:
    return HumanResponse(interaction_id="i1", respondent=respondent, response_type=kind, value=value, comment=comment)


def test_human_tool_compat_without_comment() -> None:
    """Returns the bare bool / key exactly as today when no response has a comment."""
    assert HumanTool._format_result(_result(_vote("a", False), value=False)) is False
    # FILL IN: SINGLE_CHOICE key "ok" (kind=InteractionType.SINGLE_CHOICE) returns "ok" — AC13


def test_human_tool_dict_with_comment() -> None:
    """APPROVAL and SINGLE_CHOICE dict shapes, including comments; escalated wrapping preserved."""
    # FILL IN: approval 2 votes (one comment) → {"approved": False, "comment": <last vote's>, "comments": [2 items]};
    #          single choice → "choice" key; escalated=True → {"escalated": True, "value": <dict>} — AC13


async def test_human_tool_parses_comment_settings() -> None:
    """comment_mode and option comment reach HumanInteraction."""
    # FILL IN: capture the interaction as tests/human/test_tool_severity.py::_make_manager does; call the tool with
    #          interaction_type="approval", comment_mode="required_on_reject"; and with single_choice options
    #          [{"key": "issues", "label": "Issues found", "comment": "required"}, "OK"] → options[0].comment == "required";
    #          an option comment "always" returns a "HumanTool error:" string — AC14


def test_approval_tool_wires_comment_mode() -> None:
    """Constructor args reach build_interaction and are absent from args_schema."""
    # FILL IN: HumanApprovalTool(..., comment_mode="required", comment_enforcement="strict", notify_comment=False)
    #          → build_interaction(None, **args) carries all three; "comment_mode" not in args_schema.model_fields — AC14


@pytest.mark.parametrize(
    ("value", "prefix"),
    [(True, "[approved] Solicitud aprobada."), (False, "[denied] Solicitud rechazada.")],
)
def test_approval_format_result_reason(value: bool, prefix: str) -> None:
    """' Motivo: a | b' is appended when comments exist; unchanged otherwise."""
    with_comments = _result(_vote("a", value, "a"), _vote("b", value), _vote("c", value, "b"), value=value)
    assert HumanApprovalTool.format_result(with_comments) == f"{prefix} Motivo: a | b"
    assert HumanApprovalTool.format_result(_result(_vote("a", value), value=value)) == prefix
```

### FILL IN checklist
- [ ] `tool.py::HumanTool._format_result` docstring — one sentence on the comment shapes
- [ ] `approval.py::HumanApprovalTool.__init__` docstring — the three wiring arguments
- [ ] `test_tool_comments.py` — every `# FILL IN` body; bounded by AC13, AC14, AC15

---

## Acceptance Criteria

- [ ] Spec AC13: `HumanTool` returns today's value when no response has a comment; otherwise the
      APPROVAL / SINGLE_CHOICE dict shapes above; escalated wrapping preserved.
- [ ] Spec AC14: `HumanToolInput.comment_mode` and option `comment` reach the interaction;
      `HumanApprovalTool` takes `comment_mode` / `comment_enforcement` / `notify_comment` as constructor
      arguments, absent from its `args_schema`.
- [ ] Spec AC15: `HumanApprovalTool.format_result` appends ` Motivo: …` when comments exist.
- [ ] `test_approval_tool.py` and `test_tool_severity.py` pass unchanged.
- [ ] `ruff check` clean on `tool.py`, `approval.py` and the new test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_tool_comments.py -q`
- `pytest packages/ai-parrot/tests/human/test_approval_tool.py -q`
- `pytest packages/ai-parrot/tests/human/test_tool_severity.py -q`

---

## Test Specification

See the test block in the Implementation Blueprint: it covers the spec §4 M4 tests
(`test_human_tool_compat_without_comment`, `test_human_tool_dict_with_comment`,
`test_human_tool_parses_comment_settings`, `test_approval_tool_wires_comment_mode`,
`test_approval_format_result_reason`).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug reject-reason-adaptive-card --feature-id FEAT-996`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6266 must be `"done"` in `sdd/tasks/index/reject-reason-adaptive-card.json`
4. **Verify the Codebase Contract** — re-run `grep -c` for every anchor before editing
5. **Update status** in the per-spec index → `"in-progress"`
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6268 reject-reason-adaptive-card verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6268
- Feature: reject-reason-adaptive-card
- Implementation SHA: bab6e6848da08fee50992724dac6c2a8b754bdc7
- Closed at (UTC): 2026-12-09T12:56:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 389s · Tokens: n/a |
