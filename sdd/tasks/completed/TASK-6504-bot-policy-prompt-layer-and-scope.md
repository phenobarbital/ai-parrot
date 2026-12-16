# TASK-6504: AbstractBot efficiency settings, prompt layer, coverage hook and request scope

**Feature**: FEAT-1036 — Adaptive Tool Execution Efficiency
**Spec**: `sdd/specs/adaptive-tool-execution-efficiency.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6502
**Assigned-to**: unassigned

---

## Context

This task implements spec §3 Module 1 on the bot side. Agents opt in with `tool_efficiency=True`,
`tool_efficiency_mode`, `max_tool_rounds` and `prefer_specialized_tools`. The bot does four things:
- validates these settings into a `ToolEfficiencyPolicy`;
- adds the request-phase `tool_efficiency` prompt layer only when tools are available;
- exposes the trusted coverage hook `tool_result_covers_request(question, round_results)`. Resolved decision
  2026-12-15: the hook receives the whole round, is synchronous and local, and returns False by default;
- binds a pre-built `ToolLoopGuard`, carrying the efficiency state, around the client call. The client's
  `tool_loop_guard_entry` reuses an already-bound guard, so the state reaches the loop without new client kwargs.

`ask` binds once for the whole coroutine. `ask_stream` binds per step and never across a `yield` (spec §7:
"Restore context tokens even on early generator close").

---

## Scope

**Ladder**: R7 · reuses PromptBuilder.add (builder.py:200) and PromptLayer (layers.py:56) · est. 120 LOC (M1)

- Add the four agent settings (defaults: off/balanced/None/True), read from constructor kwargs.
- Add `_tool_efficiency_policy() -> Optional[ToolEfficiencyPolicy]`. It raises `ConfigError` on invalid settings.
- Add the module-level `tool_efficiency_layer(policy) -> PromptLayer`, and register or remove it in `_configure_prompt_builder`.
- Add `tool_result_covers_request(question, round_results) -> bool`, which returns False by default.
- Add the private scope helpers `_bind_tool_efficiency`, `_reset_tool_efficiency` and `_scoped_tool_efficiency_stream`.
- Use them in `BaseBot.ask` (around `execute_llm_call`) and `BaseBot.ask_stream` (around `execute_llm_stream`), and pass the prompt-activation flag for tool-enabled requests.
- Add `test_policy_render` tests to `test_pandasagent_dataset_router_stream.py`.

**NOT in scope**: PandasAgent (`data.py`, TASK-6505); client round enforcement (TASK-6506); tool flags (TASK-6503).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Settings, policy resolution, `tool_efficiency_layer`, coverage hook, scope helpers, layer registration |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Bind the scope in `ask` and `ask_stream`; request-time layer activation |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | MODIFY | `test_policy_render` cases (disabled, tool-less, profiles, invalid limits, stream scope) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.prompts.layers import PromptLayer, LayerPriority, RenderPhase  # verified: bots/prompts/layers.py:56,23,39
from parrot.bots.prompts.builder import PromptBuilder  # verified: bots/prompts/builder.py:35
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolEfficiencyPolicy  # ToolLoopGuard verified :121; policy from TASK-6502
from parrot.clients.tool_loop_guard import _policy_round_target  # TASK-6502
from parrot.tools.abstract import AbstractTool, ToolResult  # verified: tools/abstract.py:423,392
from ..exceptions import ConfigError  # already imported in bots/abstract.py:28
# bots/abstract.py already imports: ContextVar (l.18), AbstractClient (clients.base), AbstractTool (..tools)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # line 325
    def __init__(self, ...):  # line 425; kwargs pattern: `self.enable_tools: bool = kwargs.get("enable_tools", kwargs.get("use_tools", True))` at line 564
    async def execute_llm_call(self, client, method="ask", **llm_kwargs) -> Any:  # line 1692
    async def execute_llm_stream(self, client, **llm_kwargs) -> AsyncIterator[Any]:  # line 1802
    async def _configure_prompt_builder(self) -> None:  # line 2093; ends with `self._prompt_builder.configure(configure_context)` at 2174
    #   configure_context["has_tools"] = self.enable_tools and self.tool_manager.tool_count() > 0   # line 2143
    def _build_prompt(self, user_context="", vector_context="", kb_context="", pageindex_context="", metadata=None, **kwargs):  # line 2176 — forwards **kwargs into build()

# packages/ai-parrot/src/parrot/bots/prompts/builder.py
class PromptBuilder:  # line 35
    def add(self, layer: PromptLayer) -> PromptBuilder:  # line 200 — add OR REPLACE by name (no duplicates)
    def remove(self, name: str) -> PromptBuilder:  # line 212 — no-op if absent

# packages/ai-parrot/src/parrot/bots/prompts/layers.py
class LayerPriority(IntEnum): TOOLS = 50; OUTPUT = 60  # lines 23-37
@dataclass(frozen=True) class PromptLayer: name, priority, template, phase=RenderPhase.REQUEST, condition=None, required_vars, cacheable=None, literal=False  # line 56

# packages/ai-parrot/src/parrot/clients/base.py
    def bind_tool_loop_guard(self, guard) -> Token:  # line 1941
    def reset_tool_loop_guard(self, token) -> None:  # line 1945
    _tool_loop_guard_config: ToolLoopGuardConfig  # set at line 548

# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):  # line 249
    async def ask(self, question: str, ..., use_tools: bool = True, ..., **kwargs) -> AIMessage:  # line 1440
    #   response = await self.execute_llm_call(client, "ask", **llm_kwargs)   # line 1973 (unique with this indentation)
    async def ask_stream(self, question: str, ..., use_tools: bool = True, ..., **kwargs):  # line 2425
    #   async for chunk in self.execute_llm_stream(client, **llm_kwargs):     # line 2902
```

### Does NOT Exist
- ~~`AbstractBot.tool_efficiency_policy`~~ (public attribute): use the private `_tool_efficiency_policy()`.
- ~~`ToolLoopGuardConfig(max_tool_rounds=...)`~~: the ceiling is passed to `_attach_efficiency(max_rounds=...)`.
- ~~`client.ask(..., tool_efficiency=...)`~~: never send efficiency kwargs to a client (spec §2: "Do not send unknown provider arguments").
- ~~`PromptBuilder.has(name)`~~: use `get(name)` (builder.py:242) when you need to check presence.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/base.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._configure_prompt_builder",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/builder.py#PromptBuilder.add",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/layers.py#PromptLayer",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.bind_tool_loop_guard"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **AC1:** when `tool_efficiency=False`, or when the request uses no tools, prompts and `llm_kwargs` must be identical to the baseline. That means no layer, no bind, and no new kwargs.
- When enabled, the layer renders exactly once per prompt. `PromptBuilder.add` replaces by name, so re-running configure (hot reload) never duplicates it.
- The layer is a REQUEST-phase, `literal=True` layer whose condition reads a request-only flag (`tool_efficiency_active`). That flag is passed to the prompt build only when `use_tools` is true and the bot has tools. *Why*: the configure-time `has_tools` cannot see a per-request `use_tools=False`.
- The layer text must be provider-neutral and domain-neutral. It must not mention Verizon, traffic or clusters (spec Non-Goals). Mandatory skill loading and output layers stay untouched. The layer tells the model what to do and must never claim that a limit is enforced (spec §2: "Only advertise enforced limits ... on a supported loop").
- Ceiling: `max_rounds = min(_policy_round_target(policy), caller max_iterations if given)`. The client applies its own hard ceiling (resolved decision: minimum of all limits).

---

## Implementation Blueprint

### Steps (in order)
1. Add the settings in `AbstractBot.__init__`. *Why*: agents configure them like every other bot option.
2. Add `tool_efficiency_layer` at module level and `_tool_efficiency_policy`, `tool_result_covers_request` and the scope helpers on `AbstractBot`.
3. Register or remove the layer in `_configure_prompt_builder`.
4. Wrap the client calls in `BaseBot.ask` and `BaseBot.ask_stream`, and pass `tool_efficiency_active` into the prompt build.
5. Write the tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY) — settings
```python
# occurrences: 1 (verified: grep -c '        self.enable_tools: bool = kwargs.get("enable_tools", kwargs.get("use_tools", True))' bots/abstract.py)
# AFTER — insert below that line (verified: bots/abstract.py:564)
        # FEAT-1036: opt-in tool efficiency (validated lazily by _tool_efficiency_policy()).
        self.tool_efficiency: bool = bool(kwargs.get("tool_efficiency", getattr(self, "tool_efficiency", False)))
        self.tool_efficiency_mode: str = kwargs.get("tool_efficiency_mode", getattr(self, "tool_efficiency_mode", "balanced"))
        self.max_tool_rounds: Optional[int] = kwargs.get("max_tool_rounds", getattr(self, "max_tool_rounds", None))
        self.prefer_specialized_tools: bool = bool(
            kwargs.get("prefer_specialized_tools", getattr(self, "prefer_specialized_tools", True))
        )
```
**Why**: class-level overrides in subclasses (the spec's `tool_efficiency=True` agent attribute) keep working through `getattr`.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY) — layer factory
```python
# occurrences: 1 (verified: grep -c 'class AbstractBot(' bots/abstract.py)
# BEFORE — insert at module level directly above `class AbstractBot(` (verified: bots/abstract.py:325)
_TOOL_EFFICIENCY_GUIDANCE: Dict[str, str] = {
    "fast": "Answer with the fewest tool calls possible.",
    "balanced": "Use tools deliberately and stop once the answer is supported.",
    "thorough": "Investigate as needed, but avoid repeating work you already have.",
}


def tool_efficiency_layer(policy: "ToolEfficiencyPolicy") -> PromptLayer:
    """Build the request-phase ``tool_efficiency`` layer from validated settings only. Omit for a tool-less call."""
    # FILL IN: compose <tool_efficiency> text: mode guidance; if policy.prefer_specialized_tools, prefer a specialized
    #          tool whose semantics match the complete question; reuse supplied evidence; combine related calculations;
    #          batch independent read-only work when permitted; stop once supported; do not call tools only for
    #          presentation when the schema can be serialized locally; keep required skill loading and keep
    #          investigating incomplete, inconsistent or uncertain answers — bounded by spec §2 para 2 and AC1
    #          (no domain words, no claim of enforcement).
    return PromptLayer(
        name="tool_efficiency",
        priority=LayerPriority.TOOLS + 1,
        template=text,
        phase=RenderPhase.REQUEST,
        condition=lambda ctx: bool(ctx.get("tool_efficiency_active")),
        literal=True,
    )
```
Add the imports `from .prompts.layers import LayerPriority, PromptLayer, RenderPhase` and, under `TYPE_CHECKING` or at runtime, `from ..clients.tool_loop_guard import ToolEfficiencyPolicy, ToolLoopGuard, _policy_round_target`. `clients.base` is already imported by this module, so there is no new cycle.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY) — registration, hook, scope
```python
# occurrences: 1 (verified: grep -c '        self._prompt_builder.configure(configure_context)' bots/abstract.py)
# BEFORE — insert directly above that line (verified: bots/abstract.py:2174)
        _eff_policy = self._tool_efficiency_policy()
        if _eff_policy is not None and configure_context["has_tools"]:
            self._prompt_builder.add(tool_efficiency_layer(_eff_policy))
        else:
            self._prompt_builder.remove("tool_efficiency")

# New AbstractBot methods — insert directly above `    async def _configure_prompt_builder(self) -> None:` (occurrences: 1, line 2093)
    def _tool_efficiency_policy(self) -> Optional["ToolEfficiencyPolicy"]:
        """Return the validated policy, ``None`` when disabled; raise ``ConfigError`` on invalid settings."""
        # FILL IN: None unless self.tool_efficiency; build ToolEfficiencyPolicy(mode=..., max_tool_rounds=..., prefer_...);
        #          wrap pydantic ValidationError in ConfigError — bounded by AC1 (disabled = None) and spec §2 Data Models

    def tool_result_covers_request(
        self, question: str, round_results: Sequence[Tuple[AbstractTool, ToolResult]]
    ) -> bool:
        """Return ``False`` unless trusted, local validation confirms every requested deliverable.

        Synchronous and side-effect free; receives every ``(tool, result)`` of the round. Fail closed on ambiguity.
        """
        return False

    def _bind_tool_efficiency(
        self, client: AbstractClient, question: str, *, use_tools: bool, caller_max_rounds: Optional[int] = None
    ) -> Optional[Any]:
        """Bind a guard carrying this request's efficiency state on ``client``; return the token or ``None``."""
        # FILL IN: None when policy is None, not use_tools, not self.has_tools(), or client lacks bind_tool_loop_guard;
        #          guard = ToolLoopGuard(getattr(client, "_tool_loop_guard_config", None));
        #          guard._attach_efficiency(policy, max_rounds=min(target, caller_max_rounds or target),
        #                                   coverage=lambda records: self.tool_result_covers_request(question, records));
        #          return client.bind_tool_loop_guard(guard) — bounded by resolved decision "min of both" and AC3

    def _reset_tool_efficiency(self, client: AbstractClient, token: Optional[Any]) -> None:
        """Restore the guard bound before ``_bind_tool_efficiency``; ``None`` is a no-op."""
        if token is not None:
            client.reset_tool_loop_guard(token)

    async def _scoped_tool_efficiency_stream(
        self, client: AbstractClient, question: str, stream: AsyncIterator[Any], *, use_tools: bool,
        caller_max_rounds: Optional[int] = None,
    ) -> AsyncIterator[Any]:
        """Re-yield ``stream`` with one request guard bound around each step, never across a ``yield``."""
        # FILL IN: build the guard ONCE (same rules as _bind_tool_efficiency, without binding); if None just re-yield;
        #          else loop: token = client.bind_tool_loop_guard(guard); try: item = await stream.__anext__()
        #          except StopAsyncIteration: return; finally: client.reset_tool_loop_guard(token); yield item.
        #          Outer finally: await stream.aclose() under a bound token — mirror PandasAgent.ask_stream (data.py:1926)
```
**Why**: the stream helper builds one guard per request and binds it per step, which is the same pattern as `tool_loop_guard_entry.stream_wrapper`. Interleaved streams therefore never share state (AC3). To keep a single construction path, factor the guard construction into a private `_build_efficiency_guard(...)` used by both helpers.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '                        response = await self.execute_llm_call(client, "ask", **llm_kwargs)' bots/base.py)
# REPLACE that line (verified: bots/base.py:1973) with:
                        _eff_token = self._bind_tool_efficiency(
                            client, question, use_tools=use_tools, caller_max_rounds=kwargs.get("max_iterations")
                        )
                        try:
                            response = await self.execute_llm_call(client, "ask", **llm_kwargs)
                        finally:
                            self._reset_tool_efficiency(client, _eff_token)

# occurrences: 1 (verified: grep -c '                            async for chunk in self.execute_llm_stream(client, **llm_kwargs):' bots/base.py)
# REPLACE that line (verified: bots/base.py:2902) with:
                            async for chunk in self._scoped_tool_efficiency_stream(
                                client,
                                question,
                                self.execute_llm_stream(client, **llm_kwargs),
                                use_tools=use_tools,
                                caller_max_rounds=kwargs.get("max_iterations"),
                            ):
# FILL IN: pass tool_efficiency_active=True into the system-prompt build of BOTH ask and ask_stream only when
#          self._tool_efficiency_policy() is not None and use_tools and self.has_tools(); locate the prompt-build call
#          that reaches _build_prompt(**kwargs) (bots/abstract.py:5093) — bounded by AC1 (identical prompt otherwise)
```

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_default_stream_preparation_is_noop(bot_and_client: tuple[BaseBot, _RecordingClient]) -> None:' ...)
# APPEND at end of file:


@pytest.mark.asyncio
async def test_policy_render_disabled_and_toolless_are_baseline(bot_and_client) -> None:
    """Disabled policy or use_tools=False leaves system prompt and client kwargs identical to baseline."""
    # FILL IN — AC1


@pytest.mark.asyncio
async def test_policy_render_profiles_once(bot_and_client) -> None:
    """Each profile renders the tool_efficiency layer exactly once; re-configure does not duplicate it."""
    # FILL IN — AC1


def test_policy_invalid_limits_raise_config_error() -> None:
    """max_tool_rounds 0 / 51 or an unknown mode raise ConfigError."""
    # FILL IN — spec §2 Data Models


@pytest.mark.asyncio
async def test_stream_scope_binds_per_step(bot_and_client) -> None:
    """The client sees the request guard inside each stream step and no guard after the stream closes."""
    # FILL IN — AC3 (nested streams never share state)
```

### FILL IN checklist
- [ ] layer text: bounded by spec §2 para 2, Non-Goals and AC1
- [ ] `_tool_efficiency_policy`: ConfigError wrapping
- [ ] `_bind_tool_efficiency` / stream helper: min ceiling, per-step binding
- [ ] `tool_efficiency_active` prompt flag in ask/ask_stream
- [ ] four test bodies

---

## Acceptance Criteria

- [ ] AC1: disabled and tool-less paths have identical prompts and kwargs; each profile renders exactly once.
- [ ] Concurrent and nested streams never share efficiency state (AC3).
- [ ] The existing tests in `test_pandasagent_dataset_router_stream.py` still pass.
- [ ] `ruff check` is clean on both source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py -q`

---

## Test Specification

Reuse the file's `bot_and_client` fixture and `_RecordingClient`. Read the rendered system prompt from `client.calls[-1]["system_prompt"]`. For the scope test, give the recording client a `bind_tool_loop_guard`/`_current_tool_loop_guard` pair (subclass `AbstractClient` as the fixture already does) and record `_current_tool_loop_guard()` from inside `ask_stream`.

---

## Agent Instructions

1. Work in the feature worktree. Check that TASK-6502 is `done`.
2. Verify the Codebase Contract and set `in-progress`.
3. Implement, complete the `FILL IN`s, and run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit the listed files; `parrot sdd task close TASK-6504 adaptive-tool-execution-efficiency verified`; Completion Note.

---

## Completion Note


- Task: TASK-6504
- Feature: adaptive-tool-execution-efficiency
- Implementation SHA: a54b6aca7c957a8a2227c1f25b5b3ef909b72a0d
- Closed at (UTC): 2026-12-16T02:47:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
