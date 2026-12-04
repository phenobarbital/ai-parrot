# TASK-6080: ModelSwitchingMixin delegates fallback mode to AbstractBot

**Feature**: FEAT-968 — Unified LLM resilience policy on AbstractBot (timeout, retry, fallback)
**Spec**: `sdd/specs/abstractbot-resilience-policy.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6079
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8. After TASK-6079, `AbstractBot` owns the secondary client and the fallback. The
mixin keeps its public configuration (`secondary_llm`, `model_switch_mode`, `enable_model_switching`)
and the `contrastive` mode; in `fallback` mode it only translates its configuration into the bot's
`resilience.secondary_llm` and delegates. Net deletion (~−150 LOC). Not delegation-eligible:
backward compatibility of class-attribute and kwarg configuration must be reasoned (AC6).

---

## Scope

**Ladder**: M8 R2 · reuses the M7 symbols on `AbstractBot` · est. ~25 LOC (−150)

- `__init__`: pop the three kwargs as today; AFTER `super().__init__(...)`, when switching is enabled and a
  `secondary_llm` is known (kwarg or class attribute), write it into `self.resilience` (a copy with
  `secondary_llm` set; an explicit `resilience.secondary_llm` wins).
- Add `_fallback_client()`: `None` in contrastive mode or when switching is disabled; else `super()`.
- `execute_llm_call`: contrastive + secondary + `ask` → `_contrastive_call`; otherwise `super()`.
- Delete from the mixin: `post_configure`, `tool_clients`, `should_switch_on`, `_fallback_call`, `cleanup`,
  `_client_info`, `_response_info`, `_client_label`, `_annotate`, `_emit_switch_event`,
  `EVENT_MODEL_SWITCHED`, `_secondary_client`.
- Keep `_contrastive_call`, `_call_secondary`, `_contrastive_entry`, `_response_text` and anything else
  contrastive needs (they now resolve the moved helpers on `AbstractBot` via MRO).
- Update `test_model_switching_mixin.py` only for symbols that moved; add the two M8 rows.

**NOT in scope**: `bots/abstract.py` (TASK-6079 owns it); streaming (TASK-6081).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` | MODIFY | delegation + deletions |
| `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` | MODIFY | moved-symbol wiring + M8 tests |

---

## Codebase Contract (Anti-Hallucination)

Verified against `046725e3ac` (mixin) — `AbstractBot` symbols come from TASK-6079.

### Verified Imports
```python
from ...clients.base import AbstractClient        # verified: model_switching.py:46
from ...core.exceptions import BudgetError        # verified: model_switching.py:47 (still used by _contrastive_call)
from ...exceptions import ConfigError             # verified: model_switching.py:48 (drop if unused after deletions)
from parrot.clients.models import ResiliencePolicy   # TASK-6074 — import lazily inside __init__ if a cycle appears
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/mixins/model_switching.py
class ModelSwitchingMixin:                                       # :59
    enable_model_switching: bool = True                          # :92
    model_switch_mode: ModelSwitchMode = ModelSwitchMode.FALLBACK  # :93
    secondary_llm: Union[str, dict, AbstractClient, None] = None # :94
    EVENT_MODEL_SWITCHED = "model_switched"                      # :97  → delete
    _secondary_client: Optional[AbstractClient] = None           # :100 → delete
    def __init__(self, *args, **kwargs) -> None:                 # :102-111 (sets self._secondary_client = None at :110 → delete that line)
    async def post_configure(self) -> None:                      # :115 → delete
    def tool_clients(self) -> List[AbstractClient]:              # :150 → delete
    def should_switch_on(self, error) -> bool:                   # :166 → delete
    async def execute_llm_call(self, client, method="ask", **llm_kwargs):  # :185 → rewrite
    async def _fallback_call(...)                                # :216 → delete
    async def _contrastive_call(...)                             # :280 → keep (uses self._secondary_client, now on AbstractBot)
    # helpers :431-481 → delete ; cleanup :483 → delete

# packages/ai-parrot/src/parrot/bots/abstract.py (after TASK-6079)
    resilience: Optional[ResiliencePolicy]; _secondary_client; EVENT_MODEL_SWITCHED
    def _fallback_client(self) -> Optional[AbstractClient]
    def should_switch_on(self, error) -> bool
    async def execute_llm_call(self, client, method="ask", **llm_kwargs)
    async def _execute_llm_call_once(self, client, method, **llm_kwargs)
    # plus post_configure / tool_clients / cleanup and the five helpers

# packages/ai-parrot/tests/bots/test_model_switching_mixin.py
    # :19-21 _RealAbstractBot / _get_client / _execute_llm_call borrowed from AbstractBot
    class FakeBase:   # :72 — stub base; TASK-6079 already added resilience=None and _execute_llm_call_once
```

### Does NOT Exist
- ~~`ModelSwitchingMixin._fallback_client`~~ — this task adds it
- ~~a mixin-owned secondary client after this task~~ — `_secondary_client` lives on `AbstractBot`
- ~~`ResiliencePolicy.copy()`~~ — pydantic v2: use `model_copy(update={...})`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/model_switching.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_model_switching_mixin.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/mixins/model_switching.py#ModelSwitchingMixin",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/model_switching.py#ModelSwitchingMixin.execute_llm_call",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/model_switching.py#ModelSwitchingMixin._contrastive_call"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite `__init__` — *why*: AC6, same kwargs/class attrs keep working; translation runs after `super().__init__` because `AbstractBot.__init__` sets `self.resilience` from its own kwarg.
2. Add `_fallback_client`, rewrite `execute_llm_call` — *why*: contrastive keeps its dual call and disables bot-level fallback.
3. Delete the relocated members — *why*: G4, single owner.
4. Rewire the test's `FakeBase` to borrow the moved members from `AbstractBot`; add M8 tests.

### `packages/ai-parrot/src/parrot/bots/mixins/model_switching.py` (MODIFY)
```python
# --- (a) __init__ (:102-111) becomes:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Pops ``secondary_llm`` / ``model_switch_mode`` / ``enable_model_switching`` as today. When switching
        is enabled and a ``secondary_llm`` is known (kwarg or class attribute), it is written into the bot's
        ``resilience`` (a copy with ``secondary_llm`` set; an explicit ``resilience.secondary_llm`` wins)."""
        if "secondary_llm" in kwargs:
            self.secondary_llm = kwargs.pop("secondary_llm")
        if "model_switch_mode" in kwargs:
            self.model_switch_mode = ModelSwitchMode(kwargs.pop("model_switch_mode"))
        if "enable_model_switching" in kwargs:
            self.enable_model_switching = bool(kwargs.pop("enable_model_switching"))
        super().__init__(*args, **kwargs)
        # FILL IN: if self.enable_model_switching and self.secondary_llm is not None:
        #          current = getattr(self, "resilience", None); if current is None → ResiliencePolicy();
        #          if current.secondary_llm is None → self.resilience = current.model_copy(update={"secondary_llm": self.secondary_llm})
        #          NEVER mutate a class-level ResiliencePolicy in place — bounded by AC6

# --- (b) occurrences: 1 (verified: grep -c '    async def _fallback_call(' model_switching.py → :216)
# DELETE _fallback_call (:216-276), post_configure (:115-148), tool_clients (:150-163), should_switch_on (:166-181),
# helpers _client_info/_response_info/_client_label/_annotate/_emit_switch_event (:431-481), cleanup (:483-495),
# EVENT_MODEL_SWITCHED (:97) and _secondary_client (:100). KEEP _response_text (:426) if _contrastive_entry uses it.

# --- (c) REPLACE execute_llm_call (:185-212) with:
    def _fallback_client(self) -> Optional[AbstractClient]:
        """``None`` in ``contrastive`` mode or when switching is disabled; otherwise ``super()``."""
        if not self.enable_model_switching or ModelSwitchMode(self.model_switch_mode) is ModelSwitchMode.CONTRASTIVE:
            return None
        return super()._fallback_client()

    async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any:
        """``contrastive`` mode with a secondary and ``method == "ask"``: ``_contrastive_call``. Otherwise
        ``super().execute_llm_call`` (the bot does the fallback)."""
        if (
            self.enable_model_switching
            and ModelSwitchMode(self.model_switch_mode) is ModelSwitchMode.CONTRASTIVE
            and self._secondary_client is not None
            and method == "ask"
        ):
            return await self._contrastive_call(client, method, **llm_kwargs)
        return await super().execute_llm_call(client, method, **llm_kwargs)
```
**Why**: `_contrastive_call` calls `super().execute_llm_call(...)` for the primary branch; with `_fallback_client()`
returning `None` the bot path does no switch, so a primary error never triggers a second secondary call
(spec §4 `test_mixin_contrastive_disables_bot_fallback`). Update the class docstring: fallback mode is now
served by `AbstractBot.resilience`.

### `packages/ai-parrot/tests/bots/test_model_switching_mixin.py` (MODIFY)
```python
# FakeBase (:72) — borrow every member that moved to AbstractBot, the same way :19-21 borrow get_client:
#   post_configure, tool_clients, should_switch_on, _fallback_client, cleanup, _switch_to_secondary, _with_deadline,
#   _client_info, _response_info, _client_label, _annotate, _emit_switch_event, EVENT_MODEL_SWITCHED, _secondary_client=None
# FILL IN: keep FakeBase's own recording (post_configure_chained, base_cleanup_ran) by wrapping the borrowed
#          methods, or adjust ONLY the assertions that referenced moved symbols — spec §4: "the only allowed edits
#          are for symbols that moved to AbstractBot". Every existing payload/event assertion must still hold (AC6).

# APPEND:
async def test_mixin_fallback_delegates_to_bot(): ...           # FILL IN: kwarg AND class attr secondary_llm → same payload/event
async def test_mixin_contrastive_disables_bot_fallback(): ...   # FILL IN: both called once; primary error → no second secondary call
```

### FILL IN checklist
- [ ] `__init__` translation — copy, never mutate a shared class-level policy
- [ ] FakeBase rewiring with no weakened assertions (AC6)
- [ ] two new tests

---

## Acceptance Criteria

- [ ] AC6: same ctor kwargs and class attributes; same `metadata['model_switching']` payload; same `model_switched` event; contrastive output unchanged
- [ ] Mixin no longer defines any of the relocated members (`grep` shows none)
- [ ] `test_model_switching_mixin.py` passes; no assertion about behaviour weakened
- [ ] `ruff check` clean on touched files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_model_switching_mixin.py -q`

(`test_resilience_policy.py` belongs to TASK-6079 and runs at the merge tier via the Validation Contract.)

---

## Test Specification

Spec §4 rows `test_mixin_fallback_delegates_to_bot`, `test_mixin_contrastive_disables_bot_fallback`, and the
integration note "existing `test_model_switching_mixin.py` passes".

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug abstractbot-resilience-policy --feature-id FEAT-968`.
2. TASK-6079 must be `done` (merged into the feature branch) before starting — M7 copies code out of this file.
3. Verify, implement, validate, commit only listed files.
4. `parrot sdd task close TASK-6080 abstractbot-resilience-policy verified`; fill the Completion Note.

---

## Completion Note

Implemented per blueprint: mixin __init__ translates secondary_llm into resilience via model_copy; _fallback_client + execute_llm_call rewritten; all relocated members deleted (grep confirms none left). FakeBase borrows moved members using vars(AbstractBot) (staticmethods must keep their descriptor) and wraps post_configure/cleanup to keep the chain flags; the 'chains super' assertions still hold because the wrapper calls the real AbstractBot hooks. No assertion weakened. test_model_switching_mixin.py 24 passed (21 old + 3 new); test_resilience_policy.py 9 passed; ruff clean. No ESCALATE.
