# TASK-6109: Public errors bypass the model fallback (M7)

**Feature**: FEAT-973 — AgentTalk stream failure contract — typed errors and turns that outlive the client
**Spec**: `sdd/specs/agenttalk-stream-failure-contract.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6107
**Assigned-to**: unassigned

---

## Context

Spec §2 "Model fallback", §3 Module 7, Q8 (accepted). With a resilience policy the bot switches to the
secondary model on any exception except `CancelledError` / `BudgetError` (`should_switch_on`,
`abstract.py:1651`), and contrastive mode returns the surviving branch's answer
(`model_switching.py:218`). A `PublicAgentError` would be replaced by another model's text and never
reach the client. This task makes both paths let it through.

---

## Scope

**Ladder**: R6 · reuses `should_switch_on` (`abstract.py:1651`, body `:1653`, call sites `:1497`, `:1587`), contrastive `BudgetError` loop (`model_switching.py:191-198`), `find_public_error` (TASK-6107) · est. ~8 LOC

- `AbstractBot.should_switch_on`: also return False when `find_public_error(error)` is not None.
- `ModelSwitchingMixin._contrastive_call`: after the `BudgetError` loop, re-raise the first branch
  result (primary first) for which `find_public_error` is not None.
- Tests in the three existing resilience / switching test files.

**NOT in scope**: `finish_turn_on_disconnect` on `AbstractBot` (TASK-6112 — same file, runs later),
`ask_stream` (TASK-6108), any AgentTalk code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `should_switch_on` guard |
| `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` | MODIFY | contrastive re-raise |
| `packages/ai-parrot/tests/bots/test_resilience_policy.py` | MODIFY | non-streaming fallback tests |
| `packages/ai-parrot/tests/bots/test_resilience_stream.py` | MODIFY | streaming fallback test |
| `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` | MODIFY | contrastive test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from ..exceptions import ConfigError                          # verified: bots/abstract.py:27 → extend to `ConfigError, find_public_error`
from ...core.exceptions import BudgetError                    # verified: bots/mixins/model_switching.py:50 → add `from ...exceptions import find_public_error` next to it
from parrot.exceptions import PublicAgentError                # created by TASK-6107 (tests)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
async def execute_llm_call(self, client, method, **llm_kwargs):          # ~1470
    except (asyncio.CancelledError, BudgetError): raise                  # line 1494
    except Exception as primary_err:                                     # line 1496
        if secondary is None or not self.should_switch_on(primary_err): raise   # line 1497
async def execute_llm_stream(...)                                        # before the first chunk:
        if secondary is None or not self.should_switch_on(primary_err): raise   # line 1587
def should_switch_on(self, error: Exception) -> bool:                    # line 1651
    """True for any exception except ``asyncio.CancelledError`` and ``BudgetError``; ``TimeoutError`` switches."""
    return not isinstance(error, (asyncio.CancelledError, BudgetError))  # line 1653

# packages/ai-parrot/src/parrot/bots/mixins/model_switching.py
async def _contrastive_call(self, client, method, **llm_kwargs):         # line 171 (ask only)
    primary_res, secondary_res = await asyncio.gather(..., return_exceptions=True)
    for _label, _res in (("primary", primary_res), ("secondary", secondary_res)):   # line 191
        if isinstance(_res, BudgetError): ...; raise _res                # line 198
    primary_failed = isinstance(primary_res, BaseException)              # line 200  ← insert before
    ...                                                                  # survivor returned ~218

# Test fakes (verified)
# tests/bots/test_resilience_policy.py: FakeClient(script=[...], label=...) line 17 — an Exception in the script raises;
#   async def _bot(primary, **kw) -> BasicBot line 63; see test_budget_error_never_switches line 144
# tests/bots/test_resilience_stream.py: StreamClient(script) line 13; _collect(bot, client) line 54; _bot(primary, **kw) line 58;
#   see test_stream_secondary_failure_raises_primary_error_and_budget_never_switches line 103 (sets bot._secondary_client)
# tests/bots/test_model_switching_mixin.py: FakeClient(name, model, answer=, error=) line 60; make_bot(mode, primary, secondary) line 135;
#   SECONDARY_OK(); FakeBase borrows the REAL AbstractBot.should_switch_on via _MOVED (lines 23-37); class TestContrastiveMode line 263
```

### Does NOT Exist
- ~~a `PublicAgentError` exclusion in `should_switch_on` or `_contrastive_call`~~ — added here.
- ~~an override of `should_switch_on` in any mixin~~ — only `abstract.py:1651` defines it (`grep -rn should_switch_on packages/ai-parrot/src`).
- ~~contrastive mode for streaming~~ — `_contrastive_call` runs for `method == "ask"` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/model_switching.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_resilience_policy.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_resilience_stream.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_model_switching_mixin.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.should_switch_on",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/model_switching.py#ModelSwitchingMixin._contrastive_call"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Import `find_public_error` in both source files — *why*: the one chain walk, which already applies the Q5 typed-reply precedence.
2. Change `should_switch_on` — *why*: both call sites re-raise when it returns False (no call-site edits needed).
3. Add the contrastive re-raise before `primary_failed` — *why*: same treatment as `BudgetError`; primary checked first so the order is deterministic.
4. Append the tests — *why*: AC22.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        return not isinstance(error, (asyncio.CancelledError, BudgetError))' packages/ai-parrot/src/parrot/bots/abstract.py)
# REPLACE the body line of `def should_switch_on(self, error: Exception) -> bool:` (verified: abstract.py:1651, body :1653)
        return not isinstance(error, (asyncio.CancelledError, BudgetError)) and find_public_error(error) is None
```
Also extend line 27 to `from ..exceptions import ConfigError, find_public_error` and append to the
docstring: "A ``PublicAgentError`` (direct or wrapped) never switches (FEAT-973)."
**Why**: one expression keeps the call sites untouched.

### `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        primary_failed = isinstance(primary_res, BaseException)' packages/ai-parrot/src/parrot/bots/mixins/model_switching.py)
# BEFORE — insert above `        primary_failed = isinstance(primary_res, BaseException)` (verified: model_switching.py:200)
        # FEAT-973 M7: a public error is the agent's answer to the client — never replaced by the other branch.
        for _res in (primary_res, secondary_res):
            if isinstance(_res, BaseException) and find_public_error(_res) is not None:
                raise _res
```
Add `from ...exceptions import find_public_error` next to line 50.
**Why**: mirrors the `BudgetError` loop just above it (lines 191-198).

### Tests (MODIFY — append to each file)
```python
# tests/bots/test_resilience_policy.py — append; add `from parrot.exceptions import PublicAgentError`
def test_should_switch_on_public_error():
    # FILL IN: build a bot via the module's helpers (or call AbstractBot.should_switch_on on a minimal instance);
    #          PublicAgentError(...) → False; RuntimeError raised `from` a PublicAgentError → False;
    #          RuntimeError("x") → True — bounded by AC22
    ...


async def test_fallback_does_not_absorb_public_error():
    primary = FakeClient([PublicAgentError("Quota", code="quota")])
    secondary = FakeClient(["nope"])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(PublicAgentError):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert secondary.asks == []


# tests/bots/test_resilience_stream.py — append; add `from parrot.exceptions import PublicAgentError`
async def test_stream_fallback_does_not_absorb_public_error():
    primary = StreamClient([PublicAgentError("Quota", code="quota")])
    other = StreamClient(["nope"])
    bot = _bot(primary, resilience=ResiliencePolicy(secondary_llm=other))
    bot._secondary_client = other
    with pytest.raises(PublicAgentError):
        await _collect(bot, primary)
    assert other.streams == 0


# tests/bots/test_model_switching_mixin.py — append inside or after class TestContrastiveMode
    @pytest.mark.asyncio
    async def test_contrastive_reraises_public_error(self):
        # FILL IN: primary FakeClient(..., error=PublicAgentError("Quota", code="quota")), secondary answer=SECONDARY_OK();
        #          make_bot(ModelSwitchMode.CONTRASTIVE, ...); execute_llm_call(primary, "ask", prompt="hi") raises
        #          PublicAgentError (no survivor answer) — bounded by AC22
        ...
```
**Why**: reuse each file's own fakes (spec §4 Test Data); the spec names `test_fallback_does_not_absorb_public_error`
for both modes — the streaming half lives in the stream file under the suffixed name above.

### FILL IN checklist
- [ ] `test_should_switch_on_public_error` body
- [ ] `test_contrastive_reraises_public_error` body (match the class's `@pytest.mark.asyncio` style)

---

## Acceptance Criteria

- [ ] AC22 — with a resilience policy a public error propagates without calling the secondary (non-streaming, and streaming before the first chunk); contrastive mode raises it; other exceptions keep today's switching.
- [ ] All existing tests in the three files pass unmodified.
- [ ] `ruff check` clean on the five files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_resilience_policy.py -q`
- `pytest packages/ai-parrot/tests/bots/test_resilience_stream.py -q`
- `pytest packages/ai-parrot/tests/bots/test_model_switching_mixin.py -q`

---

## Test Specification

`test_should_switch_on_public_error`, `test_fallback_does_not_absorb_public_error` (+ streaming variant),
`test_contrastive_reraises_public_error` (spec §4, M7).

---

## Agent Instructions

1. Work in the feature worktree, never on `dev`. TASK-6107 must be `done`.
2. Verify the anchors (grep -c = 1) before editing.
3. Implement; run the Validation Commands; commit only the listed files.
4. Close with `parrot sdd task close TASK-6109 agenttalk-stream-failure-contract verified`; fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: should_switch_on guard + contrastive re-raise; tests in the three files pass.

**Deviations from spec**: none
