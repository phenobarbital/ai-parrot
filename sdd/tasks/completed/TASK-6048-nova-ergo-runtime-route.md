# TASK-6048: Per-model endpoint and Ergo-safe arguments in the `nova` backend

**Feature**: FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. Ergo is NOT served on bedrock-mantle, the only surface the `nova` dev seat talks
to today. It IS served on bedrock-runtime's OpenAI-compatible route
(`https://bedrock-runtime.<region>.amazonaws.com/openai/v1`), which accepted the dispatcher's exact
tool-calling request in a live probe. The base URL is resolved once for every nova seat, so it must
be chosen **per model**; repointing the shared setting would move qwen/kimi/glm off Mantle.

Two more measured facts: Ergo returns HTTP 400 for any `temperature` other than 1, and it always
reasons, so it needs at least 8,192 output tokens. Note `LLMCodeDispatchProfile.temperature`
defaults to `0.0` (never `None`), so today every nova request carries `temperature` — it must be
dropped for Ergo in both places it can enter (client init and completion args).

---

## Scope

**Ladder**: R7 · reuses `BedrockMantleClient(base_url=…)` (mantle.py:114) and `effective_max_tokens` (models/nova.py:59) · est. 60 LOC

- Add `"amazon.ergo-1.0": 131_072` to `MODEL_MAX_OUTPUT_TOKENS`.
- Add `MODEL_MIN_OUTPUT_TOKENS`, `RUNTIME_OPENAI_MODELS`, `FIXED_TEMPERATURE_MODELS`, the private
  `_PROFILE_PREFIXES` and `bare_model_id()` to `models/nova.py`.
- Make `effective_max_tokens` look up by bare id and apply the floor.
- Add `NovaCodeDispatcher._resolve_base_url(model)`; use it in `_create_mantle_client`.
- Drop `temperature` for fixed-temperature models in `_create_mantle_client` and `_completion_args`.
- Tests in `test_nova_dispatcher.py` and `test_nova_clamping.py`.

**NOT in scope**: the live tests (TASK-6050); `DEV_LOOP_NOVA_MANTLE_BASE_URL` semantics (unchanged —
it still overrides only the Mantle URL); `RosterSeat` (no endpoint field); `BedrockMantleClient`
(no change — see Does NOT Exist); `clients/base.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py` | MODIFY | constants, `bare_model_id`, floor in `effective_max_tokens` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | MODIFY | `_resolve_base_url`; temperature drop |
| `packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py` | MODIFY | route and argument tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py` | MODIFY | `bare_model_id` and floor tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot import conf                                              # verified: dispatchers/nova.py:39
from parrot.clients.factory import LLMFactory                        # verified: dispatchers/nova.py:40
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError  # verified: dispatchers/nova.py:45
from parrot.flows.dev_loop.models.nova import effective_max_tokens  # verified: dispatchers/nova.py:56 (extend this line)
from parrot.flows.dev_loop.dispatchers import NovaCodeDispatcher     # verified: test_nova_dispatcher.py:4
from parrot.flows.dev_loop.models import NovaCodeDispatchProfile     # verified: test_nova_dispatcher.py:7
from parrot.flows.dev_loop.models.nova import MODEL_MAX_OUTPUT_TOKENS, effective_max_tokens  # verified: test_nova_clamping.py:7-10
import parrot.clients.amazon.nova.mantle as mantle_module            # module of the lazy import at dispatchers/nova.py:126
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py
MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {          # line 51; last row "anthropic.claude-opus-5": 131_072 at line 55
def effective_max_tokens(model: str, requested: int, logger: logging.Logger) -> int:   # line 59
    ceiling = MODEL_MAX_OUTPUT_TOKENS.get(model)     # line 80
class NovaCodeDispatchProfile(LLMCodeDispatchProfile):  # line 93; max_tokens default 4096, ge=256, le=32768
# LLMCodeDispatchProfile.temperature: float = Field(default=0.0, ge=0.0, le=2.0)  (models/llm.py)

# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py
class NovaCodeDispatcher(LLMCodeDispatcher):          # line 66
    def _create_mantle_client(self, llm: str, *, model_args: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Any:  # line 93
        # line 126: from parrot.clients.amazon.nova.mantle import BedrockMantleClient   (lazy — keep it lazy)
        # line 128: _provider, model = LLMFactory.parse_llm_string(llm)
        # line 133: for key in ("temperature", "max_tokens"):
        # line 137: init_params.update(kwargs)
        # line 140: base_url=self._resolve_mantle_base_url(),
    @staticmethod
    def _resolve_mantle_base_url() -> str:            # line 162; raises DispatchExecutionError naming the keys
        # line 174: return f"https://bedrock-mantle.{region}.api.aws/v1"
    def _completion_args(self, profile: NovaCodeDispatchProfile, tools: List[Dict[str, Any]]) -> Dict[str, Any]:  # line 176
        # line 198: if profile.temperature is not None:
        # line 199:     args["temperature"] = profile.temperature
    async def _chat_completion(...)                   # line 202 — delegates to client._chat_completion(**args); unchanged

# packages/ai-parrot/src/parrot/conf.py
DEV_LOOP_NOVA_MANTLE_BASE_URL: str                    # line 1254
DEV_LOOP_NOVA_MANTLE_REGION: str                      # line 1257

# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py
class BedrockMantleClient(OpenAIBaseClient):
    def __init__(self, api_key=None, base_url=None, region=None, **kwargs):  # line 114; exposes .base_url and .model
# OpenAIBaseClient._chat_completion sends only the kwargs it is given — the client's own
# .temperature attribute is not injected into the request (openai_base.py:271-310).

# tests
# test_nova_dispatcher.py: fixture `dispatcher` (line 15); class TestMantleClientFactory (line 90) —
#   pattern: monkeypatch.setattr(conf, "AWS_NOVA_API_KEY", "ABSK-test-key") etc.
# test_nova_clamping.py: fixture `logger` (line 13); class TestClamping (line 18)
```

### Does NOT Exist
- ~~`RUNTIME_OPENAI_MODELS`, `MODEL_MIN_OUTPUT_TOKENS`, `FIXED_TEMPERATURE_MODELS`, `bare_model_id`, `_resolve_base_url`~~ — created by this task.
- ~~a `base_url` / endpoint field on `RosterSeat` or `NovaCodeDispatchProfile`~~ — none, and none is added.
- ~~`conf.DEV_LOOP_NOVA_RUNTIME_BASE_URL`~~ — not added (spec Known Shortcut: the runtime route reuses `DEV_LOOP_NOVA_MANTLE_REGION`).
- ~~a reason to touch `BedrockMantleClient`~~ — it already accepts `base_url`. `OpenAIBaseClient._fixed_temperature_prefixes` (openai_base.py:260) exists but `BedrockMantleClient` sets none, and the spec keeps this change in the dispatcher.
- ~~importing `parrot.clients.amazon.models._REGION_PREFIXES` at module scope~~ — core must not import a provider module at module scope (FEAT-523 AC-3); `_PROFILE_PREFIXES` is a local copy.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py#effective_max_tokens",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py#NovaCodeDispatchProfile",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher._create_mantle_client",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher._resolve_mantle_base_url",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py#NovaCodeDispatcher._completion_args"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Selection is by **bare model id**, never by repointing the shared setting (AC5).
- Keep the `BedrockMantleClient` import lazy inside `_create_mantle_client`.
- Floor log is INFO, not WARNING — existing clamping tests assert the happy path does not warn.
- Worktree tests: `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-amazon/src`.

---

## Implementation Blueprint

### Steps (in order)
1. Edit `models/nova.py` (three blocks) — *why*: the dispatcher imports the new names from here.
2. Edit `dispatchers/nova.py` (four blocks) — *why*: route and temperature are decided per model.
3. Append the two test classes — *why*: AC4–AC7 are pinned here, including a Mantle model in the same process (AC5).
4. Run both Validation Commands with the worktree `PYTHONPATH`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    "anthropic.claude-opus-5": 131_072,' models/nova.py)
# AFTER — insert below `    "anthropic.claude-opus-5": 131_072,` (verified: models/nova.py:55)
    # Amazon Ergo 1.0 (FEAT-964): 128K output ceiling per the Bedrock model card.
    "amazon.ergo-1.0": 131_072,
```
```python
# occurrences: 1 (verified: grep -c 'def effective_max_tokens(' models/nova.py)
# BEFORE — insert above `def effective_max_tokens(` (verified: models/nova.py:59), after the dict's closing brace
# Output floor for models whose reasoning is billed as output (FEAT-964). AWS advises at least
# 8,192 for Ergo; fewer returns an empty answer that stopped on max_tokens.
MODEL_MIN_OUTPUT_TOKENS: dict[str, int] = {"amazon.ergo-1.0": 8_192}

# Bare ids served on bedrock-runtime's OpenAI-compatible route and NOT on bedrock-mantle (FEAT-964).
RUNTIME_OPENAI_MODELS: frozenset[str] = frozenset({"amazon.ergo-1.0"})

# Bare ids that reject any temperature other than their default (Ergo: HTTP 400 unless 1).
FIXED_TEMPERATURE_MODELS: frozenset[str] = frozenset({"amazon.ergo-1.0"})

# Local copy of the Bedrock inference-profile prefixes — core must not import the provider
# package at module scope (FEAT-523 AC-3).
_PROFILE_PREFIXES: tuple[str, ...] = ("us.", "eu.", "apac.", "au.", "global.")


def bare_model_id(model: str) -> str:
    """Return *model* without a leading Bedrock inference-profile prefix.

    Args:
        model: A Bedrock model id, possibly prefixed (``global.amazon.ergo-1.0``).

    Returns:
        The id with one leading ``us.``/``eu.``/``apac.``/``au.``/``global.`` removed; any other
        id (``qwen.…``, ``zai.…``, ``amazon.ergo-1.0``) is returned unchanged.
    """
    for prefix in _PROFILE_PREFIXES:
        if model.startswith(prefix):
            return model[len(prefix):]
    return model
```
```python
# occurrences: 1 (verified: grep -c '    ceiling = MODEL_MAX_OUTPUT_TOKENS.get(model)' models/nova.py)
# REPLACE `    ceiling = MODEL_MAX_OUTPUT_TOKENS.get(model)` (verified: models/nova.py:80) with:
    bare = bare_model_id(model)
    floor = MODEL_MIN_OUTPUT_TOKENS.get(bare)
    if floor is not None and requested < floor:
        logger.info(
            "Model %s needs at least %d output tokens; raising requested %d to %d.",
            model,
            floor,
            requested,
            floor,
        )
        requested = floor
    ceiling = MODEL_MAX_OUTPUT_TOKENS.get(bare)
```
**Why**: the dispatcher passes the configured id (`global.amazon.ergo-1.0`), so both lookups must
use the bare id. Also update the function docstring: `model` may now carry a profile prefix, and a
request below `MODEL_MIN_OUTPUT_TOKENS` is raised to the floor (still never raises).

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from parrot.flows.dev_loop.models.nova import effective_max_tokens' dispatchers/nova.py)
# REPLACE line 56 with:
from parrot.flows.dev_loop.models.nova import (
    FIXED_TEMPERATURE_MODELS,
    RUNTIME_OPENAI_MODELS,
    bare_model_id,
    effective_max_tokens,
)
```
```python
# occurrences: 1 (verified: grep -c '        init_params.update(kwargs)' dispatchers/nova.py)
# AFTER — insert below `        init_params.update(kwargs)` (verified: dispatchers/nova.py:137)
        if model and bare_model_id(model) in FIXED_TEMPERATURE_MODELS:
            # Ergo rejects any temperature but its default (HTTP 400) — never forward one.
            init_params.pop("temperature", None)
# and REPLACE `            base_url=self._resolve_mantle_base_url(),` (verified: :140) with:
            base_url=self._resolve_base_url(model),
```
```python
# occurrences: 1 (verified: grep -c '        return f"https://bedrock-mantle.{region}.api.aws/v1"' dispatchers/nova.py)
# AFTER — insert below that line (verified: dispatchers/nova.py:174), as a new staticmethod
    @staticmethod
    def _resolve_base_url(model: Optional[str]) -> str:
        """Resolve the OpenAI-compatible base URL for *model*.

        Models in ``RUNTIME_OPENAI_MODELS`` (Amazon Ergo) are not served on bedrock-mantle; they go
        to ``https://bedrock-runtime.<DEV_LOOP_NOVA_MANTLE_REGION>.amazonaws.com/openai/v1``. Every
        other model keeps :meth:`_resolve_mantle_base_url` — including its
        ``DEV_LOOP_NOVA_MANTLE_BASE_URL`` override, which never applies to the runtime route.

        Raises:
            DispatchExecutionError: When the region (or, for Mantle models, the base URL) cannot be
                resolved — the message names the missing config key.
        """
        if model and bare_model_id(model) in RUNTIME_OPENAI_MODELS:
            region = conf.DEV_LOOP_NOVA_MANTLE_REGION
            if not region:
                raise DispatchExecutionError(
                    "DEV_LOOP_NOVA_MANTLE_REGION is required to resolve the bedrock-runtime "
                    f"endpoint for {model} on the nova dev seat."
                )
            # shortcut: the runtime route reuses the Mantle region, split when an operator needs two regions
            return f"https://bedrock-runtime.{region}.amazonaws.com/openai/v1"
        return NovaCodeDispatcher._resolve_mantle_base_url()
```
```python
# occurrences: 1 (verified: grep -c '        if profile.temperature is not None:' dispatchers/nova.py)
# REPLACE lines 198-199 (`        if profile.temperature is not None:` / `            args["temperature"] = profile.temperature`) with:
        if profile.temperature is not None and bare_model_id(model or profile.model) not in FIXED_TEMPERATURE_MODELS:
            args["temperature"] = profile.temperature
```
**Why**: `model` at line 128 is the configured id parsed from `llm`; the same bare-id test drives
the endpoint, the init temperature and the request temperature. Add one sentence to the
`_completion_args` docstring: temperature is omitted for `FIXED_TEMPERATURE_MODELS`.

### `packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py` (MODIFY — append at end of file)
```python
class TestErgoRuntimeRoute:
    """FEAT-964: Ergo goes to bedrock-runtime; other nova models stay on Mantle."""

    ERGO = "nova:global.amazon.ergo-1.0"
    QWEN = "nova:qwen.qwen3-coder-480b-a35b-instruct"

    @pytest.fixture(autouse=True)
    def _conf(self, monkeypatch):
        from parrot import conf

        monkeypatch.setattr(conf, "AWS_NOVA_API_KEY", "ABSK-test-key")
        monkeypatch.setattr(conf, "DEV_LOOP_NOVA_MANTLE_BASE_URL", "")
        monkeypatch.setattr(conf, "DEV_LOOP_NOVA_MANTLE_REGION", "us-east-1")

    def test_ergo_uses_runtime_base_url(self, dispatcher):
        client = dispatcher._create_mantle_client(self.ERGO)
        assert client.base_url == "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1"
        assert client.model == "global.amazon.ergo-1.0"

    def test_mantle_model_keeps_mantle_base_url(self, dispatcher):
        ergo = dispatcher._create_mantle_client(self.ERGO)
        qwen = dispatcher._create_mantle_client(self.QWEN)
        assert qwen.base_url == "https://bedrock-mantle.us-east-1.api.aws/v1"
        assert ergo.base_url != qwen.base_url

    def test_explicit_mantle_url_does_not_move_ergo(self, dispatcher, monkeypatch):
        # FILL IN: set DEV_LOOP_NOVA_MANTLE_BASE_URL="https://custom.example/v1"; assert Ergo still
        #   gets the runtime URL and qwen gets the custom URL — bounded by AC4/AC5.
        ...

    def test_ergo_completion_args_omit_temperature(self, dispatcher):
        ergo = NovaCodeDispatchProfile(model="global.amazon.ergo-1.0", temperature=0.2)
        qwen = NovaCodeDispatchProfile(model="qwen.qwen3-coder-480b-a35b-instruct", temperature=0.2)
        assert "temperature" not in dispatcher._completion_args(ergo, tools=[])
        assert dispatcher._completion_args(qwen, tools=[])["temperature"] == 0.2

    def test_ergo_completion_args_floor_max_tokens(self, dispatcher):
        profile = NovaCodeDispatchProfile(model="global.amazon.ergo-1.0", max_tokens=4096)
        assert dispatcher._completion_args(profile, tools=[])["max_tokens"] == 8192

    def test_ergo_client_init_drops_temperature(self, dispatcher, monkeypatch):
        # FILL IN: replace mantle_module.BedrockMantleClient with a recorder class capturing its
        #   kwargs (the import inside _create_mantle_client is resolved at call time); call
        #   _create_mantle_client(self.ERGO, model_args={"temperature": 0.2, "max_tokens": 8192});
        #   assert "temperature" not in the recorded kwargs and max_tokens is; repeat for QWEN and
        #   assert temperature IS forwarded — bounded by AC6.
        ...
```
**Why**: AC5 is only meaningful with both models built in one process. Replace each `...` with the
test body before committing.

### `packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py` (MODIFY — append at end of file)
```python
class TestErgoFloor:
    """FEAT-964: bare-id lookup and output floor."""

    def test_bare_model_id_strips_only_profile_prefixes(self):
        from parrot.flows.dev_loop.models.nova import bare_model_id

        assert bare_model_id("global.amazon.ergo-1.0") == "amazon.ergo-1.0"
        assert bare_model_id("us.amazon.ergo-1.0") == "amazon.ergo-1.0"
        assert bare_model_id("amazon.ergo-1.0") == "amazon.ergo-1.0"
        assert bare_model_id("qwen.qwen3-coder-480b-a35b-instruct") == "qwen.qwen3-coder-480b-a35b-instruct"
        assert bare_model_id("zai.glm-5") == "zai.glm-5"

    def test_ergo_floor_raises_small_request(self, logger):
        assert effective_max_tokens("global.amazon.ergo-1.0", 4096, logger) == 8192

    def test_ergo_request_above_floor_unchanged(self, logger):
        assert effective_max_tokens("global.amazon.ergo-1.0", 16_384, logger) == 16_384

    def test_floor_does_not_touch_other_models(self, logger, caplog):
        # FILL IN: minimax at 4096 stays 4096 and emits no record at INFO or above — bounded by AC7.
        ...

    def test_map_contains_ergo_ceiling(self):
        assert MODEL_MAX_OUTPUT_TOKENS["amazon.ergo-1.0"] == 131_072
```

### FILL IN checklist
- [ ] `test_explicit_mantle_url_does_not_move_ergo` body — bounded by AC4/AC5.
- [ ] `test_ergo_client_init_drops_temperature` body (recorder via monkeypatch) — bounded by AC6.
- [ ] `test_floor_does_not_touch_other_models` body — bounded by AC7.
- [ ] Docstring updates of `effective_max_tokens` and `_completion_args`.

---

## Acceptance Criteria

- [ ] AC4: an Ergo id yields `https://bedrock-runtime.<region>.amazonaws.com/openai/v1`.
- [ ] AC5: any other id keeps the Mantle URL, in the same process as an Ergo client.
- [ ] AC6: no Ergo request carries `temperature` (client init and completion args).
- [ ] AC7: Ergo `max_tokens >= 8192`; other models unchanged.
- [ ] All existing tests in both files still pass; `ruff check` clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py -q`

---

## Test Specification

See the two appended classes in the blueprint.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug amazon-ergo-code-seat --feature-id FEAT-964`).
2. Verify the Codebase Contract (re-run every `grep -c` above).
3. Mark `"in-progress"` in the per-spec index; commit only that file.
4. Implement from the blueprint; complete every FILL IN; run the Validation Commands with the worktree `PYTHONPATH`.
5. Commit only the four files; close with `parrot sdd task close TASK-6048 amazon-ergo-code-seat verified` (or `close_task.sh` from a worktree); fill the Completion Note.

---

## Completion Note


- Task: TASK-6048
- Feature: amazon-ergo-code-seat
- Implementation SHA: edac11ffffbda360627c3feeadec970f8e1b04c0
- Closed at (UTC): 2026-12-04T20:41:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 308.133s · Tokens: n/a |
