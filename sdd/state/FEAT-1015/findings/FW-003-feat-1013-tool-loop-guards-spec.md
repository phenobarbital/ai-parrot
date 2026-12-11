---
id: FW-003
query_id: Q004
type: wiki_page
intent: "FEAT-1013 spec (google-tool-loop-guards): what it already delivers to Bedrock via AbstractClient and what it explicitly defers (round limit, forced final turn)."
executed_at: 2026-12-11T20:33:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-003 — FEAT-1013 gives Bedrock in-band blocking only; round limit + forced final turn are explicitly deferred as an extension of that spec

## Summary

`sdd/specs/google-tool-loop-guards.spec.md` (FEAT-1013, status approved, rev 0.4, 841 lines, read whole)
puts a per-request `ToolLoopGuard` in core (`parrot.clients.tool_loop_guard`, M1) wired once in
`AbstractClient` (`__init_subclass__` entry adapter + `_execute_tool` gate, M2). Every provider —
Bedrock included — gets duplicate-failure refusal and per-tool exhaustion after 5 consecutive
error/empty results, with no provider edit. Spiral halt (tools disabled), `loop_note` injection and
forced synthesis are implemented in `GoogleGenAIClient` only (M3). The spec states that
`BedrockConverseBase.ask()` loops on `while True` with no round limit, that `max_iterations` does not
exist on it, and that a round limit + tools-disabled final turn for OpenAI/Anthropic/Bedrock is a
Non-Goal to be delivered "as an extension of this spec once M1 and M2 have landed … not a separate
spec" (resolved open question, 2026-12-11). None of it exists in source yet ("Does NOT Exist":
`parrot.clients.tool_loop_guard`).

## Citations

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 52-56
  symbol: `§1 Concrete defects`
  wiki_page_id: file:sdd/specs/google-tool-loop-guards.spec.md (score 1.00)
  excerpt: |
    2. **Outside `GoogleGenAIClient`, text `ask()` has no round limit at all.** `AnthropicClient.ask()` and
    `BedrockConverseBase.ask()` loop on `while True`, `OpenAIBaseClient` loops on
    `while getattr(result, "tool_calls", None)`; only their `ask_stream()` paths carry a 25-round safety cap.

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 84-85
  symbol: `§1 Non-Goals`
  excerpt: |
    - **Tool disabling, forced final turn and a round limit in the OpenAI, Anthropic and Bedrock clients.**
      They get G1/G2 (blocking and in-band refusals) but not G3. A tools-disabled final attempt exists in
      `OpenAIBaseClient` and `BedrockConverseBase` only as part of the FEAT-550 token-budget path, and
      `AnthropicClient` has none; reusing or generalising that path needs its own research. It will be added
      as an extension of this spec once M1 and M2 have landed (§8); it is not designed here.

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 189-214
  symbol: `ToolLoopGuard` (New Public Interfaces)
  excerpt: |
    def suspend(self) -> None: ...
    def check_blocked(self, tool_name: str, args: Mapping[str, Any]) -> Optional[Dict[str, Any]]: ...
    def record_outcome(self, tool_name, args, result, *, was_blocked: bool = False) -> ToolGuardDecision: ...
    def drain_round_decisions(self) -> List[ToolGuardDecision]: ...
    def should_halt_tools(self, round_decisions: Sequence[ToolGuardDecision]) -> bool: ...
    def build_loop_note(self, iteration: int, max_iterations: int, decision=None, *, include_data_variable_hint=False) -> Optional[str]: ...
    def build_forced_synthesis_prompt(self, *, reason: Literal["max_iterations", "spiral_guard"] = "max_iterations", include_data_variable_hint=False) -> str: ...
    # parrot.clients.base.AbstractClient
    def bind_tool_loop_guard(self, guard) -> Token: ...   def reset_tool_loop_guard(self, token) -> None: ...
    def _current_tool_loop_guard(self) -> Optional[ToolLoopGuard]: ...

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 223-232
  symbol: `§3 Module Breakdown (M1–M4)`
  excerpt: |
    M1: `ToolLoopGuard`, `ToolLoopGuardConfig`, `tool_loop_guard_entry`  — packages/ai-parrot/src/parrot/clients/tool_loop_guard.py (new, ~210 LOC)
    M2: `AbstractClient` guard wiring — base.py `__init__`:523, `__init_subclass__`:391, `_execute_tool`:1834 (~70 LOC)
    M3: `GoogleGenAIClient` spiral halt & `ask_stream` parity (~100 LOC)
    M4: live validation switch in `benchmarks/tool_surface_xclient` (`--client-guard {on,off}`)
    Totals: 4 modules … deferred 5 … est. new LOC ~400

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 558-563
  symbol: `§5 Acceptance Criteria 3, 4, 8, 9`
  excerpt: |
    3. On any provider, an exact duplicate of a failed or empty `(tool_name, args)` call is refused inside `AbstractClient._execute_tool()` without dispatch …
    4. After `max_consecutive_tool_failures` (default `5`) consecutive `error` / `empty` results on one tool, further calls to that tool in the same request are refused with `tool_exhausted`.
    8. `ToolLoopGuardConfig(enabled=False)` restores today's behaviour on every provider …
    9. **Live cross-provider evidence** … `python -m benchmarks.tool_surface_xclient --variants atomic --scenarios trap hard_trap --reps 3` … `--client-guard off` / `on` …

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 577-605
  symbol: `§6 Existing Class Signatures (base.py @ 8beeacba9d)`
  excerpt: |
    _BUDGETED_METHODS: tuple[str, ...] = ("ask", "ask_stream", "resume", "invoke")  # line 101
    class AbstractClient(EventEmitterMixin, ABC):  # line 352
        supports_tool_loop: bool = True  # line 383
        def __init_subclass__(cls, **kwargs: Any) -> None: ...  # line 391 — budget_entry at line 398
        async def _execute_tool(self, tool_name, parameters, tool_context=None) -> Any: ...  # line 1834

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 628-634
  symbol: `§6 Does NOT Exist`
  excerpt: |
    - ~~`max_iterations` on `OpenAIBaseClient.ask()` / `AnthropicClient.ask()` / `BedrockConverseBase.ask()`~~ — only
      `GoogleGenAIClient` (and the Gemini v4 modules) take it; this spec adds none.
    - ~~A tools-disabled final turn in `AnthropicClient`~~ — `BudgetExhausted` handling exists in `openai_base.py`
      and `amazon/bedrock.py` only.

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 668-679
  symbol: `§7 Patterns / Known Risks`
  excerpt: |
    - A refusal returned by `_execute_tool()` is a normal tool result: provider loops forward it to the model with no code change …
    - **Refusals reach providers that cannot halt.** On OpenAI, Anthropic and Bedrock clients a model can keep calling an
      exhausted tool and keep receiving refusals (cheap: no dispatch, but still a round each). Their loops have no round
      limit today (§1, defect 2); that is the extension named in Non-Goals.
    - **`base.py` is the foundation** … M2 is the only module allowed to edit it, and only at the anchors in §6.

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 690-693
  symbol: `§7 Known Shortcuts`
  excerpt: |
    | M2 | Only `ask` and `ask_stream` are guarded; `resume` and `invoke` are not | `invoke` runs no tool loop; a resumed HITL call starts a fresh streak | A resumed call is shown to re-enter a spiral |

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 797-800
  symbol: `§8 Open Questions (both resolved)`
  excerpt: |
    - [x] **Default of `max_consecutive_tool_failures`: `5` or `3`?** — Resolved by Jesus Lara (2026-12-11): `5`. …
    - [x] **Follow-up for the non-Google clients** (round limit + tools-disabled final turn in `OpenAIBaseClient`,
      `AnthropicClient`, `BedrockConverseBase`) — Resolved by Jesus Lara (2026-12-11): an extension of this spec,
      written once M1 and M2 have landed; not a separate spec.

- path: `sdd/specs/google-tool-loop-guards.spec.md`
  lines: 38-47
  symbol: `§1 cross-provider table`
  excerpt: |
    | Amazon Nova | 8.2 (tool calls per run, hard_trap atomic) | 19.6K tokens | 0/6 runs cancelled at the harness cap (15 calls) |
    source: `benchmarks/tool_surface_xclient/results/latest.md` (224 cells, 2026-12-11)

## Notes

- **Scope collision for FEAT-1015**: the source's "max_iterations for Bedrock" is exactly FEAT-1013's
  deferred Non-Goal, and the owner already decided (spec L799-800) it should be *an extension of
  FEAT-1013, not a separate spec*. FEAT-1015 either (a) is that extension for the Bedrock/Mantle half,
  or (b) must be reconciled with that decision. Both depend on M1/M2 (TASK-6360…6362, untracked in the
  main checkout at session start, i.e. not yet implemented).
- A Bedrock round limit that reuses the guard would call `_current_tool_loop_guard()`,
  `drain_round_decisions()`, `should_halt_tools()` and `build_forced_synthesis_prompt(reason=…)`; the
  existing tools-disabled final attempt to generalise is `BedrockConverseBase._finalize_budgeted`
  (FEAT-550; bedrock.py L564-667, see FW-001).
- The guard alone would already have damped the q03 loop: ~100 calls to one tool with a non-existent
  `doc_id` are identical failing calls (duplicate-blocked) or exhaust the tool after 5 — but the spec
  says the model can keep receiving refusals for ever on Bedrock, one round each, because no round cap exists.
- `resume()` is not guarded by FEAT-1013 (Known Shortcuts); Bedrock has a ~300-line `resume()` loop.
- Line numbers in base.py/google client were verified by that spec at `8beeacba9d`, not by this lane.
- [cross-lane: type=git_log, intent=confirm no FEAT-1013 branch/commit has landed M1/M2 yet (plan Q043)]
- [cross-lane: type=read, intent=read benchmarks/tool_surface_xclient/results/latest.md for the Nova rows — it is the live harness FEAT-1013 AC 9 uses and a candidate host for the FEAT-1015 live E2E]
