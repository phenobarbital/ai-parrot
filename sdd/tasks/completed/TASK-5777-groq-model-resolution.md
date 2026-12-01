# TASK-5777: Groq model resolution — explicit > configured > `openai/gpt-oss-120b`

**Feature**: FEAT-896 — GroqClient fixes: streaming tool loop and default model
**Spec**: `sdd/specs/groq-client-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:9e15f2e959fe`

---

## Context

`GroqClient.ask()`, `ask_stream()` and `summarize_text()` default to `model=GroqModel.LLAMA_3_3_70B_VERSATILE`
(`client.py:336`, `:746`, `:1013`). Groq returns 404 for that model, and the hardcoded default ignores the model the
client was constructed with (`self.model`, `base.py:470`); an explicit `model=None` (what `BaseBot` passes when it has
no `_llm_model`) goes out as `None`. Spec §2 Overview A / Module 1. This task also repairs the two tests in
`packages/ai-parrot/tests/test_groq_client.py` that fail on dev because they patch a module attribute that does not
exist (`parrot.clients.groq.client.AsyncGroq`) and assign the read-only `client.client` property.

---

## Scope

- `ask()`, `ask_stream()`, `summarize_text()`: `model: Optional[Union[GroqModel, str]] = None`; in each body replace
  `model = model.value if isinstance(model, GroqModel) else model` with `model = self._resolve_model(model)`.
- Class attribute `model: str = GroqModel.LLAMA_3_3_70B_VERSATILE` → `model: Optional[str] = None`.
- In `ask()`, the first `max_tokens = self._resolve_max_tokens(max_tokens)` stays where it is; the model is resolved
  before the model-aware `_resolve_max_tokens(max_tokens, model, for_invoke=True)` call (it already is).
- New `packages/ai-parrot-client-groq/tests/unit/test_groq_default_model.py` (spec §4, M1 rows).
- Repair `test_groq_ask` / `test_groq_ask_stream` in `packages/ai-parrot/tests/test_groq_client.py` with the
  supported mocking pattern (`client.get_client = AsyncMock(return_value=sdk)` + `await client._ensure_client()`),
  explicit `delta.tool_calls = None` / `finish_reason` on stream chunks and real ints in usage mocks.

**NOT in scope**: the streaming tool loop (TASK-5778); `analyze_sentiment` / `analyze_product_review` (`:1113`,
`:1236`, KIMI default); the structured-output fallback to `LLAMA_4_SCOUT_17B` (`:399`); removing any `GroqModel`
member; `parrot/clients/base.py` and `openai_base.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py` | MODIFY | `model=None` + `_resolve_model` at 3 sites; class attr |
| `packages/ai-parrot-client-groq/tests/unit/test_groq_default_model.py` | CREATE | M1 unit tests |
| `packages/ai-parrot/tests/test_groq_client.py` | MODIFY | repair the two failing tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.groq import GroqClient  # verified: tests/unit/test_groq_multiround_usage.py:19
from parrot.clients.groq.models import GroqModel  # verified: groq/client.py:34 (relative `.models`)
from parrot.models import AIMessage  # verified: tests/test_groq_client.py:5
```

### Existing Signatures to Use
```python
# packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py  (verified at de3bcddd40)
class GroqClient(OpenAIBaseClient):                                     # line 52
    model: str = GroqModel.LLAMA_3_3_70B_VERSATILE                      # line 88
    _default_model: str = "openai/gpt-oss-120b"                         # line 89
    async def ask(self, prompt: str, model: str = GroqModel.LLAMA_3_3_70B_VERSATILE, ...)  # lines 333-347; model line 350
    async def ask_stream(self, prompt: str, model: str = GroqModel.LLAMA_3_3_70B_VERSATILE, ...)  # lines 743-757; model line 767
    async def summarize_text(self, text: str, model: str = GroqModel.LLAMA_3_3_70B_VERSATILE, ...)  # line 1010; model line 1040

# packages/ai-parrot/src/parrot/clients/openai_base.py
def _normalize_model(self, model: Any) -> str        # line 168 — Enum → .value
def _resolve_model(self, model: Any | None) -> str   # line 184 — model or self.model or self.default_model; ValueError if none

# packages/ai-parrot/src/parrot/clients/base.py
self.model: str = kwargs.get("model", None)          # line 470 (instance attribute shadows the class attr)
def default_model(self) -> str  (property)           # line 1264 — getattr(self, "_default_model", None)
```

### Does NOT Exist
- ~~`parrot.clients.groq.client.AsyncGroq`~~ at module level: imported only under `TYPE_CHECKING` and inside
  `get_client()`; `patch("parrot.clients.groq.client.AsyncGroq")` raises `AttributeError`.
- ~~assigning `client.client = ...`~~: `AbstractClient.client` is a loop-local property.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-groq/tests/unit/test_groq_default_model.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/test_groq_client.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py#GroqClient.ask",
    "sym:packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py#GroqClient.ask_stream",
    "sym:packages/ai-parrot-client-groq/src/parrot/clients/groq/client.py#GroqClient.summarize_text"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `self._resolve_model()` already unwraps an `Enum`, so `GroqModel.X` callers keep working.
- Keep `GroqModel.LLAMA_3_3_70B_VERSATILE` in the enum.
- Usage mocks need real ints (`CompletionUsage` validates); `MagicMock().delta.tool_calls` is truthy — set it to `None`.
- `black` line length 120; `ruff check` clean.

---

## Implementation Blueprint

### `client.py` (MODIFY)
```python
    model: Optional[str] = None  # :88 — the instance attribute set by AbstractClient.__init__ wins
    _default_model: str = "openai/gpt-oss-120b"

    async def ask(self, prompt: str, model: Optional[Union[GroqModel, str]] = None, ...) -> AIMessage:
        ...
        model = self._resolve_model(model)  # :350, was the Enum unwrap
```
Same two-line change in `ask_stream()` (`:746`, `:767`) and `summarize_text()` (`:1013`, `:1040`); update their
docstrings to say "explicit > configured `self.model` > `_default_model`".

### `test_groq_default_model.py` (CREATE)
Build the client with the `test_groq_multiround_usage.py:84-96` pattern, capture `create()` kwargs, and assert:
default → `"openai/gpt-oss-120b"`; `GroqClient(model="qwen/qwen3-32b")` → that model; explicit
`GroqModel.OPENAI_GPT_OSS_20B` → `"openai/gpt-oss-20b"`; explicit `model=None` → never `None`; `ask_stream()` and
`summarize_text()` resolve the same way.

---

## Acceptance Criteria

- [ ] `ask()`, `ask_stream()`, `summarize_text()` never send `llama-3.3-70b-versatile` unless chosen, never `None`.
- [ ] `test_groq_default_model.py` passes; `test_groq_client.py` passes (2 failures on dev before this task).
- [ ] `test_groq_multiround_usage.py` passes unmodified.
- [ ] `ruff check` clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot-client-groq/tests/unit/test_groq_default_model.py -q`
- `pytest packages/ai-parrot/tests/test_groq_client.py -q`
- `pytest packages/ai-parrot-client-groq/tests/unit/test_groq_multiround_usage.py -q`

---

## Test Specification

Spec §4 Unit Tests, rows for M1 (`test_ask_defaults_to_class_default_model`, `test_ask_uses_configured_model`,
`test_ask_explicit_model_wins_and_enum_unwrapped`, `test_ask_explicit_none_resolves`,
`test_ask_stream_and_summarize_default_model`, repaired `test_groq_ask` / `test_groq_ask_stream`).

---

## Agent Instructions

When you pick up this task:
1. Verify the Codebase Contract against the current source; fix stale entries here first.
2. Implement exactly the Scope; run the Validation Commands with `PYTHONPATH=packages/ai-parrot-client-groq/src:packages/ai-parrot/src`.
3. Commit only the listed files; close the task with `scripts/sdd/close_task.sh` and fill the Completion Note.

---

## Completion Note

**Completed by**: Claude Opus 5.5 (via /sdd-fix, fork for fixgroup:5d7789463a44)
**Date**: 2026-12-01
**Commit**: `321c43ecb8` (feat(groq-client-fixes): TASK-5777 — Groq model resolution)

- `ask()`, `ask_stream()`, `summarize_text()`: `model: Optional[Union[GroqModel, str]] = None` and
  `model = self._resolve_model(model)` (explicit > `self.model` > `_default_model`). Docstrings say so.
- Class attribute `model: Optional[str] = None` (was `GroqModel.LLAMA_3_3_70B_VERSATILE`), with a comment.
- New `tests/unit/test_groq_default_model.py` (6 tests: default, configured, explicit enum, explicit None,
  ask_stream + summarize_text, class attribute).
- `tests/test_groq_client.py` repaired: `get_client` + `_ensure_client()` injection, real-int usage mocks, explicit
  `delta.tool_calls = None` / `finish_reason`; `test_groq_ask` now runs the real `AIMessageFactory.from_groq`
  (a `model_dump()` dict) instead of patching it, and `test_groq_ask_stream` separates text chunks from the final
  `AIMessage` (joining them raised `TypeError`).

**Validation** (`PYTHONPATH=packages/ai-parrot-client-groq/src:packages/ai-parrot/src`, from the worktree root):
`pytest test_groq_default_model.py test_groq_client.py test_groq_multiround_usage.py` → 12 passed.
`ruff check` on the 3 files: only the pre-existing `B904` at `client.py` `invoke()` (`raise self._handle_invoke_error(exc)`),
present on origin/dev too. `client.py` was not black-clean before this task and was not reformatted; both test
files are black-clean.

**Deviations**: none.
