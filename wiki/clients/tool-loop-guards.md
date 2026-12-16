---
title: "Tool Loop Guards: Duplicate Failure Blocking and Spiral Halts"
summary: "Per-request ToolLoopGuard bound by AbstractClient: refuses repeats of failed tool calls, exhausts tools after consecutive failures, and lets GoogleGenAIClient stop a tool spiral. Tool efficiency (FEAT-1036) adds profiles, limits, trusted completion, and reuse exclusions."
---

# Tool-Loop Guards: Duplicate-Failure Blocking and Spiral Halts

## Purpose

A tool loop spirals when a model keeps guessing arguments after a tool has
failed or returned nothing. The failing result is fed back with no memory of
earlier attempts, so the model can repeat the same call, keep varying a doomed
query, and consume the caller's time and token budget without getting closer to
an answer. This is a property of tool loops, not of one provider: the
cross-provider `benchmarks/tool_surface_xclient` run measured it on OpenAI,
Anthropic, Google and Amazon Nova.

FEAT 1013 adds a per-request `ToolLoopGuard` to core. It:

- refuses an exact repeat of a `(tool_name, arguments)` call only when an
  identical earlier call in the same request failed or returned empty;
- tracks consecutive error/empty outcomes per tool and exhausts that tool for
  the rest of the request once `max_consecutive_tool_failures` is reached;
- gives provider loops a round-level verdict and shared, domain-neutral
  `loop_note` / forced-synthesis text.

The guard **limits damage; it does not raise the pass rate**. It turns an
unrecoverable spiral into a shorter, honest failure. It never blocks a
successful call, and it does not invent the missing information. Raising the
pass rate needs guided tool errors or a composite tool, which are separate
features.

### Architecture

`ToolLoopGuard` lives in `parrot.clients.tool_loop_guard` and imports nothing
provider-specific. `AbstractClient` owns its configuration and its per-request
binding:

1. `AbstractClient.__init__` accepts `tool_loop_guard=None` and stores a
   `ToolLoopGuardConfig` in `_tool_loop_guard_config`. The guard state itself is
   never stored on `self`.
2. `AbstractClient.__init_subclass__` wraps each concrete `ask` / `ask_stream`
   definition with `tool_loop_guard_entry`, inside the question-budget adapter:
   `budget_entry(tool_loop_guard_entry(fn))`. The budget can therefore refuse a
   call before a guard is created. Each adapter is applied once, so a further
   subclass does not double-wrap an inherited method.
3. `tool_loop_guard_entry` creates one `ToolLoopGuard` per top-level call and
   binds it in a client-owned `ContextVar` through `bind_tool_loop_guard()`.
   A coroutine is bound for its whole duration. An async generator is bound
   around each `__anext__()` step and around `aclose()`, never across a `yield`.
   A nested call that already sees a bound guard reuses it; concurrent
   top-level calls on the same client get independent guards.
4. `AbstractClient._execute_tool()` is the single dispatch gate. Provider
   overrides such as `GoogleGenAIClient._execute_tool()` translate names and
   then call `super()._execute_tool()`, so they use the same gate. Child tasks
   created with `asyncio.gather` copy the creator's context and share the
   guard by reference.

#### The `_execute_tool` gate

Before dispatch, the gate calls `check_blocked(tool_name, parameters)`. A hit
returns a normal tool-result payload without executing the tool:

```python
{
    "status": "duplicate_blocked",  # or "tool_exhausted"
    "tool": "search_docs",
    "message": "... instructions to change arguments or answer with what it has ...",
}
```

After dispatch, the gate calls
`record_outcome(tool_name, parameters, result)`. A raised exception is recorded
as an error and re-raised unchanged; `HumanInteractionInterrupt` and
`HitlAuditUnavailable` are re-raised without being recorded as failures. With
no guard bound, or with `enabled=False`, `_execute_tool()` follows the legacy
path exactly. `_execute_tool()` logs each refusal once, at `info`;
`check_blocked()` itself does not log.

A provider loop that wants round-level behaviour calls
`drain_round_decisions()` and then `should_halt_tools(round_decisions)`. The
latter is true only for a non-empty round whose decisions are all
`duplicate_blocked` or `exhausted`, and only when `force_synthesis_on_spiral`
is on.

Parallel calls are recorded in completion order, so a loop that attaches a
per-call `loop_note` pairs each call with its decision through
`take_round_decision(pending, tool_name, args)`. It matches on
`ToolGuardDecision.call_signature` and consumes the match, so two parallel
calls to one tool each get their own verdict.

## Public API

- [`ToolLoopGuardConfig`](ref:parrot.clients.tool_loop_guard) — validated per-client settings, including the kill switch.
- [`ToolLoopGuard`](ref:parrot.clients.tool_loop_guard) — the per-request state machine.
- [`ToolGuardDecision`](ref:parrot.clients.tool_loop_guard) — immutable outcome and verdict for one tool call.
- [`tool_loop_guard_entry`](ref:parrot.clients.tool_loop_guard) — the per-call / per-stream-step binding adapter.
- [`canonical_call_signature`](ref:parrot.clients.tool_loop_guard) — deterministic `(tool_name, arguments)` signature.
- [`take_round_decision`](ref:parrot.clients.tool_loop_guard) — pairs one call with its round decision by signature.
- [`classify_tool_outcome`](ref:parrot.clients.tool_loop_guard) — the shared error/empty/ok classifier.
- [`AbstractClient`](ref:parrot.clients.base) — the `tool_loop_guard=` keyword, binding helpers and `_execute_tool` gate.
- [`GoogleGenAIClient`](ref:parrot.clients.google.client) — spiral halt, in-band `loop_note`, and `ask_stream()` parity.

`parrot.clients` re-exports `ToolLoopGuard` and `ToolLoopGuardConfig`.

## Configuration & Parameters

`ToolLoopGuardConfig` is a Pydantic v2 model with `extra="forbid"`:

| Field | Default | Bounds | Meaning |
|---|---|---|---|
| `enabled` | `True` | — | Master switch. `False` is the kill switch and restores legacy dispatch. |
| `dedup_identical_failures` | `True` | — | Refuse exact repeats of calls that already failed or returned empty. Successful calls are never cached. |
| `max_consecutive_tool_failures` | `5` | `1..20` | Consecutive error/empty outcomes on one tool before it is exhausted for the request. |
| `force_synthesis_on_spiral` | `True` | — | Allow clients that support it to disable tool calling when every call of a round was refused or exhausted. |
| `nudge_from_iteration` | `2` | `1..50` | First 1-based tool round that receives the budget `loop_note`; a failing/exhausted decision produces a note earlier. |
| `extra_loop_hint` | `None` | `str` or `None` | Domain-specific suffix appended to every `loop_note` and forced-synthesis prompt. |

The constructor keyword is `tool_loop_guard=`. It accepts only a
`ToolLoopGuardConfig` or `None`; anything else raises `TypeError`. Omitting it
is equivalent to `ToolLoopGuardConfig()` (enabled, threshold 5).

```python
from parrot.clients import ToolLoopGuardConfig

# Kill switch: duplicate failures and exhausted tools execute exactly as before.
ToolLoopGuardConfig(enabled=False)
```

## Usage Examples

### Tune the guard for a client

```python
from parrot.clients import ToolLoopGuardConfig
from parrot.clients.factory import LLMFactory

client = LLMFactory.create(
    "google:gemini-3.8-flash",
    tool_loop_guard=ToolLoopGuardConfig(
        max_consecutive_tool_failures=3,  # stricter than the default of 5
        nudge_from_iteration=2,
        extra_loop_hint="Prefer the HR ontology for employee lookups.",
    ),
)
```

`LLMFactory.create()` forwards `tool_loop_guard` through the provider
constructor to `AbstractClient`. The same keyword works when constructing a
provider client directly, for example `GoogleGenAIClient(tool_loop_guard=...)`.

### Inspect the guard directly

```python
from parrot.clients import ToolLoopGuard, ToolLoopGuardConfig

guard = ToolLoopGuard(ToolLoopGuardConfig(max_consecutive_tool_failures=2))
args = {"q": "missing"}

assert guard.check_blocked("search_docs", args) is None
first = guard.record_outcome("search_docs", args, {"hits": [], "total": 0})
assert first.is_empty is True

refusal = guard.check_blocked("search_docs", args)
assert refusal is not None and refusal["status"] == "duplicate_blocked"

# A different argument set can run, but two consecutive failures exhaust the tool.
guard.record_outcome("search_docs", {"q": "other"}, None)
guard.record_outcome("search_docs", {"q": "third"}, None)
assert guard.check_blocked("search_docs", {"q": "new"})["status"] == "tool_exhausted"
```

Direct use is mainly useful for tools and tests. Normal provider calls receive
the guard automatically through the entry adapter.

### Reproduce the benchmark comparison

The benchmark builds every client with the core guard enabled or disabled via
`--client-guard {on,off}` (default `on`; `on` uses the default threshold of 5):

```bash
python -m benchmarks.tool_surface_xclient \
  --variants atomic --scenarios trap hard_trap --reps 3 \
  --client-guard off \
  --out artifacts/logs/FEAT-1013/client-guard-off

python -m benchmarks.tool_surface_xclient \
  --variants atomic --scenarios trap hard_trap --reps 3 \
  --client-guard on \
  --out artifacts/logs/FEAT-1013/client-guard-on
```

Each output directory receives `cells.jsonl` and `latest.md`. Compare
`hard_trap` tool calls / cap hits and `trap` pass counts with the guard off and
on. The older `atomic_guarded` variant is the tool-level prototype used for the
0.3 measurements; it is a reference, not the core guard that `--client-guard`
toggles.

## What each provider gets

| Capability | Other `AbstractClient` providers | `GoogleGenAIClient` |
|---|---|---|
| Exact failed/empty duplicate blocking in `_execute_tool` | Yes, no provider edit needed | Yes |
| Per-tool consecutive-failure exhaustion (`tool_exhausted`) | Yes | Yes |
| Refusal returned in-band as a tool result | Yes | Yes |
| In-band `loop_note` on dict `FunctionResponse` payloads | No | `ask()` and `ask_stream()` |
| Spiral halt: disable tool calling when a whole round is blocked/exhausted | No | `ask()` and `ask_stream()` |
| `FunctionCallingConfigMode.ANY → AUTO` after the first tool round | No equivalent | `ask()` already did it; `ask_stream()` now does it too |
| Tool-free forced synthesis at `max_iterations` | No new path | `ask()` and, when the last round still requests tools and no text was emitted, `ask_stream()` |
| New `ask()` round limit | No | No new limit; the existing `max_iterations` remains |

On Google, the halt sets `FunctionCallingConfigMode.NONE` when a
function-calling config exists and otherwise sets `config.tools = None`. The
streamed forced-synthesis turn sends the pending function responses plus the
shared synthesis prompt, yields real model text, and adds its usage to the
final `AIMessage`; if it fails, the existing `_create_simple_summary()`
fallback remains.

`GeminiClient` (v4 Interactions API) inherits the core blocking/exhaustion
behaviour and nothing else. Non-Google halting, a tools-disabled final turn and
a round limit are deliberately not part of this feature; they are planned as an
extension of the same spec. Until then, those providers can keep receiving
refusals without dispatching tools, one round at a time.

### Computer use and unguarded entry points

When `GoogleGenAIClient._computer_use_enabled(model)` is true, both Google
loops call `guard.suspend()`. The guard becomes a no-op for the rest of that
request, so repeated screenshots and legitimate computer-use actions are not
refused.

Only `ask()` and `ask_stream()` get a guard. `resume()` and `invoke()` are not
wrapped by `tool_loop_guard_entry`; `invoke()` runs no tool loop, and a resumed
HITL call starts without a fresh guard. Do not document a round limit for the
OpenAI, Anthropic or Bedrock `ask()` loops: this feature adds none.

## Gotchas

- **A low threshold cuts real recoveries.** In the 64 benchmark runs that
  recovered from a failing search, the longest failure streak before recovery
  was 1 in 30 runs, 2 in 24, 3 in 8 and 4 in 2. A threshold of `3` would have
  cut 10 recoveries, `4` would have cut 2, and `5` cuts none. This is why the
  default is `5`, not the prototype's `3`.
- **The default still limits the unrecoverable case.** The spec §1 threshold
  analysis estimates that `5` removes about 45% of the wasted searches in
  `hard_trap` (4.8 executed instead of 8.8). The tool-level prototype at
  threshold 3 cut `hard_trap` tool calls from 9.8 to 4.9 and tokens from 18.9K
  to 9.8K, and no run reached the harness cap (3 did without it). Its cost was
  visible in `trap`: pass count fell from 16/24 to 9/24. That tradeoff is why
  threshold 5 is the core default and why strict search agents may still lower
  it explicitly.
- **Empty is not always failure.** `classify_tool_outcome` treats `None`,
  whitespace-only strings, empty lists/tuples/dicts, and common empty envelopes
  as empty. An envelope qualifies only when at least one of `hits`, `results`,
  `items`, `documents`, `rows` or `total` is present, every present collection
  key is empty, and `total` (when present) is `0`. A legitimate “no results”
  answer still counts toward the streak. A toolkit whose normal answer is an
  empty list should return a non-empty envelope (for example a status field)
  or be used with a higher threshold.
- **Successful polling is preserved.** Only signatures recorded as error or
  empty are refused. A repeated successful `plan_status`, `computer_screenshot`
  or any other polling call executes every time, and any non-error, non-empty
  result resets that tool's consecutive-failure counter to zero.
- **Authorization-required is neutral.** A `ToolResult` with
  `status="authorization_required"` (the user must connect an account before
  the tool can run) is neither error nor empty, whatever its `.result`. It is
  never cached for duplicate blocking, so the same call can run again once the
  account is connected, and it leaves the tool's consecutive-failure counter
  unchanged: it neither counts toward exhaustion nor resets it.
- **Duplicate blocking is exact, not semantic.** `canonical_call_signature`
  sorts mapping keys and serialises values deterministically, so argument key
  order does not matter. Different arguments are a different signature; they
  can run, but they still count toward the same tool's exhaustion streak.
- **A batch in one round can cross the threshold before the round ends.**
  Outcomes are recorded as parallel calls complete, so several calls to one
  tool can exhaust it inside one round. Calls already dispatched in that round
  still run; later rounds receive `tool_exhausted` refusals without dispatch.
- **Refusals are not exceptions.** Provider loops forward the refusal payload
  to the model as a normal tool result. That is what makes blocking
  provider-independent, and why providers without halting can spend rounds on
  cheap refusals until their own loop stops.
- **The pandas hint is opt-in.** The `data_variable` sentence is added only
  when `include_data_variable_hint=True` (Google passes
  `_has_pandas_repl_tool()`), or when you set `extra_loop_hint`. Both
  `build_loop_note()` and `build_forced_synthesis_prompt()` are domain-neutral
  by default.

## Tool efficiency (FEAT-1036)

The tool-efficiency layer adds profiles, limits, trusted completion, and reuse exclusions to the existing guard. It is designed to reduce unnecessary tool calls and improve response times by leveraging trusted tool results and enforcing round limits.

### Profiles and Limits

The tool-efficiency policy supports three profiles:

- **fast**: Targets 2 tool rounds.
- **balanced**: Targets 5 tool rounds (default).
- **thorough**: Targets 10 tool rounds.

A configured `max_tool_rounds` (1–50) overrides the profile default. The effective ceiling is the minimum of the requested limit, any existing `max_iterations`, stricter caller limit, and client hard ceiling. Reserve one synthesis generation where the provider permits it.

### Supported Clients

- **Google chat and stream**: Enforce the limits and support trusted completion.
- **Other clients**: Receive portable agent instructions and their existing guard behavior.

### Trusted Completion

A tool can declare `result_sufficient_for_answer` as a hint. A trusted agent hook must confirm that this successful round covers all outstanding intents. The default declines early termination. For a confirmed complete result, disable further tools for one synthesis using the current output contract.

### Reuse Exclusions

Reuse is disabled for:

- Writes
- Files
- Volatile tools
- Sensitive data
- Resolver or output guards present
- Oversized results

### Synthetic Two-Call Example

A synthetic complete cluster result with trusted coverage causes one tool dispatch and one synthesis. No skill lookup, exploratory Python, or `to_json` round is needed. Validate dates, rates, samples, and all matched clusters in normal and streamed replies.

## Related

- [AbstractClient](abstract-client.md) — the constructor keyword, entry adapters and tool-dispatch gate.
- [Token budgets](token-budgets.md) — the outer `budget_entry` wrapper and `budget_supported_methods`.
