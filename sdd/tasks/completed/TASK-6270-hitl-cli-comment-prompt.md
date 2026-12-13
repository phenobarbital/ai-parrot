# TASK-6270: CLI comment prompt

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6266
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8. The interactive CLI channel asks for the comment right after the decision, when
the decision's requirement is not `none` (AC25). Under `comment_enforcement="strict"` with a
required comment it re-prompts until the text is non-empty, so a CLI user never submits a decision
the manager would refuse. If the manager still refuses (`HitlCommentRequired`, phase 2 — e.g. input
closed mid-prompt), the channel reports it and leaves the interaction pending instead of crashing.

---

## Scope

**Ladder**: R7 · reuses `_capture_response` (channels/cli.py:266), `rich.prompt.Prompt` (cli.py:37), `HumanResponse(...)` (cli.py:133) · est. 30 LOC

- Add `CLIHumanChannel._prompt_comment(interaction, value)`.
- Call it in `CLIHumanChannel.send_interaction` after the decision is captured and pass the result as
  `HumanResponse(comment=…)`.
- Catch `HitlCommentRequired` around the response callback: print a warning, keep the interaction pending.
- Write `packages/ai-parrot/tests/human/channels/test_cli_comments.py`.

**NOT in scope**:
- `CLIDaemonHumanChannel` (cli.py:473): unchanged.
- Normalizing or enforcing the comment server-side: the manager (phase 2).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/channels/cli.py` | MODIFY | `_prompt_comment`, call site, `HumanResponse(comment=)`, refusal handling |
| `packages/ai-parrot/tests/human/channels/test_cli_comments.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `a0e824922a` (origin/dev). TASK-6266 adds the names marked *(TASK-6266)*.

### Verified Imports
```python
from parrot.human.channels.cli import CLIHumanChannel                     # channels/cli.py:45
from parrot.human.models import HumanInteraction, InteractionType, ChoiceOption
from parrot.human.models import HitlCommentRequired, comment_requirement   # (TASK-6266)
# cli.py:18  — import asyncio
# cli.py:21  — from typing import Any, Awaitable, Callable, Dict, List, Optional
# cli.py:27  — from ..models import (   HumanInteraction, HumanResponse, InteractionType (line 30), )
# cli.py:33–42 — try: … from rich.prompt import Prompt, Confirm (line 37) … HAS_RICH = True / except ImportError: HAS_RICH = False
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/channels/cli.py
class CLIHumanChannel(HumanChannel):                          # line 45
    def __init__(self, console: Optional[Any] = None, prompt_prefix: str = "🧑 Human", …,
                 input_timeout: Optional[int] = None, …)      # line 67; self.console = console or Console()  line 80
    async def send_interaction(self, interaction, recipient)  # line 100
        # response_value = await self._capture_response(interaction)   (wrapped in try: asyncio.TimeoutError / EOFError, KeyboardInterrupt)
        # if response_value is None:                                    line 129
        #     return True
        # response = HumanResponse(interaction_id=…, response_id=str(uuid4()), delivery_id=…, respondent=recipient,
        #     response_type=interaction.interaction_type, value=response_value, timestamp=…,
        #     metadata={"channel": "cli", "terminal": True},)            line 133–142 (metadata= at line 141)
        # if self._response_callback:                                    line 144 (same text also at line 600, in CLIDaemonHumanChannel)
        #     await self._response_callback(response)                    line 145
    async def _capture_response(self, interaction) -> Optional[Any]   # line 266 — all input via run_in_executor
    async def _prompt_approval(self, interaction) -> bool              # line 298 — loop.run_in_executor(None, lambda: Confirm.ask(...))
```

### Does NOT Exist
- ~~`CLIHumanChannel._prompt_comment`~~ — this task adds it (query: `grep -n comment channels/cli.py` → 0)
- ~~a comment prompt in `CLIDaemonHumanChannel`~~ — out of scope
- ~~`Prompt.ask(..., required=True)`~~ — rich's `Prompt.ask` has no "required" flag; strictness is the loop below

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/channels/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/channels/test_cli_comments.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/channels/cli.py#CLIHumanChannel",
    "sym:packages/ai-parrot/src/parrot/human/channels/cli.py#CLIHumanChannel.send_interaction",
    "sym:packages/ai-parrot/src/parrot/human/channels/cli.py#CLIHumanChannel._prompt_approval"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Blocking input runs in the executor, like every existing prompt (`loop.run_in_executor`) — never call
  `Prompt.ask` on the event loop thread.
- Prompt wording is fixed by the spec skeleton: `"Reason"` when the requirement is `required`,
  `"Comment (optional)"` otherwise, with `default=""`.
- Strict loop: only `requirement == "required"` **and** `interaction.comment_enforcement == "strict"`
  re-prompts; every other case accepts an empty answer as "no comment" (`None`).
- `EOFError` / `KeyboardInterrupt` during the comment prompt → return `None` (the decision is still
  submitted; under strict the manager refuses and the handler below reports it).
- Tests: `PYTHONPATH=packages/ai-parrot/src pytest …`; patch `parrot.human.channels.cli.Prompt.ask`.

### References in Codebase
- `packages/ai-parrot/src/parrot/human/channels/cli.py:298` — `_prompt_approval`: executor pattern.

---

## Implementation Blueprint

### Steps (in order)
1. Import `HitlCommentRequired` and `comment_requirement` — *why*: the requirement helper decides whether to ask (AC25).
2. Add `_prompt_comment` above `_prompt_approval` — *why*: keep the prompts together.
3. Call it after the `response_value is None` guard, pass `comment=` to `HumanResponse` — *why*: the comment travels with the decision (G3).
4. Wrap the callback call in `send_interaction` — *why*: a strict refusal must not crash the CLI.
5. Write the tests, run the Validation Commands, `ruff check` the touched files.

### `packages/ai-parrot/src/parrot/human/channels/cli.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    InteractionType,' cli.py)
# AFTER — insert below `    InteractionType,` (verified: cli.py:30), inside `from ..models import (`
    HitlCommentRequired,
    comment_requirement,
```
```python
# occurrences: 1 (verified: grep -c '        if response_value is None:' cli.py)
# AFTER — insert below the guard (verified: cli.py:129–130):
#         if response_value is None:
#             return True
        comment = await self._prompt_comment(interaction, response_value)
```
```python
# occurrences: 1 (verified: grep -c '            metadata={"channel": "cli", "terminal": True},' cli.py)
# AFTER — insert below `            metadata={"channel": "cli", "terminal": True},` (verified: cli.py:141)
            comment=comment,
```
```python
# occurrences: 2 for `        if self._response_callback:` (cli.py:144 and :600) — disambiguate: replace ONLY the one in
# CLIHumanChannel.send_interaction, directly below the `HumanResponse(...)` call (lines 144–145):
        if self._response_callback:
            try:
                await self._response_callback(response)
            except HitlCommentRequired:
                self.console.print(
                    "\n⚠️ [yellow]A reason is required for this decision; the request is still pending.[/yellow]\n"
                )
                return True
```
```python
# occurrences: 1 (verified: grep -c '    async def _prompt_approval(' cli.py)
# BEFORE — insert above `    async def _prompt_approval(` (verified: cli.py:298)
    async def _prompt_comment(self, interaction: HumanInteraction, value: Any) -> Optional[str]:
        """Ask for the comment of one decision (FEAT-996).

        Args:
            interaction: The interaction being answered.
            value: The decision just captured.

        Returns:
            The trimmed comment, or ``None`` when none is asked for or none was given.
        """
        requirement = comment_requirement(interaction, value)
        if requirement == "none":
            return None
        label = "Reason" if requirement == "required" else "Comment (optional)"
        strict = requirement == "required" and interaction.comment_enforcement == "strict"
        loop = asyncio.get_event_loop()
        while True:
            try:
                text = await loop.run_in_executor(None, lambda: Prompt.ask(label, default=""))
            except (EOFError, KeyboardInterrupt):
                return None
            text = (text or "").strip()
            if text or not strict:
                return text or None
            self.console.print("[yellow]A reason is required.[/yellow]")
```
**Why this shape**: spec §3 M8 skeleton. The manager strips and cuts the comment again (phase 2);
stripping here only makes the strict loop's "non-empty" test match the manager's.

### `packages/ai-parrot/tests/human/channels/test_cli_comments.py` (CREATE)
```python
"""FEAT-996: CLI comment prompt."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from parrot.human.channels.cli import CLIHumanChannel
from parrot.human.models import HitlCommentRequired, HumanInteraction, InteractionType


def _approval(mode: str, enforcement: str = "soft") -> HumanInteraction:
    return HumanInteraction(
        question="Approve?",
        interaction_type=InteractionType.APPROVAL,
        comment_mode=mode,
        comment_enforcement=enforcement,
    )


async def test_cli_prompts_comment_only_when_required_or_optional() -> None:
    """No prompt for 'none'; prompt for optional/required (AC25)."""
    channel = CLIHumanChannel(console=MagicMock())
    with patch("parrot.human.channels.cli.Prompt.ask", return_value="  over budget ") as ask:
        assert await channel._prompt_comment(_approval("none"), False) is None
        ask.assert_not_called()
        assert await channel._prompt_comment(_approval("required_on_reject"), False) == "over budget"
    # FILL IN: optional mode with an empty answer returns None and prompts once — AC25


async def test_cli_strict_reprompts_until_non_empty() -> None:
    """Strict + required re-prompts until the answer is non-empty (AC25)."""
    # FILL IN: Prompt.ask side_effect ["", "   ", "reason"] → returns "reason" after 3 calls


async def test_cli_strict_refusal_keeps_pending() -> None:
    """A HitlCommentRequired from the callback is reported, not raised."""
    # FILL IN: patch channel._capture_response → False and channel._prompt_comment → None;
    #          register AsyncMock(side_effect=HitlCommentRequired("i1", False)) as the response callback;
    #          send_interaction returns True and the console printed the warning
```

### FILL IN checklist
- [ ] `test_cli_comments.py` — every `# FILL IN` body; bounded by AC25

---

## Acceptance Criteria

- [ ] Spec AC25: the CLI prompts for a comment only when the requirement is not none, and re-prompts in
      strict mode until it is non-empty.
- [ ] `HumanResponse.comment` carries the prompt's answer (or `None`).
- [ ] A `HitlCommentRequired` from the callback is reported and `send_interaction` returns `True`.
- [ ] `ruff check` clean on `channels/cli.py` and the new test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/channels/test_cli_comments.py -q`

---

## Test Specification

See the test block in the Implementation Blueprint (spec §4 M8: `test_cli_prompts_comment`).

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
9. **Close the task** with `parrot sdd task close TASK-6270 reject-reason-adaptive-card verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6270
- Feature: reject-reason-adaptive-card
- Implementation SHA: 85f86a250c0ce7a38c062a36199a7406ca889ab6
- Closed at (UTC): 2026-12-09T13:00:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 108s · Tokens: 84506/7381 |
