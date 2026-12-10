# TASK-6269: Web payload and respond endpoint — comment contract for the external frontend

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6266
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7. The web frontend that renders `hitl:question` lives outside this repository
(spec Non-Goals; the consumer team builds the UI after merge, §8 Q2). This task delivers the backend
half of the contract:

- the `hitl:question` payload advertises `comment_mode`, `comment_enforcement`, `comment_max_length`
  and a per-option `comment` (AC23);
- `POST /api/v1/agents/hitl/respond` accepts `comment` and passes it to the manager, and a strict
  refusal (`HitlCommentRequired`) answers **422** `{"error": "comment_required", "interaction_id": …}`
  (AC24). The refusal is raised by the manager in phase 2 (M2); this task maps it.

---

## Scope

**Ladder**: R6 · reuses `_build_question_payload` (channels/web.py:169), `HITLResponseBody` (web_hitl.py:254), `HumanResponse(...)` (web_hitl.py:426), error mapping (web_hitl.py:437) · est. 25 LOC

- Add the three comment keys to the `hitl:question` payload and `"comment"` to every option dict
  (including the escalate affordance, as `"none"`, so every option has the same keys).
- Add `HITLResponseBody.comment` and pass it to `HumanResponse`.
- Map `HitlCommentRequired` to 422 before the existing `HitlAuditUnavailable` → 503 branch.
- Write `packages/ai-parrot/tests/human/test_web_hitl_comments.py`.

**NOT in scope**:
- Raising `HitlCommentRequired` (manager, phase 2) and normalizing the comment (manager, phase 2).
- Any frontend code (external).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/channels/web.py` | MODIFY | payload comment keys + per-option `comment` |
| `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` | MODIFY | `HITLResponseBody.comment`, `comment=` pass-through, 422 mapping |
| `packages/ai-parrot/tests/human/test_web_hitl_comments.py` | CREATE | unit tests |
| `packages/ai-parrot/tests/human/test_web_channel.py` | MODIFY | amendment (spec AC1 note / AC23): in `test_web_channel_send_single_choice` (line ~56) add `"comment": "none"` to both expected option dicts — the ONLY change in this file |

---

## Codebase Contract (Anti-Hallucination)

Verified at `a0e824922a` (origin/dev). TASK-6266 adds the names marked *(TASK-6266)*.

### Verified Imports
```python
from parrot.human.channels.web import WebHumanChannel                       # channels/web.py
from parrot.handlers.web_hitl import HITLResponseHandler, HITLResponseBody   # ai-parrot-server web_hitl.py:310/254
from parrot.human import set_default_human_manager, get_default_human_manager
from parrot.human.models import HitlCommentRequired, COMMENT_MAX_LENGTH, ChoiceOption, HumanInteraction, InteractionType  # (TASK-6266 for the first two)
# channels/web.py:20  — from ..models import HumanInteraction, HumanResponse, InteractionType
# web_hitl.py:43      — from ..human.journal import HitlAuditUnavailable
# web_hitl.py:44      — from ..human.models import HumanResponse, InteractionType
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/channels/web.py
def _build_question_payload(self, interaction: HumanInteraction) -> Dict[str, Any]:   # line 169
    # payload dict … "source_agent": interaction.source_agent, "deadline": deadline,   line 196 (last key)
    # options: {"key": opt.key, "label": opt.label, "description": opt.description,}  line 205
    # escalate affordance: {"key": ESCALATE_OPTION_KEY, "label": "↑ Escalar", "description": None,}  line 218–221

# packages/ai-parrot-server/src/parrot/handlers/web_hitl.py
class HITLResponseBody(BaseModel):          # line 254 — docstring Attributes end with
    #   `        response_id: Optional stable source response identifier.`   line 263
    response_id: str | None = Field(        # line 282
        default=None,
        description="Stable source response identifier for retry deduplication.",   # line 284
    )
class HITLResponseHandler(BaseView):        # line 310
    async def post(self) -> web.Response:   # line 323
        # response = HumanResponse(..., value=body.value,)   line 426–433 (value= at line 432)
        # try: await manager.receive_response(response)
        # except HitlAuditUnavailable as exc:   → 503      line 437
        # except Exception as exc:             → 500

# Test patterns
# packages/ai-parrot/tests/human/test_web_channel.py:10   — fake_socket_manager fixture; WebHumanChannel(socket_manager=…)
# packages/ai-parrot/tests/handlers/test_web_hitl_reject.py:39/54/175 — mock_manager fixture, _make_request(), 503 test
```

### Does NOT Exist
- ~~`HITLResponseBody.comment`~~ — this task adds it (today an extra `comment` key is ignored by pydantic)
- ~~a 422 branch in `HITLResponseHandler.post`~~ — this task adds it
- ~~a `hitl:question` consumer in this repository~~ — the frontend is external
- ~~`HitlCommentRequired` raised anywhere today~~ — the manager raises it in phase 2; tests use `AsyncMock(side_effect=HitlCommentRequired(...))`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/channels/web.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/web_hitl.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_web_hitl_comments.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/human/test_web_channel.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/channels/web.py#WebHumanChannel._build_question_payload",
    "sym:packages/ai-parrot-server/src/parrot/handlers/web_hitl.py#HITLResponseBody",
    "sym:packages/ai-parrot-server/src/parrot/handlers/web_hitl.py#HITLResponseHandler.post"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Validation at the trust boundary stays in the manager (spec Decisions `comment-enforcement-in-manager`):
  the endpoint passes the raw `comment` through; the manager strips, cuts at 1000 and enforces.
  Typing it as `Optional[str]` here only rejects non-string JSON, through the existing body-validation
  branch (`HITLResponseBody(**raw)` failure → 400, verified: web_hitl.py:356–365).
- The 422 branch must come **before** `except HitlAuditUnavailable` and before the generic `except Exception`.
- `HitlCommentRequired` is a `ValueError`; it is unrelated to `HitlAuditUnavailable`.
- Tests need both packages: `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest …`.

### References in Codebase
- `packages/ai-parrot/tests/handlers/test_web_hitl_reject.py:175` — `test_audit_failure_is_retryable_503`: copy its shape for the 422 test (copy the helpers; do not import from another test module).

---

## Implementation Blueprint

### Steps (in order)
1. Add `COMMENT_MAX_LENGTH` to `channels/web.py`'s models import and the payload keys — *why*: AC23.
2. Add `comment` to `HITLResponseBody`, the docstring and the `HumanResponse(...)` call — *why*: AC24.
3. Add the 422 `except` branch — *why*: AC24; strict refusals must not become 500s.
4. Write the tests, run the Validation Commands, `ruff check` the touched files.

### `packages/ai-parrot/src/parrot/human/channels/web.py` (MODIFY)
```python
# occurrences: 1 — REPLACE line 20 (verified: web.py:20) with:
from ..models import COMMENT_MAX_LENGTH, HumanInteraction, HumanResponse, InteractionType
```
```python
# occurrences: 1 (verified: grep -c '            "deadline": deadline,' web.py)
# AFTER — insert below `            "deadline": deadline,` (verified: web.py:196)
            "comment_mode": interaction.comment_mode,
            "comment_enforcement": interaction.comment_enforcement,
            "comment_max_length": COMMENT_MAX_LENGTH,
```
```python
# occurrences: 1 (verified: grep -c '                    "description": opt.description,' web.py)
# AFTER — insert below `                    "description": opt.description,` (verified: web.py:205)
                    "comment": opt.comment,
```
```python
# occurrences: 1 (verified: grep -c '                    "description": None,' web.py)
# AFTER — insert below `                    "description": None,` (verified: web.py:220, the escalate affordance)
                    "comment": "none",
```

### `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` (MODIFY)
```python
# occurrences: 1 — REPLACE line 44 (verified: web_hitl.py:44) with:
from ..human.models import HitlCommentRequired, HumanResponse, InteractionType
```
```python
# occurrences: 1 (verified: grep -c '        response_id: Optional stable source response identifier.' web_hitl.py)
# AFTER — insert below that docstring line (verified: web_hitl.py:263)
        comment: Optional rationale for the decision (FEAT-996); the manager normalizes it.
```
```python
# occurrences: 1 (verified: grep -c 'Stable source response identifier for retry deduplication.' web_hitl.py)
# AFTER — insert below the closing `    )` of the response_id Field, i.e. after
#         `        description="Stable source response identifier for retry deduplication.",` (verified: web_hitl.py:284)
#         and the `    )` on the next line
    comment: Optional[str] = Field(
        default=None,
        description="Optional rationale for the decision.",
    )
```
```python
# occurrences: 1 (verified: grep -c '            value=body.value,' web_hitl.py)
# AFTER — insert below `            value=body.value,` (verified: web_hitl.py:432)
            comment=body.comment,
```
```python
# occurrences: 1 (verified: grep -c '        except HitlAuditUnavailable as exc:' web_hitl.py)
# BEFORE — insert above `        except HitlAuditUnavailable as exc:` (verified: web_hitl.py:437)
        except HitlCommentRequired as exc:
            logger.info(
                "HITLResponseHandler: comment required for %s (decision %r)",
                exc.interaction_id,
                exc.decision,
            )
            return web.Response(
                status=422,
                content_type="application/json",
                body=json.dumps({"error": "comment_required", "interaction_id": exc.interaction_id}),
            )
```
**Why**: spec §3 M7 skeleton, verbatim keys and body. FILL IN: none in source.

### `packages/ai-parrot/tests/human/test_web_hitl_comments.py` (CREATE)
```python
"""FEAT-996: web payload comment fields and the respond endpoint's comment handling."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.handlers.web_hitl import HITLResponseHandler
from parrot.human import get_default_human_manager, set_default_human_manager
from parrot.human.channels.web import WebHumanChannel
from parrot.human.models import ChoiceOption, HitlCommentRequired, HumanInteraction, InteractionType

INTERACTION_ID = "iid-996"
RESPONDENT = "user:996"


@pytest.fixture(autouse=True)
def reset_default_manager():
    """Restore the global default manager between tests."""
    original = get_default_human_manager()
    yield
    set_default_human_manager(original)


@pytest.fixture
def mock_manager():
    """Mock manager (pattern: tests/handlers/test_web_hitl_reject.py::mock_manager)."""
    # FILL IN: copy the fixture body from test_web_hitl_reject.py (is_valid_respondent, receive_response,
    #          get_result, has_pending as a sync MagicMock, _pending_futures keyed by INTERACTION_ID)


def _make_request(body: dict, user_id: str = RESPONDENT) -> MagicMock:
    request = MagicMock()
    request.json = AsyncMock(return_value=body)
    request.session = {"user_id": user_id}
    return request


def test_web_payload_comment_fields() -> None:
    """Payload and options carry the comment fields (AC23)."""
    # FILL IN: WebHumanChannel(socket_manager=MagicMock())._build_question_payload(HumanInteraction(
    #          question="?", interaction_type=InteractionType.SINGLE_CHOICE, comment_enforcement="strict",
    #          options=[ChoiceOption(key="issues", label="Issues", comment="required")]))
    #          → comment_mode "none", comment_enforcement "strict", comment_max_length 1000, options[0]["comment"] "required"


async def test_web_respond_passes_comment(mock_manager) -> None:
    """The body comment reaches the manager (AC24)."""
    # FILL IN: post {"interaction_id": INTERACTION_ID, "value": False, "response_type": "approval",
    #          "comment": "over budget"} → 200 and the HumanResponse passed to receive_response has comment "over budget"


async def test_web_respond_comment_required_422(mock_manager) -> None:
    """HitlCommentRequired → 422 {"error": "comment_required"} (AC24)."""
    mock_manager.receive_response = AsyncMock(side_effect=HitlCommentRequired(INTERACTION_ID, False))
    # FILL IN: set_default_human_manager(mock_manager); post a reject without comment;
    #          assert status 422 and json body {"error": "comment_required", "interaction_id": INTERACTION_ID}
```

### FILL IN checklist
- [ ] `test_web_hitl_comments.py` — the `mock_manager` fixture body and every test body; bounded by AC23, AC24

---

## Acceptance Criteria

- [ ] Spec AC23: the `hitl:question` payload carries `comment_mode`, `comment_enforcement`,
      `comment_max_length` and a per-option `comment`.
- [ ] Spec AC24: `POST /api/v1/agents/hitl/respond` accepts `comment` and passes it to the manager;
      `HitlCommentRequired` returns 422 with `{"error": "comment_required"}`.
- [ ] Existing web suites pass (`test_web_channel.py`, `test_web_hitl.py`, `test_web_hitl_reject.py`); `test_web_channel.py` only with the AC23 `"comment": "none"` update in `test_web_channel_send_single_choice`.
- [ ] `ruff check` clean on `channels/web.py`, `handlers/web_hitl.py` and the new test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_web_hitl_comments.py -q`
- `pytest packages/ai-parrot/tests/human/test_web_channel.py -q`
- `pytest packages/ai-parrot/tests/human/test_web_hitl.py -q`
- `pytest packages/ai-parrot/tests/handlers/test_web_hitl_reject.py -q`

---

## Test Specification

See the test block in the Implementation Blueprint: it covers the spec §4 M7 tests
(`test_web_payload_comment_fields`, `test_web_respond_passes_comment`, `test_web_respond_comment_required_422`).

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
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6269 reject-reason-adaptive-card verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6269
- Feature: reject-reason-adaptive-card
- Implementation SHA: f538a6e21da12bc86412ffb4a2b5c4c23c386edd
- Closed at (UTC): 2026-12-09T13:26:20+00:00
- Fix commits: f538a6e21da12bc86412ffb4a2b5c4c23c386edd

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (a1 agy, a2 gpt-5.6-sol stopped on contract conflict, then amended; a3 merged) · Duration: 379s (a3) · Tokens: n/a |
## Amendment (2026-12-09, decision A)

The first two dispatches stopped on a contract conflict: the uniform per-option `comment` key breaks the exact-dict assertion in `test_web_channel_send_single_choice`. Resolution:

1. `packages/ai-parrot/tests/human/test_web_channel.py` is now in scope (MODIFY, also in Complexity Contract targets). The only change: add `"comment": "none"` to both expected option dicts in `test_web_channel_send_single_choice` (line ~56). The web `hitl:question` payload is data, so additive keys are not a behaviour change (see spec AC1 note). The "suite passes unchanged" acceptance item applies to every OTHER test in `test_web_channel.py`, `test_web_hitl.py`, `test_web_hitl_reject.py`.
2. `HITLResponseHandler.post` docstring (`web_hitl.py` ~323-332) must also document the 422 `comment_required` response alongside 200/400/404/503.
