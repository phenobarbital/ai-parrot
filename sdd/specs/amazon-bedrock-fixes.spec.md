---
type: feature
base_branch: dev
projects:
  - ai-parrot
  - ai-parrot-client-amazon
tags:
  - clients
  - bedrock
  - nova
  - mantle
  - tool-loop
  - botocore
docs:
  policy: required
  pages:
    - wiki/clients/bedrock-converse.md
    - wiki/clients/openai-compatible.md
    - wiki/clients/bedrock-mantle.md
  api_modules:
    - parrot.clients.amazon.bedrock
    - parrot.clients.openai_base
---

# Feature Specification: Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E

**Feature ID**: FEAT-1015
**Date**: 2026-12-11
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.0

---

## 1. Motivation & Business Requirements

> Source: `sdd/proposals/amazon-bedrock-fixes.proposal.md` (research-first proposal, confidence high).

### Problem Statement

Three defects were reported against the Bedrock clients, with a request for a live test that proves
the fixes hold across the Nova text models.

1. **Unbounded tool loop.** `BedrockConverseBase.ask()` and `resume()` loop on `while True`; the only
   exits are a non-`tool_use` stop reason and a token-budget denial. `ask_stream()` stops after 25
   rounds and returns whatever text was streamed, without asking the model for an answer. A tool
   error goes back to the model as an error `toolResult` and the loop continues. The reported case:
   a PageIndex question (`q03`) where Nova called `pageindex_read_segments` about 100 times with a
   `doc_id` that does not exist and was cut by a 240 s outer timeout; Gemini recovers from the same
   error because `GoogleGenAIClient` has `max_iterations` (default 15) and a tools-disabled
   synthesis turn. Bedrock Mantle has the same gap through `OpenAIBaseClient`: its `ask()` loop is
   uncapped and its stream loop stops at 25 rounds without a final turn.
2. **Key authentication fails on a current botocore.** `_StaticBedrockTokenProvider.load_token(self)`
   takes no keyword. botocore 1.40.61 and later call `load_token(signing_name=...)`. Reproduced for
   this spec with botocore 1.41.5: `TypeError: _StaticBedrockTokenProvider.load_token() got an
   unexpected keyword argument 'signing_name'`. `uv.lock` already resolves botocore 1.40.61; the
   shared development venv holds 1.35.36, which hides the failure locally.
3. **`promptCaching` rejected by Nova.** `prompt_cache` used to add
   `additionalModelRequestFields.promptCaching`. PR #2357 (`48a41a0557`) removed it on `dev` on
   2026-12-11; no release contains the fix yet. This item needs live verification, not code.

### Goals

- **G1 — Bounded Converse tool loop.** `BedrockConverseBase.ask()` and `resume()` run at most
  `max_iterations` tool rounds (default 15 for this client) and, if the model still asks for
  tools, make one tools-disabled synthesis request, so the caller gets an answer instead of an
  endless loop. Same behaviour as `GoogleGenAIClient`.
- **G2 — Bounded Mantle tool loop.** The same limit and synthesis turn in
  `OpenAIBaseClient._run_tool_call_loop` (used by `ask()` and `resume()`), which is the loop
  `BedrockMantleClient` runs. The mechanism is in the base class; the default is per client:
  `BedrockMantleClient` sets 15, `OpenAIBaseClient` itself keeps no limit, so every other
  OpenAI-compatible client behaves as today unless it opts in.
- **G3 — Caller control.** The limit is a per-call argument on `ask()` and a client-level default
  (a class attribute each client sets, overridable at construction). `AbstractBot` already
  forwards `max_iterations` to any client whose `ask()` names it.
- **G4 — Observable.** An answer produced by the synthesis turn is marked on the returned
  `AIMessage`.
- **G5 — Key auth on botocore ≥ 1.40.61.** `load_token` accepts the keywords botocore passes.
- **G6 — Live evidence.** A `real_llm` test module exercises `nova-pro`, `nova-lite`, `nova-micro`
  and `nova-2-lite` on Converse, plus a Mantle leg, covering: an answer at `max_iterations`, a
  bounded run with a tool that always fails, key auth on botocore ≥ 1.40.61, and `prompt_cache`.

### Non-Goals (explicitly out of scope)

- Prompt-cache code. `promptCaching` is already gone on `dev` (PR #2357); this feature only
  verifies it live (G6).
- `AbstractClient._execute_tool`, `AbstractClient.__init_subclass__` and
  `parrot/clients/tool_loop_guard.py` — they belong to FEAT-1013, which is in flight.
- A round limit in `AnthropicClient`. It stays with the FEAT-1013 extension.
- `PageIndexToolkit` error messages for an unknown `doc_id` (guided tool errors are a FEAT-1013
  non-goal).
- Boto pins in any `pyproject.toml`, and `uv.lock`.
- Re-aligning the shared development venv with `uv.lock`.
- **`ask_stream()` in both clients.** Owner decision (2026-12-11): a stream call gets no
  `max_iterations` limit. Both stream loops stay exactly as they are, their existing 25-round
  safety cap included; no argument, no synthesis turn, no marker.
- A default limit for OpenAI-compatible clients other than `BedrockMantleClient`. Owner decision
  (2026-12-11): the default is per client, so each client sets its own when it wants one.
- Deferred: adopting `ToolLoopGuard` (spiral halt, `loop_note`) in the Bedrock and OpenAI loops —
  build it once FEAT-1013 M1/M2 are on `dev`.
- Deferred: a `max_iterations` argument on `resume()` — the abstract `resume()` signature is shared
  by every client and no caller passes one; `resume()` uses the client-level default.
- Deferred: a `max_iterations` argument and the G4 marker on the `ask()` overrides of
  `OpenAIClient` and `MetaClient` — they call `_run_tool_call_loop` and stay unbounded unless the
  client is built with `max_iterations=`; build the argument when a caller needs a per-call value.
- Deferred: a different synthesis wording per stop cause — the existing finalization instruction
  is reused; build it if the live run shows models answering poorly with it.
- Deferred: a synthesis turn when a stream reaches its 25-round safety cap — build it if a
  stream is seen ending there without an answer.

---

## Governing Decisions

Automated decision-audit evidence is pending regeneration for revision 0.3; see Consequences.

## 2. Architectural Design

### Overview

**Meaning of `max_iterations`.** A *tool round* is one model response whose tool calls the client
executes. A call runs at most `max_iterations` tool rounds, and the request that follows the last
allowed round is an ordinary one, with tools enabled. If the model answers there, the call ends as
it does today. If it asks for tools again, those calls are **not executed**, that response is
discarded, and one **synthesis turn** is sent: the conversation up to the last executed round,
tools disabled, plus an instruction to answer from what is already available. A call therefore
makes at most `max_iterations + 2` model requests (a fallback-model retry and a token-budget
finalization are not counted). This is the behaviour of `GoogleGenAIClient`
(owner decision, 2026-12-11: keep the separate synthesis turn for compatibility). A call that
ends within the limit sends the same requests and payloads as today.

**Value resolution.** `max_iterations=None` (the default of the new argument) means the client's
`max_iterations` attribute. That attribute is a per-client class default: `15` on
`BedrockConverseBase` (so on `NovaClient` and `BedrockConverseClient`) and on
`BedrockMantleClient`; `None` — no limit, today's behaviour — on `OpenAIBaseClient`. The
`max_iterations=` constructor keyword overrides it for one instance. A resolved value that is
neither `None` nor an `int >= 1` (a `bool` included) raises `ValueError` before any request is
sent. On `BedrockConverseBase` the resolved value is never `None`.

**Streaming is not touched.** `ask_stream()` of both clients keeps its code and its 25-round
safety cap (Non-Goals).

**Synthesis turn on Bedrock Converse.** Converse rejects a request that carries `toolUse` /
`toolResult` blocks without `toolConfig` (live check for this spec, 2026-12-11, `nova-lite`:
`ValidationException: The toolConfig field must be defined when using toolUse and toolResult
content blocks`). The token-budget path already solves this:
`BedrockBudgetAdapter.prepare_finalization()` deep-copies the payload, removes `toolConfig`,
rewrites every tool block as text and appends the finalization instruction. The synthesis turn
reuses it through one new helper, `_round_limit_payload()`, applied to the request payload as it
stands after the last executed round (the discarded response is never added to it). The resulting
payload is then dispatched by the **existing loop body** as one more iteration, so budget
admission (`_budgeted_attempt`, phase `work`), the fallback-model retry, usage accumulation and
lifecycle events apply to it unchanged. A token-budget denial of the synthesis turn falls into the
existing `_finalize_budgeted` path. The usage of the discarded response is still accumulated.

**Synthesis turn on the OpenAI wire.** The discarded response is not appended to `messages` (an
assistant message with unanswered `tool_calls` is invalid on this wire). The request keeps `tools`
and sets `tool_choice="none"`, and one `user` message with the instruction is appended. The tool
history stays protocol-valid, so no rewrite and no budget adapter are needed. Bedrock Mantle
accepts this shape (live check, 2026-12-11, `openai.gpt-oss-120b`, us-east-2:
`finish_reason="stop"`, no tool calls). When the request carries no `tools`, only the instruction
message is added.

The OpenAI synthesis request uses the **existing next-completion dispatch block**, including
`_BUDGET_CALL_CTX` advancement, `BudgetExhausted` handling, duration measurement and usage
accumulation. Before dispatch, its context has the same `call_id`, `round_number=N + 2` and
`phase="work"`. With usage tracking enabled, totals include every response: the executed tool
rounds, the discarded response on request N + 1 and the synthesis response on request N + 2.
The discarded response remains absent from `messages`; discarding its content does not discard
its billed usage. Do not add a direct completion-and-break branch that bypasses these steps.

**Budget precedence on both wires.** If admission denies the round-limit synthesis request, use
the existing owner-only budget finalization path (`_finalize_budgeted` on Converse,
`_finalize_budgeted_chat` on OpenAI), retaining its single-finalization claim, reserved allowance,
child-scope propagation and partial-answer error behavior. A successful budget finalization sets
`stop_reason="budget_exhausted"` and the existing forced-answer state. It is not a successful
round-limit synthesis response: omit `max_iterations_reached`. If finalization is unavailable or
fails, propagate `BudgetExhausted` as today; never execute tools from a terminal response.

**A synthesis turn that still asks for tools.** Its tool calls are not executed. The loop ends and
the text of that response, possibly empty, is returned. When a token-budget scope exists, call
`scope.ledger.set_answer_complete(False)` before building its report, in both `ask()` and
`resume()`. On Converse, detect either `stopReason == "tool_use"` or any `toolUse` content block;
on the OpenAI wire, detect non-empty `result.tool_calls`. The returned
`metadata["token_budget"]["answer_complete"]` must be `False` even if some text was returned.
Never reset an already-incomplete ledger to `True`; no budget report is introduced for a call
without a budget scope.

**Marker (G4).** `AIMessage.metadata["max_iterations_reached"] = True` on an answer produced by the
synthesis turn, set by `BedrockConverseBase.ask/resume` and `OpenAIBaseClient.ask/resume`. The key
is absent otherwise, including when the model answered on the request after the last allowed
round or budget finalization replaced a denied synthesis request. `stop_reason` keeps the
provider's value for ordinary round-limit synthesis; budget termination takes precedence as
specified above. A warning is logged with the limit.

**Token provider (G5).** `load_token` takes `**kwargs` and ignores them.

### Component Diagram
```
AbstractBot.ask ── forwards max_iterations when the client's ask() names it (bots/base.py:1920)
        │
        ├─▶ BedrockConverseBase.ask / resume                 (NovaClient, BedrockConverseClient; default 15)
        │       tool round 1..N      ──▶ _execute_tool ──▶ toolResult
        │       request N+1 (tools)  ──▶ answer ─▶ done, as today
        │                            └─▶ tool_use ─▶ not executed, response discarded
        │                                 ──▶ _round_limit_payload()
        │                                       └─▶ BedrockBudgetAdapter.prepare_finalization()   (existing)
        │                                 ──▶ same loop body: _budgeted_attempt ▶ _sdk_create
        │
        └─▶ OpenAIBaseClient.ask / resume ─▶ _run_tool_call_loop
                (BedrockMantleClient: default 15 · other subclasses: no limit unless they opt in)
                request N+1 still has tool_calls ──▶ _round_limit_request()  (instruction + tool_choice="none")
                                                 ──▶ existing dispatch + budget handling + usage accumulation

ask_stream() of both clients: unchanged.

botocore Session.get_auth_token(signing_name=…) ─▶ _StaticBedrockTokenProvider.load_token(**kwargs)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `BedrockConverseBase` | modifies | `ask`, `resume` loops; `__init__`; two new private helpers. `ask_stream` untouched |
| `BedrockBudgetAdapter.prepare_finalization` | uses | builds the tools-disabled payload; not modified |
| `_StaticBedrockTokenProvider` | modifies | `load_token` signature |
| `OpenAIBaseClient` | modifies | `_run_tool_call_loop`, `ask`, `resume`, `__init__`; two new private helpers. `ask_stream` untouched |
| `BedrockMantleClient` | modifies | one class attribute: `max_iterations = 15` |
| `NovaClient`, `BedrockConverseClient` | inherit | no edit; they override none of the loops |
| other `OpenAIBaseClient` subclasses | inherit | no edit, no behaviour change (default `None`) |
| `AbstractBot` | none | already forwards `max_iterations` by signature inspection |
| `AbstractClient` (`clients/base.py`) | none | not modified |

### Data Models

None. The only new datum is the `AIMessage.metadata["max_iterations_reached"]` key.

### New Public Interfaces
```python
# Per-client default (class attribute) and constructor keyword:
BedrockConverseBase.max_iterations: int = 15            # BedrockConverseBase(..., max_iterations: Optional[int] = None)
OpenAIBaseClient.max_iterations: int | None = None      # OpenAIBaseClient(..., max_iterations=...)
BedrockMantleClient.max_iterations = 15

# Per-call argument:
BedrockConverseBase.ask(..., max_iterations: Optional[int] = None)
OpenAIBaseClient.ask(..., max_iterations: int | None = None)
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: token provider keywords | R6 | `_StaticBedrockTokenProvider.load_token` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:214` | G5, AC 9 | one signature change | ~2 |
| M2: Converse round limit | R7 | `BedrockBudgetAdapter.prepare_finalization` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py:184`; `_get_budget_adapter` — verified: `bedrock.py:526`; the existing loop bodies (`bedrock.py:1424`, `2186`). Nothing bounds the loops: Does NOT Exist `BedrockConverseBase.max_iterations` (query: `grep -n "max_iterations" packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`) | G1, G3, G4, AC 1–5, 8, 19, 21 | 1 attribute, 1 constructor keyword, 2 private helpers, 1 argument, 2 loop edits | ~55 |
| M3: Mantle / OpenAI-wire round limit | R7 | `_run_tool_call_loop` — verified: `packages/ai-parrot/src/parrot/clients/openai_base.py:536`; `_chat_completion` — verified: `openai_base.py:291`. Nothing bounds `ask()`: Does NOT Exist `OpenAIBaseClient.max_iterations` (query: `grep -n "max_iterations" packages/ai-parrot/src/parrot/clients/openai_base.py`) | G2, G3, G4, AC 1–4, 6–8, 19–21 | 1 constant, 2 attributes (base `None`, Mantle `15`), 1 constructor keyword, 2 private helpers, 2 arguments, 1 loop edit | ~50 |
| M4: live Nova / Mantle E2E | R7 | conventions of `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py:48` (`real_llm` marker, credential preflight only; not its broad error classifier), bearer isolation from `test_bedrock_credentials.py:117-136`. No live tool-loop test exists: Does NOT Exist `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` (query: `grep -rln "real_llm" packages/*/tests \| xargs grep -ln "max_iterations"`) | G6, AC 10–12, 22–24 | live test module and offline contract tests | 0 |
| M5: FEAT-1013 cross-reference | R6 | `sdd/specs/google-tool-loop-guards.spec.md:83`, `:805` | proposal §3 "What Changes" | one revision note | 0 |
| M6: documentation | R7 | `wiki/clients/openai-compatible.md`, `wiki/clients/bedrock-mantle.md` (existing pages). No Converse page: Does NOT Exist `wiki/clients/bedrock-converse.md` (query: `ls wiki/clients/`) | AC 13 | 1 wiki page, 2 page updates | 0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 5 · est. new LOC 107

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: token provider keywords | yes | exact signature in the skeleton; one test | — |
| M2: Converse round limit | yes | signatures, helper contracts, marker key, loop rules (§2, §7) all fixed | — |
| M3: Mantle / OpenAI-wire round limit | yes | same | — |
| M4: live Nova / Mantle E2E | yes | scenario table in §4 fixes tools, limits and assertions | the live *run* itself is a host step (§7) |
| M5: FEAT-1013 cross-reference | yes | wording in the module | — |
| M6: documentation | yes | page list and content outline in §10 | — |

### Module 1: Token provider keywords
- **Path**: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
- **Responsibility**: Let botocore ≥ 1.40.61 load the static Bedrock API key.
- **Depends on**: nothing
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py  (modifies :214)
  class _StaticBedrockTokenProvider:  # verified: bedrock.py:195
      def load_token(self, **kwargs: Any) -> _StaticBedrockTokenProvider:  # was load_token(self) — verified: bedrock.py:214
          """Return self — this provider is its own (already-loaded) token.

          Accepts and ignores keywords: botocore >= 1.40.61 calls
          ``load_token(signing_name=...)``; older versions call it with no argument.
          """
  ```

### Module 2: Converse round limit
- **Path**: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
- **Responsibility**: Bound the `ask()` and `resume()` tool loops and produce the synthesis turn
  (§2). `ask_stream()` is not edited.
- **Depends on**: nothing (shares `bedrock.py` with Module 1)
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py  (modifies)
  class BedrockConverseBase(AbstractClient):  # verified: bedrock.py:223
      #: This client's default number of tool rounds per ask()/resume() call.
      max_iterations: int = 15

      def __init__(
          self,
          ...,                                            # unchanged, verified: bedrock.py:252-265
          aws_bearer_token: Optional[str] = None,         # verified: bedrock.py:265
          max_iterations: Optional[int] = None,           # NEW — None keeps the class default
          **kwargs,
      ):
          """... max_iterations: client-level tool-round limit; validated by _resolve_max_iterations."""

      def _resolve_max_iterations(self, max_iterations: Optional[int]) -> int:
          """Return the tool-round limit for one call.

          ``None`` resolves to ``self.max_iterations``. Raises ``ValueError`` when the
          resolved value is not an ``int >= 1`` (``bool`` is rejected).
          """

      def _round_limit_payload(self, payload: Dict[str, Any], *, all_tool_calls: List[ToolCall]) -> Dict[str, Any]:
          """Build the tools-disabled synthesis request.

          ``payload`` is the request as it stands after the last executed tool round; the
          discarded response is not part of it. Delegates to ``self._get_budget_adapter().prepare_finalization(frame)`` with
          ``frame = {"payload": payload, "completed_tool_calls": <successful calls, same
          shape as _finalize_budgeted, bedrock.py:597-601>, "pending_tool_calls": [],
          "answer_text": ""}``. Never mutates ``payload``. Logs one warning with the limit.
          """

      async def ask(self, prompt: str, ..., guardrail_version: Optional[str] = None,  # verified: bedrock.py:1250-1269
                    max_iterations: Optional[int] = None) -> AIMessage:
          """... max_iterations: tool rounds allowed; None uses the client default. When the
          model still requests tools after that many rounds, those calls are not executed and
          one tools-disabled synthesis request is sent. Sets
          metadata["max_iterations_reached"] = True when the answer came from that request."""

      async def resume(self, session_id: str, user_input: str, state: Dict[str, Any],
                       tools: list | None = None) -> AIMessage:  # signature unchanged — verified: bedrock.py:2090
          """... bounded by the client-level max_iterations, counted from this resume() call."""
  ```

### Module 3: Mantle / OpenAI-wire round limit
- **Path**: `packages/ai-parrot/src/parrot/clients/openai_base.py`,
  `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`
- **Responsibility**: Give `_run_tool_call_loop` an optional limit and the synthesis turn (§2), and
  set the Mantle default. `ask_stream()` is not edited.
- **Depends on**: nothing
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/clients/openai_base.py  (modifies)

  #: Instruction appended for the tools-disabled synthesis turn. Same wording as
  #: parrot.clients.amazon.budget.FINALIZATION_INSTRUCTION (budget.py:32), which core cannot import.
  ROUND_LIMIT_INSTRUCTION: str = "Answer from the information already available. Do not request tools."

  class OpenAIBaseClient(AbstractClient):  # verified: openai_base.py:74
      #: Per-client default number of tool rounds per ask()/resume() call. None = no limit
      #: (the behaviour before FEAT-1015); a subclass that wants a limit sets its own value.
      max_iterations: int | None = None

      def __init__(self, api_key: str | None = None, base_url: str | None = None, **kwargs):  # verified: openai_base.py:115
          """... kwargs may include ``max_iterations`` (popped like ``timeout``, openai_base.py:141)."""

      def _resolve_max_iterations(self, max_iterations: int | None) -> int | None:
          """Return the tool-round limit for one call, or None for no limit.

          ``None`` resolves to ``self.max_iterations``. Raises ``ValueError`` when the
          resolved value is neither ``None`` nor an ``int >= 1`` (``bool`` is rejected).
          """

      @staticmethod
      def _round_limit_request(messages: list[dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]:
          """Prepare the tools-disabled synthesis request.

          Appends ``{"role": "user", "content": ROUND_LIMIT_INSTRUCTION}`` to ``messages``
          in place and returns a copy of ``args`` with ``tool_choice="none"`` when ``args``
          carries ``tools`` (otherwise an unchanged copy). Never mutates ``args``.
          """

      async def _run_tool_call_loop(
          self, *, result: Any, response: Any, messages: list[dict[str, Any]], model_str: str,
          use_tools: bool, args: dict[str, Any], ...,                 # unchanged, verified: openai_base.py:536-553
          default_tool_name: str | None = None,                       # verified: openai_base.py:553
          max_iterations: int | None = None,                          # NEW
      ) -> tuple:
          """... Runs at most ``max_iterations`` tool rounds (None: client default; a resolved
          None means no limit). When a response still carries tool calls after that many
          rounds, they are not executed, that response is not appended to ``messages``, and
          one synthesis request built by _round_limit_request is sent; tool calls in its
          response are not executed either. Dispatch, budget-denial finalization, round
          context and usage accumulation use the existing shared block. An active budget
          ledger is marked incomplete if the terminal response still requests tools.
          The 5-tuple is unchanged: with a limit N and no budget-forced termination, the
          returned ``round_number`` equals N + 2 exactly when synthesis returned a response.
          Budget finalization retains the existing ``_BUDGET_CALL_CTX['forced']`` signal."""

      async def ask(self, prompt: str, ..., lazy_loading: bool = False,  # verified: openai_base.py:809-821
                    max_iterations: int | None = None) -> AIMessage:
          """... sets metadata["max_iterations_reached"] = True when synthesis returned a
          response and budget finalization did not replace it; otherwise omits the key."""

      async def resume(self, session_id: str, user_input: str, state: dict[str, Any],
                       tools: list | None = None) -> AIMessage:  # signature unchanged — verified: openai_base.py:1120
          """... bounded by the client-level max_iterations, if any; sets the same marker.
          Budget-forced answers use stop_reason="budget_exhausted" and omit that marker."""

  # packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py  (modifies)
  class BedrockMantleClient(OpenAIBaseClient):  # verified: mantle.py:36
      #: Mantle's default number of tool rounds per ask()/resume() call.
      max_iterations: int | None = 15
  ```

### Module 4: Live Nova / Mantle E2E
- **Path**: `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` (new),
  `packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py` (new, offline tests)
- **Responsibility**: Live proof of G1, G2, G5 and the prompt-cache fix across the Nova text models.
  Scenarios, tools and assertions are fixed in §4 "Live scenarios". The offline module imports
  and exercises the live module's private helpers without invoking AWS or inheriting its markers;
  it validates error classification, credential isolation and non-vacuous failure evidence.
- **Depends on**: Module 1, Module 2, Module 3
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py  (new)
  pytestmark = [pytest.mark.real_llm, pytest.mark.asyncio]   # same gate as test_bedrock_live_matrix.py:48

  NOVA_MODELS = ("nova-pro", "nova-lite", "nova-micro", "nova-2-lite")   # verified: amazon/models.py:225-230
  MANTLE_MODEL = "openai.gpt-oss-120b"                                    # verified: amazon/nova/mantle.py:103

  def _is_model_unavailable(exc: Exception) -> bool:
      """Return True only for the structured provider code/status and message allowlist in §4."""

  def _make_key_auth_client(monkeypatch: pytest.MonkeyPatch, *, api_key: str,
                            region: str) -> BedrockConverseClient:
      """Isolate AWS_CREDENTIALS with monkeypatch and construct a client with explicit bearer
      key and region, no profile or static-key arguments. Does not open the SDK client."""

  def _assert_failing_tool_evidence(tool_calls: list[ToolCall]) -> None:
      """Assert a non-empty list of read_segments calls, each with a doc_id-not-found error.
      A direct answer without a tool execution fails this assertion."""
  ```

### Module 5: FEAT-1013 cross-reference
- **Path**: `sdd/specs/google-tool-loop-guards.spec.md`
- **Responsibility**: Record that FEAT-1015 delivers the round limit and tools-disabled final turn
  for `BedrockConverseBase` and `OpenAIBaseClient`, so the FEAT-1013 extension keeps only
  `AnthropicClient` and the guard adoption. One sentence appended to the Non-Goal at line 83, one
  to the resolved question at line 805, and one Revision History row. No other text changes.
- **Depends on**: nothing
- **Interface Skeleton**: none (documentation edit).

### Module 6: Documentation
- **Path**: `wiki/clients/bedrock-converse.md` (new), `wiki/clients/openai-compatible.md`,
  `wiki/clients/bedrock-mantle.md`
- **Responsibility**: The pages listed in §10.
- **Depends on**: Module 2, Module 3 (names and defaults)
- **Interface Skeleton**: none (documentation).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_load_token_accepts_signing_name` | Module 1 | `load_token(signing_name="bedrock")` and `load_token()` both return the provider |
| `test_ask_synthesis_after_max_iterations` | Module 2 | `_sdk_create` returns `tool_use` while the payload has `toolConfig`; with `max_iterations=3` there are 5 requests, the tool runs 3 times, the 4th request still has `toolConfig`, the 5th has no `toolConfig` and no `toolUse`/`toolResult` block, the answer text is returned and the marker is set |
| `test_ask_answer_on_request_after_last_round` | Module 2 | 3 tool rounds then a text answer with `max_iterations=3`: 4 requests, every payload keeps `toolConfig`, no marker |
| `test_ask_below_limit_is_unchanged` | Module 2 | 2 tool rounds then an answer: 3 requests, every payload keeps `toolConfig`, no marker |
| `test_synthesis_tool_use_not_executed` | Module 2 | parameterize `ask`/`resume`, with and without a budget scope, and `stopReason="tool_use"` versus a `toolUse` block under another stop reason; terminal tools never run, the iteration marker is set, and an active budget report has `answer_complete=False` even with non-empty text; unbudgeted calls gain no budget report |
| `test_resume_uses_client_default` | Module 2 | a client built with `max_iterations=2` bounds `resume()` and sets the marker |
| `test_default_is_15` | Module 2 | `BedrockConverseClient` and `NovaClient` built without the keyword have `max_iterations == 15` |
| `test_invalid_max_iterations_raises` | Module 2 | `0`, `-1`, `True` and `"3"` raise `ValueError` before any request, per call and at use of a bad client default |
| `test_synthesis_budget_denial_uses_finalize_budgeted` | Module 2 | parameterize `ask`/`resume`; ordinary synthesis admission is denied, the root uses exactly one reserved finalization, reports `stop_reason="budget_exhausted"`, omits the iteration marker and never executes terminal tools; child scopes or an unavailable final allowance propagate `BudgetExhausted` with partial-answer evidence |
| `test_ask_stream_is_untouched` | Module 2 | `ask_stream` has no `max_iterations` parameter and its 25-round cap is still in the source |
| `test_loop_synthesis_after_max_iterations` | Module 3 | fake completion returns tool calls while `tool_choice != "none"`; with `max_iterations=3` there are 5 completions, the 4th unchanged, the 5th with `tool_choice="none"`, `tools` kept, the instruction as last message and no assistant message for the discarded response; `round_number == 5` |
| `test_loop_answer_on_request_after_last_round` | Module 3 | 3 tool rounds then an answer: 4 completions, no instruction, `round_number == 4` |
| `test_loop_without_limit_is_unchanged` | Module 3 | resolved limit `None`: 20 tool rounds run, no instruction message, `tool_choice` untouched |
| `test_loop_synthesis_tool_calls_not_executed` | Module 3 | parameterize `ask`/`resume`, with and without a budget scope; synthesis tool calls never execute, the iteration marker is set, and an active budget report has `answer_complete=False` even with non-empty text; unbudgeted calls gain no budget report |
| `test_loop_synthesis_accumulates_usage_and_advances_budget_round` | Module 3 | distinct usage on every completion with `track_usage=True`; returned totals and `ask()` usage include both discarded and synthesis responses exactly once; `round_number` and `usage.extra_usage["rounds"]` are N + 2, the synthesis reservation has the original `call_id`, round N + 2 and phase `work`; `track_usage=False` remains supported |
| `test_mantle_synthesis_budget_denial_finalizes` | Module 3 | parameterize `ask`/`resume`; deny ordinary synthesis admission while the root's final allowance is available; exactly one `_finalize_budgeted_chat` dispatch runs in phase `final`, forced state is preserved, `stop_reason="budget_exhausted"`, no iteration marker or terminal tool execution |
| `test_mantle_synthesis_budget_denial_propagates` | Module 3 | child scope, already-claimed finalization, exhausted final allowance and failed final request propagate `BudgetExhausted` with partial-answer evidence; no extra completion or tool execution |
| `test_round_limit_request_without_tools` | Module 3 | `args` without `tools`: instruction appended, no `tool_choice` added, `args` not mutated |
| `test_ask_sets_marker` / `test_resume_sets_marker` | Module 3 | marker present only when synthesis returned a response without budget-forced termination; absent for a normal N + 1 answer and for budget finalization replacing denied synthesis |
| `test_invalid_max_iterations_raises` | Module 3 | `0`, `-1`, `True` and `"3"` raise `ValueError`; `None` is accepted |
| `test_per_client_defaults` | Module 3 | `OpenAIBaseClient.max_iterations is None`; `BedrockMantleClient.max_iterations == 15`; `BedrockMantleClient(max_iterations=2)` stores 2 and bounds `ask()` |
| `test_ask_stream_is_untouched` | Module 3 | `ask_stream` has no `max_iterations` parameter |
| `test_live_unavailability_classifier` | Module 4, offline contract | each allowlisted provider code/status plus message skips; `ValidationException` for malformed tool history or `promptCaching`, generic 403/404, unrelated resource errors, authentication failures and unknown errors do not skip |
| `test_live_key_auth_isolated_from_profiles` | Module 4, offline contract | seed a profile key pair and ambient SigV4 variables; `_make_key_auth_client` isolates the profile map, resolves only the explicit bearer key, and its SDK client has `meta.config.signature_version == "bearer"`; use a dummy key and no inference request |
| `test_live_failure_evidence_requires_execution` | Module 4, offline contract | `_assert_failing_tool_evidence` rejects an empty list, wrong tool name, successful call and wrong error; accepts recorded `read_segments` calls with `doc_id not found` errors |

> One row per behaviour with logic in NEW code (ladder R7): a branch, a loop, a parser,
> money, security. Reused code (R2–R5) is tested where it lives — no rows for it here.

### Integration Tests
| Test | Description |
|---|---|
| existing `test_bedrock_multiround_usage.py` | usage accumulation and round events unchanged below the limit |
| existing `test_token_budget_bedrock.py`, `test_token_budget_mantle.py` | budget finalization unchanged |
| existing `test_tool_loop_capability.py` | the AST audit of client tool loops still passes |

### Live scenarios (`real_llm`, Module 4 — never part of the Validation Contract)

Client construction and credential preflight follow `test_bedrock_live_matrix.py`, except for
the isolated bearer construction in L3 below. **Do not reuse its `_classify` or
`_UNAVAILABLE_MARKERS`: they treat every `ValidationException` as unavailability.** Each call
has a wall-clock timeout of 120 s. Collect recorded tool calls and errors before asserting the
scenario; a timeout or a scenario that did not exercise its required path is a failure.

**Availability allowlist.** `_is_model_unavailable` reads the provider's structured error
code/status and its message (case-insensitive); it returns `True` only for these combinations:

| Wire | Structured code/status | Required message evidence |
|---|---|---|
| Converse | `response["Error"]["Code"] == "AccessDeniedException"` | contains `model` and either `access denied`, `not authorized`, or `don't have access` |
| Converse | `response["Error"]["Code"] == "ResourceNotFoundException"` | contains `model` and either `not found` or `does not exist` |
| Mantle | `status_code == 403` | provider message contains `model` and either `access denied`, `not authorized`, or `don't have access` |
| Mantle | `status_code == 404` | provider message contains `model` and either `not found` or `does not exist` |

All other errors fail, including every `ValidationException`, generic 403/404, invalid credentials,
DNS/connection errors, timeouts and unknown error shapes. Inspect only the provider error message,
not an exception string containing the request URL or payload. Missing structured fields fail
closed. Every allowed skip records the model, region, provider code/status and message, with no
credentials. A newly encountered availability error must be investigated before expanding this
allowlist; never infer unavailability from a bare `validationexception`, `not found` or `403`.

**L3 bearer isolation.** After credential/version preflight, `_make_key_auth_client` uses
`monkeypatch.setattr("parrot.clients.amazon.bedrock.AWS_CREDENTIALS", {})` and explicitly passes
`aws_bearer_token=key` and the configured region, with no `aws_id`, profile or static-key kwargs.
Assert the resolved static-key attributes are `None` and the bearer token is the supplied key.
Open the SDK client through the normal client lifecycle and assert
`client.client.meta.config.signature_version == "bearer"` before the inference request. The
fixture restores the profile map and closes the client even on failure. Do not log the key.

| ID | Wire / models | Setup | Assertions |
|---|---|---|---|
| L1 `answer_at_max_iterations` | Converse × 4 Nova models, `ask()` | tool `next_clue(step)` that always succeeds and tells the model to call it again with `step + 1`; `max_iterations=3` | returns in time; non-empty text; marker `True`; tool executed in exactly 3 rounds; `usage.extra_usage["rounds"] == 5` |
| L2 `failing_tool_is_bounded` | Converse × 4 Nova models, `ask()` | tool `read_segments(doc_id)` that always raises `ValueError("doc_id not found")`; explicitly prompt its use; `max_iterations=3` | returns in time; non-empty text; at most 5 model requests and 3 executed tool rounds (a round may contain multiple calls); `_assert_failing_tool_evidence` verifies at least one recorded `read_segments` execution and `doc_id not found` on every recorded call; an empty call list fails |
| L3 `key_auth_current_botocore` | Converse, `nova-lite` | `_make_key_auth_client` with isolated profile resolution and the explicit Bedrock API key; skipped unless `botocore >= 1.40.61` and a key is configured | SDK signature version is asserted `bearer` before dispatch; one-word answer, no `TypeError`; SigV4 selection fails the test |
| L4 `prompt_cache_accepted` | Converse × 4 Nova models | `prompt_cache=True`, a system prompt above the cache minimum, two identical calls; skipped when `_sdk_accepts_cache_point()` is `False` | no error on either call; `cacheWriteInputTokens` or `cacheReadInputTokens` above 0 across the two calls |
| L5 `mantle_answer_at_max_iterations` | Mantle, `openai.gpt-oss-120b`, `ask()` | as L1 | non-empty text; marker `True` |

### Validation Contract

tests:
- packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py
- packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py
- packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py
- packages/ai-parrot/tests/clients/test_bedrock_credentials.py
- packages/ai-parrot-client-amazon/tests/unit/test_bedrock_multiround_usage.py
- packages/ai-parrot-client-amazon/tests/unit/test_token_budget_bedrock.py
- packages/ai-parrot-client-amazon/tests/unit/test_token_budget_mantle.py
- packages/ai-parrot-client-amazon/tests/unit/test_bedrock_prompt_cache.py
- packages/ai-parrot/tests/clients/test_bedrock_converse.py
- packages/ai-parrot/tests/clients/test_bedrock_mantle.py
- packages/ai-parrot/tests/clients/test_tool_loop_capability.py
markers: none

### Test Data / Fixtures
```python
# Bedrock: mock the _sdk_create / _sdk_stream seams, as test_bedrock_multiround_usage.py does.
def _tool_round(tool_use_id: str, usage: dict, tool_name: str = "t") -> dict: ...   # same shape as that module
def _final_round(usage: dict, text: str = "done") -> dict: ...

# OpenAI wire: a fake call_completion passed to _run_tool_call_loop, and a patched
# _chat_completion for ask()/resume(); both record the kwargs of every request.
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

1. [ ] With a model that always requests tools and a limit N, `BedrockConverseBase.ask()` and
       `resume()` and `OpenAIBaseClient.ask()` and `resume()` each execute exactly N tool rounds,
       make exactly N + 2 model requests and return the synthesis turn's text. A model that
       answers on request N + 1 gets no synthesis turn.
2. [ ] Defaults are per client: 15 on `BedrockConverseBase` (`NovaClient`,
       `BedrockConverseClient`) and on `BedrockMantleClient`; `None` (no limit) on
       `OpenAIBaseClient` and its other subclasses. `max_iterations=` on the constructor changes
       it for one instance and `max_iterations=` on `ask()` for one call.
3. [ ] A resolved value that is neither an `int >= 1` nor (on the OpenAI wire) `None` raises
       `ValueError` before any request is sent.
4. [ ] `AIMessage.metadata["max_iterations_reached"]` is `True` exactly when the answer came from
       the round-limit synthesis response without budget-forced termination, and absent
       otherwise, including when a denied synthesis request is replaced by budget finalization.
5. [ ] The Converse synthesis request has no `toolConfig` and no `toolUse` / `toolResult` block,
       and is built by `BedrockBudgetAdapter.prepare_finalization`.
6. [ ] The OpenAI-wire synthesis request keeps `tools`, sets `tool_choice="none"`, ends with the
       instruction message and carries no assistant message for the discarded response; with no
       `tools` it only gains the instruction message.
7. [ ] Tool calls returned after the last allowed round, and by a synthesis turn, are never
       executed.
8. [ ] A call that ends before the limit sends the same requests as before this feature (existing
       multi-round, budget and prompt-cache tests pass unmodified).
9. [ ] `_StaticBedrockTokenProvider("…").load_token(signing_name="bedrock")` returns the provider.
10. [ ] `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` exists, is marked
        `real_llm`, and is skipped without `PARROT_TEST_REAL_LLM=1`.
11. [ ] A live run of that module with `botocore >= 1.40.61` passes L1–L5 for `nova-pro`,
        `nova-lite`, `nova-micro`, `nova-2-lite` and the Mantle leg; only the availability errors
        explicitly allowlisted in §4 may skip a model, with the provider's error recorded.
        Request-validation errors fail. The run's output is saved to
        `artifacts/logs/feat-1015-live-e2e.txt` and summarised in the task's Completion Note.
12. [ ] The live run is made from an overlay environment; the shared `.venv` is not modified.
13. [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
14. [ ] `ruff check` passes on every touched file; the Validation Contract passes.
15. [ ] `sdd/specs/google-tool-loop-guards.spec.md` carries the FEAT-1015 note (Module 5).
16. [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
        External Dependencies (the §3 Necessity Ladder holds).
17. [ ] `AbstractClient` (`clients/base.py`), `tool_loop_guard.py`, every `pyproject.toml` and
        `uv.lock` are untouched.
18. [ ] `BedrockConverseBase.ask_stream()` and `OpenAIBaseClient.ask_stream()` are byte-identical
        to `dev` at `e8ac9cce7e` (no argument, no limit change, 25-round safety cap kept).
19. [ ] On both wires and in `ask()`/`resume()`, denied synthesis admission follows the existing
        owner-only budget finalization path exactly once. A successful budget-final answer has
        `stop_reason="budget_exhausted"`, preserved forced state and no iteration marker;
        child scopes and unavailable/failed finalization propagate `BudgetExhausted` with
        partial-answer evidence. No terminal response causes tool execution.
20. [ ] OpenAI synthesis uses the existing dispatch/accounting block: its reservation has the
        original `call_id`, round N + 2 and phase `work`; when usage tracking is enabled, totals
        include the discarded and synthesis responses exactly once. `ask()` exposes those totals
        and N + 2 rounds. No-limit calls retain their existing accounting behavior.
21. [ ] When round-limit synthesis still requests tools, an active token-budget report has
        `answer_complete=False` on both wires and in `ask()`/`resume()`, even if text is present.
        Calls without a budget scope gain no budget report.
22. [ ] Offline tests prove the live availability classifier rejects malformed tool history,
        prompt-cache `ValidationException` errors, generic status codes and unknown errors;
        only the code/status-plus-message allowlist can produce an availability skip.
23. [ ] L3 isolates profile credentials and asserts the opened SDK client's bearer signature
        version before inference; a SigV4 request cannot count as API-key authentication evidence.
24. [ ] L2 records at least one actual `read_segments` execution with the expected error, remains
        within 3 executed tool rounds and 5 model requests, and fails if the model never calls
        the tool. Offline tests reject empty or unrelated tool evidence.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

`A/` is `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/`.
`O` is `packages/ai-parrot/src/parrot/clients/openai_base.py`.

### Verified Imports
```python
from parrot.clients.amazon.bedrock import BedrockConverseClient, _StaticBedrockTokenProvider  # verified: tests/clients/test_bedrock_credentials.py:150, test_bedrock_live_matrix.py:45
from parrot.clients.amazon.nova import NovaClient                    # verified: packages/ai-parrot-client-amazon/tests/unit/test_bedrock_multiround_usage.py:27
from parrot.clients.amazon.nova.mantle import BedrockMantleClient    # verified: packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py:46
from parrot.clients.openai_base import OpenAIBaseClient              # verified: O:74
from ..core.exceptions import BudgetAccountingError, BudgetError, BudgetExhausted  # already in O:42
from parrot.models.basic import ToolCall                           # verified: A/bedrock.py:61; used by live evidence helper
```

### Existing Class Signatures
```python
# A/bedrock.py
class _StaticBedrockTokenProvider:                                   # line 195
    def __init__(self, token: str) -> None:                          # line 209
    def load_token(self) -> _StaticBedrockTokenProvider:             # line 214
    async def get_frozen_token(self) -> Any:                         # line 218

class BedrockConverseBase(AbstractClient):                           # line 223
    budget_supported_methods = frozenset({"ask", "ask_stream", "resume", "invoke"})  # line 250
    def __init__(self, aws_id=None, region=None, profile=None, region_prefix=None, guardrail_id=None,
                 guardrail_version=None, max_retries: int = 4, read_timeout: int = 120, aws_access_key=None,
                 aws_secret_key=None, aws_session_token=None, aws_bearer_token: Optional[str] = None, **kwargs):  # lines 252-267
    def _get_budget_adapter(self) -> BedrockBudgetAdapter:           # line 526
    @staticmethod
    def _partial_text_from_messages(bedrock_messages: List[Dict[str, Any]]) -> str:  # line 553
    async def _finalize_budgeted(self, payload, *, bedrock_messages, content_blocks, all_tool_calls, call_id,
                                 round_number, resolved_model, partial_text, stream: bool = False) -> Any:  # line 564
    def _budgeted_attempt(self, payload, *, route: str, stream: bool, call_id: str, round_number: int,
                          attempt_number: int, phase: str = "work"):  # line 670 (asynccontextmanager)
    async def _sdk_create(self, payload: dict, handle: Optional[_AttemptHandle] = None) -> Dict[str, Any]:  # line 748
    async def _sdk_stream(...)                                       # line 762
    def _sdk_accepts_cache_point(self) -> bool:                      # line 891
    async def ask(self, prompt, model=None, max_tokens=None, temperature=None, files=None, system_prompt=None,
                  history=None, structured_output=None, tools=None, use_tools=None, deep_research=False,
                  background=False, lazy_loading=False, thinking_budget=None, output_schema=None,
                  prompt_cache: bool = False, guardrail_id=None, guardrail_version=None) -> AIMessage:  # lines 1250-1270
    #   loop: `while True:` line 1424 · budget finalization 1495-1517 · round counter `_lc_round_number` 1415, 1519
    #   tool round 1552-1640 (error toolResult 1608-1617) · exit 1641-1643 · AIMessage built 1677
    async def ask_stream(self, prompt, model=None, max_tokens=None, temperature=None, files=None, system_prompt=None,
                         history=None, tools=None, use_tools: bool = True, deep_research=False, agent_config=None,
                         lazy_loading=False, thinking_budget=None, guardrail_id=None, guardrail_version=None,
                         prompt_cache: bool = False, **kwargs):      # lines 1728-1747
    #   `_max_tool_rounds = 25` line 1850 · `for _round in range(_max_tool_rounds):` line 1856
    #   tool round 1976-2044 · exit 2045-2047 · terminal AIMessage built 2056, yielded 2087
    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any], tools: list | None = None) -> AIMessage:  # line 2090
    #   loop: `while True:` line 2186 · tool round 2271-2356 · exit 2357-2359 · AIMessage built 2361

class BedrockConverseClient(BedrockConverseBase):                    # line 2552

# A/budget.py
FINALIZATION_INSTRUCTION = "Answer from the information already available. Do not request tools."  # line 32
class BedrockBudgetAdapter:                                          # line 76
    def __init__(self, *, counter: Optional[TokenCounter] = None, method: Optional[str] = None) -> None:  # line 81
    def prepare_finalization(self, frame: dict[str, Any]) -> dict[str, Any]:  # line 184
    #   deep-copies frame["payload"], pops "toolConfig", rewrites toolUse/toolResult blocks as text,
    #   appends FINALIZATION_INSTRUCTION (merged into a trailing user message) — lines 186-266
class MantleBudgetAdapter:                                           # line 289

# A/nova/mantle.py
class BedrockMantleClient(OpenAIBaseClient):                         # line 36 — overrides only __init__
    _default_model: str = "openai.gpt-oss-120b"                      # line 103

# A/models.py — public ids: "nova-pro" (225), "nova-lite" (226), "nova-micro" (227), "nova-2-lite" (230)

# O = packages/ai-parrot/src/parrot/clients/openai_base.py
class OpenAIBaseClient(AbstractClient):                              # line 74
    budget_adapter_factory: Callable[[], Any] | None = None          # line 103
    def __init__(self, api_key: str | None = None, base_url: str | None = None, **kwargs):  # line 115
    #   `self._timeout = kwargs.pop("timeout", self._default_timeout)` line 141, before super().__init__ (144)
    async def _chat_completion(self, model: str, messages: Any, use_tools: bool = False, stream: bool = False, **kwargs) -> Any:  # line 291
    async def _finalize_budgeted_chat(self, messages, *, model_str, args, all_tool_calls, pending_tool_calls,
                                      partial_text, stream) -> Any:  # line 352
    async def _run_tool_call_loop(self, *, result, response, messages, model_str, use_tools, args,
                                  call_completion=None, session_id=None, lazy_loading=False, active_tool_names=None,
                                  track_usage=False, initial_duration_ms=0.0, on_round=None,
                                  record_malformed_tool_calls=True, default_tool_name=None) -> tuple:  # lines 536-554
    #   `round_number = 1` line 629 · `while getattr(result, "tool_calls", None):` line 640
    #   next-round completion 769 · budget finalization 770-795 · `round_number += 1` 796 · return 806
    #   shared dispatch context: `_BUDGET_CALL_CTX.set(...)` 767; phase/round read by _chat_completion_budgeted 407-412
    #   shared usage extraction/addition: 799-802; ask() exposes accumulated usage at 1084-1087
    #   forced-budget flag: 785; terminal tools mark the ledger incomplete at 792-794
    async def ask(self, prompt, model=None, max_tokens=None, temperature=None, files=None, system_prompt=None,
                  history=None, structured_output=None, tools=None, use_tools=None, lazy_loading: bool = False) -> AIMessage:  # lines 809-822
    #   calls _run_tool_call_loop at line 1020
    async def resume(self, session_id: str, user_input: str, state: dict[str, Any], tools: list | None = None) -> AIMessage:  # line 1120
    #   calls _run_tool_call_loop at line 1156 with args={}
    async def ask_stream(self, prompt, model=None, max_tokens=None, temperature=None, files=None, system_prompt=None,
                         history=None, tools=None, use_tools: bool = True, structured_output=None,
                         lazy_loading: bool = False, **kwargs):      # lines 1262-1276
    #   `_max_tool_rounds = 25  # safety cap` line 1380 · `for _round in range(_max_tool_rounds):` line 1386
    #   completion 1399-1401 · tool round 1476-1558 · exit 1559-1563 · AIMessage built 1570, yielded 1601

# packages/ai-parrot/src/parrot/clients/base.py
class AbstractClient:
    supports_tool_loop: bool = True                                  # line 383
    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> MessageResponse:  # line 2209

# packages/ai-parrot/src/parrot/bots/base.py — max_iterations forwarding by signature inspection:
#   ask path lines 1920-1926 · ask_stream path lines 2778-2779

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py — reference behaviour only:
#   `max_iterations: int = 15` line 2553 · `while iteration < max_iterations:` line 2616 · synthesis turn 3069-3107
```

Other callers of `_run_tool_call_loop` (not edited; they get the client-level limit):
`packages/ai-parrot-client-openai/src/parrot/clients/openai/client.py:928`,
`packages/ai-parrot-client-meta/src/parrot/clients/meta/client.py:800`.

`OpenAIBaseClient` subclasses: `BedrockMantleClient`, `OpenAIClient`, `MetaClient`, `GroqClient`,
`NvidiaClient`, `MoonshotClient`, `ZaiClient`, `OpenRouterClient`, `LocalLLMClient`,
`GeminiOpenAICompatClient`.

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `BedrockConverseBase._round_limit_payload` | `BedrockBudgetAdapter.prepare_finalization(frame)` | method call through `self._get_budget_adapter()` | `A/budget.py:184`, `A/bedrock.py:526` |
| Converse synthesis turn | existing loop body | assigning the returned payload to `payload` before the next iteration | `A/bedrock.py:1431-1444`, `2192-2205` |
| `OpenAIBaseClient._round_limit_request` | `call_completion(model=…, messages=…, use_tools=…, **args)` | same call shape as the existing next-round call | `O:769` |
| OpenAI synthesis dispatch | budget context, denial/finalization, usage accumulation | existing shared dispatch block, selected request args and terminal flag | `O:766-804` |
| Both synthesis terminal paths | token-budget completeness report | `current_budget_scope().ledger.set_answer_complete(False)` when tools remain | `O:792-794`, `A/bedrock.py:1511-1516` |
| L3 bearer fixture | credential resolution and SDK auth selection | isolated `AWS_CREDENTIALS`, explicit bearer key, SDK signature assertion | `A/bedrock.py:336-350`, `420-449`; `test_bedrock_credentials.py:117-136` |
| `max_iterations` from a bot | `client.ask` signature | `inspect.signature` forwarding | `packages/ai-parrot/src/parrot/bots/base.py:1920-1926` |
| `load_token(**kwargs)` | botocore `Session.get_auth_token(signing_name=…)` | registered component `token_provider` | `A/bedrock.py:448` |

### Does NOT Exist (Anti-Hallucination)
- ~~`BedrockConverseBase.max_iterations`~~, ~~`OpenAIBaseClient.max_iterations`~~, ~~`AbstractClient.max_iterations`~~ — no `max_iterations` in `A/bedrock.py`, `O` or `clients/base.py` today
- ~~`parrot/clients/tool_loop_guard.py`~~, ~~`ToolLoopGuard`~~, ~~`AbstractClient._current_tool_loop_guard()`~~ — FEAT-1013, not on `dev`; do not import
- ~~`FINALIZATION_INSTRUCTION` in core~~ — it exists only in `A/budget.py:32`; core cannot import the Amazon package
- ~~`prepare_finalization(frame, instruction=…)`~~ — it takes only `frame`
- ~~`additionalModelRequestFields.promptCaching`~~ — removed by PR #2357; do not re-add
- ~~`OpenAIBaseClient.budget_adapter_factory()` as a usable adapter on every client~~ — it is `None` except where a subclass sets it (Mantle)
- ~~a `real_llm` gate in `packages/ai-parrot-client-amazon/tests/conftest.py`~~ — the gate is in `packages/ai-parrot/tests/conftest.py:41-46`
- ~~`botocore.session.Session.get_auth_token(signing_name=…)` on botocore 1.35.36~~ — that version's method takes no keyword; the unit test calls `load_token` directly
- ~~a live test that drives a tool loop~~ — no `real_llm` test mentions `max_iterations`; `test_bedrock_live_matrix.py` sends a one-word prompt only, and `test_bedrock_nova_live_e2e.py` does not exist yet
- ~~a wiki page for Bedrock Converse~~ — `wiki/clients/` has `bedrock-mantle.md` and `openai-compatible.md` only
- ~~a Nova model on Bedrock Mantle~~ — `/v1/models` lists none (live, 2026-12-11)

### Edit Sites (Blueprint Anchors)

Verified against: `e8ac9cce7e`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `A/bedrock.py` | MODIFY | `    def load_token(self) -> _StaticBedrockTokenProvider:` | `bedrock.py:214` | 1 |
| `A/bedrock.py` | MODIFY | `        aws_bearer_token: Optional[str] = None,` | `bedrock.py:265` | 1 |
| `A/bedrock.py` | MODIFY | `        self._aws_id = aws_id` | `bedrock.py:318` | 1 |
| `A/bedrock.py` | MODIFY | `    def _partial_text_from_messages(bedrock_messages: List[Dict[str, Any]]) -> str:` (new helpers go after this method) | `bedrock.py:553` | 1 |
| `A/bedrock.py` | MODIFY | `        _budget_call_id = str(uuid.uuid4())` … `        while True:` (the `ask()` loop) | `bedrock.py:1419`, `1424` | 1 (`while True:` alone: 2) |
| `A/bedrock.py` | MODIFY | `        _budget_call_id_r = str(uuid.uuid4())` … `        while True:` (the `resume()` loop) | `bedrock.py:2183`, `2186` | 1 (`while True:` alone: 2) |
| `O` | MODIFY | `        self._timeout = kwargs.pop("timeout", self._default_timeout)` | `openai_base.py:141` | 1 |
| `O` | MODIFY | `        default_tool_name: str \| None = None,` | `openai_base.py:553` | 1 |
| `O` | MODIFY | `        while getattr(result, "tool_calls", None):` | `openai_base.py:640` | 1 |
| `O` | MODIFY | `            round_t0 = time.perf_counter()` (shared non-stream loop dispatch) | `openai_base.py:766` | qualify with `_run_tool_call_loop`; keep context, budget handler and usage block together |
| `A/nova/mantle.py` | MODIFY | `    _default_model: str = "openai.gpt-oss-120b"` (new attribute goes next to it) | `mantle.py:103` | 1 |
| `packages/ai-parrot/tests/clients/test_bedrock_credentials.py` | MODIFY | `        provider = _StaticBedrockTokenProvider("ABSK-TOKEN")` | `test_bedrock_credentials.py:152` | 1 |
| `sdd/specs/google-tool-loop-guards.spec.md` | MODIFY | `- **Tool disabling, forced final turn and a round limit in the OpenAI, Anthropic and Bedrock clients.**` (line start) | `google-tool-loop-guards.spec.md:83` | 1 |
| `wiki/clients/openai-compatible.md`, `wiki/clients/bedrock-mantle.md` | MODIFY | — (append a section) | — | — |
| `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_bedrock_nova_live_contract.py` | CREATE | — | — | — |
| `wiki/clients/bedrock-converse.md` | CREATE | — | — | — |

The `ask()` signature lines (`guardrail_version: Optional[str] = None,` and
`lazy_loading: bool = False,` occur more than once in their files) are ambiguous as anchors: attach
the new argument by the method's `async def ask(` line and the line numbers in "Existing Class
Signatures". The stream loops (`A/bedrock.py:1850-1856`, `O:1380-1386`) are listed above for
orientation only and must not be edited.

---

## 7. Implementation Notes & Constraints

> Architecture decisions stay with the thinking model. A delegated
> implementation may only express a decision already recorded here and in
> the TASK's implementation blocks — it must never invent an API, choose a
> file, or resolve an open design question.

### Patterns to Follow

- **One extra branch per loop, no second dispatch site.** In the Converse `ask()` and `resume()`
  loops the check sits where a response with `stopReason == "tool_use"` is about to be executed
  (`A/bedrock.py:1552`, `2271`): when the limit of tool rounds has already been executed, skip the
  execution, do not append that response to `bedrock_messages`, replace `payload` with
  `_round_limit_payload(...)` and record that the synthesis turn is pending. The next iteration
  dispatches it through the code that is already there. After that iteration the loop ends
  whatever the stop reason.
- **Counting.** Count executed tool rounds, not requests. `_lc_round_number` counts requests, so
  at the check the executed rounds are one fewer. A fallback-model retry is not a round.
- **OpenAI wire.** In `_run_tool_call_loop` the check is the first statement of the
  `while getattr(result, "tool_calls", None):` body (`O:640`), before the assistant message is
  appended. When the limit of tool rounds has already been executed, select
  `_round_limit_request(messages, args)` as this iteration's request arguments and mark it
  terminal; skip assistant/tool-message insertion and tool execution for the discarded response.
  Otherwise run the existing tool body and select `args`. Both paths reach the **same** dispatch
  block at `O:766-804`: advance `_BUDGET_CALL_CTX` to `round_number + 1`, phase `work`, preserving
  `call_id`; call the completion inside its existing `try/except BudgetExhausted`; retain the
  duration, round count and usage accumulation. On denial pass the selected request arguments to
  `_finalize_budgeted_chat`, preserve `_BUDGET_CALL_CTX['forced']`, and retain child-scope and
  exhausted/failed-finalization propagation. After a successful synthesis response has been
  accumulated, set the result, check terminal completeness and break before another tool round.
  Do not dispatch and break early at the top of the loop. The synthesis helper never mutates
  `args`; the ordinary lazy-loading path may still update its tools as today. With a resolved
  limit of `None`, ordinary dispatch, payloads and tool execution remain unchanged.
- **Marker and budget precedence.** `ask()` and `resume()` of `OpenAIBaseClient` derive the
  iteration marker from the returned `round_number == limit + 2` **and** absence of the existing
  forced-budget flag. Both must consume that flag for denied round-limit synthesis: `resume()`
  also sets `stop_reason="budget_exhausted"` when its replacement budget finalization supplied
  the answer. The no-limit path retains its existing behavior. The Bedrock
  methods require their synthesis-response flag and `not _budget_forced`. A denied synthesis
  request is not a successful synthesis response and cannot set the marker.
- **Terminal completeness.** In both clients' `ask()`/`resume()`, before attaching the budget
  report, mark an active ledger incomplete if the synthesis response still requests tools (§2).
  This check never executes those tools and never changes an incomplete ledger back to complete.
- **Streams are out of scope.** Do not edit either `ask_stream()`.
- **Validation first.** Resolve the limit at the top of each public method, before
  `_emit_before_call`, so a bad value never produces a lifecycle event or a request.
- Logging through `self.logger`; Google-style docstrings; type hints on every new function.
- Unit tests mock the `_sdk_create` / `_sdk_stream` seams (Bedrock) and `_chat_completion` /
  `call_completion` (OpenAI wire); none needs network or credentials.

### Known Risks / Gotchas

- **FEAT-1013 is in flight** (`origin/feat-FEAT-1013-google-tool-loop-guards`; on 2026-12-11 that
  branch differs from `dev` only under `sdd/`). Its spec lists `clients/base.py`,
  `clients/tool_loop_guard.py`, the Google client and a benchmark; this feature edits none of
  them. Whichever lands second rebases; the only shared document is the FEAT-1013 spec (Module 5).
- **`ask()` on Converse and Mantle goes from unbounded to 15 tool rounds.** A flow that
  legitimately needs more now gets a synthesis turn at 15, the dev-loop Nova coding seat (bound to
  Mantle) included if it runs through `ask()`. Mitigation: per-call or per-client
  `max_iterations`; state it in the wiki pages and the PR description.
- **Streams stay as they are.** `ask_stream()` on both clients still stops at its 25-round safety
  cap without a synthesis turn (Non-Goals). An agent that loops on a failing tool through
  `ask_stream()` is therefore still cut at 25 rounds with whatever text was streamed.
- **Other OpenAI-compatible clients are unchanged** (`max_iterations` resolves to `None`): the
  only new code they execute is the resolution of the limit.
- **Existing tests must pass unmodified** (AC 8).
- **Text of the discarded response is lost.** When the model asks for tools after the last allowed
  round, any text in that response is dropped with it; the answer is the synthesis turn's text.
- **Synthesis history is rewritten on Converse.** Tool blocks become text and reasoning blocks are
  kept as they are. Under extended thinking the service may reject the rewritten conversation; a
  failure of the final request propagates like any other request error. Not covered by the live
  scenarios (Nova text models do not use it there).
- **`prepare_finalization` serialises the payload as JSON.** Its `canonical_json(default=str)`
  converts raw `bytes` attachments into strings rather than preserving their binary content.
  Reuse extends that existing budget-path limitation to round-limit synthesis on otherwise
  unbudgeted calls; multimodal synthesis is not validated by these text-only live scenarios.
  Preserve the documented deferral in Known Shortcuts; do not describe the conversion as a
  serialization exception or claim it leaves the affected call set unchanged.
- **`tool_choice="none"` on other OpenAI-compatible endpoints** is verified live only on Bedrock
  Mantle. An endpoint that rejects it fails only when the limit is reached, where before it would
  have kept looping.
- **Structured output.** A final-turn answer goes through the normal structured-output parsing;
  the existing fallback to raw text applies when it does not parse.
- **The shared `.venv` has botocore 1.35.36.** There `cachePoint` is skipped, so L4 skips, and L3
  skips by version. The acceptance run (AC 11) must use an overlay with the versions `uv.lock`
  resolves (`aioboto3==15.5.0`, `aiobotocore==2.25.1`, botocore 1.40.61): install them with
  `uv pip install --target <scratch-dir>` and put that directory first on `PYTHONPATH`. This recipe
  was used for this spec to reproduce the `load_token` error with botocore 1.41.5. Never
  `uv sync` or install into the shared venv.
- **The live run is a host step.** A sandboxed `sdd-worker` has no route to AWS. The worker writes
  Module 4 and confirms it is collected and skipped; the operator runs it from the host before
  `/sdd-done` and records the evidence (AC 11).
- **Credentials scope.** `AWS_NOVA_API_KEY` answers on Converse and Mantle in `us-east-2` only
  (Mantle `us-east-1` returns 403). The live module relies on the clients' configured region and
  uses only the explicit availability allowlist in §4. A generic 403 or unknown error fails;
  configure the reachable region rather than treating an unexplained auth failure as a skip.
- **Live test evidence.** Broad error-text classification, implicit credential precedence and
  an empty tool-call list must never produce passing evidence. Module 4's offline contract tests
  cover these failure modes; they run without `PARROT_TEST_REAL_LLM=1` and without AWS access.
- **L4 on models without prompt caching.** If a Nova model accepts the request but reports no cache
  tokens on two identical calls, record the output and mark that one parameter `xfail` with the
  evidence in the reason; do not weaken the assertion for the other models.
- **Release gap.** Every published version still sends `promptCaching` and still has the
  `load_token` defect; users get the fixes with the next release.

### External Dependencies

None. No package is added or re-pinned.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | synthesis turn reuses `BedrockBudgetAdapter.prepare_finalization` and its fixed instruction | converts raw `bytes` attachments to strings, including on newly bounded unbudgeted calls; one wording for budget and round-limit finalization | a round limit is hit on a call with binary attachments, or the live run shows the wording gives poor answers |
| M3 | synthesis turn relies on `tool_choice="none"` | endpoints that ignore or reject the value | a supported endpoint is found that rejects it — then drop `tools` for that client |

---

## Consequences

**Audit status**: pending regeneration after revision 0.3.

The bounded `wikitoolkit spec consequences render` refresh timed out after 90 seconds on
2026-12-11 (exit 124). The previous generated result was removed so it cannot be mistaken for
validation of this revision. The owner approved this specification independently of that
automated check; see Revision History.

## 8. Open Questions

> Questions that must be resolved before or during implementation.

- [x] How should FEAT-1015 implement the round limit relative to FEAT-1013? — *Resolved in proposal*:
  "Independiente" — its own `max_iterations` and final turn, without the guard.
- [x] Does the `OpenAIBaseClient` (Mantle) limit enter FEAT-1015? — *Resolved in proposal*:
  "Converse + OpenAIBase".
- [x] Which models for the live E2E? — *Resolved in proposal*: "Los cuatro" — `nova-pro`,
  `nova-lite`, `nova-micro`, `nova-2-lite`.
- [x] Default round limit? — *Resolved in proposal*: 15, as in `GoogleGenAIClient`.
- [x] Where does the live run get botocore ≥ 1.40.61? — *Resolved in spec*: an overlay directory
  (`uv pip install --target`), never the shared venv. The repository rules forbid installing into
  the shared environment from a feature worktree (`.claude/rules/worktree-management.md` §4), and
  the overlay was exercised for this spec.
- [ ] Which entry point did the q03 benchmark use, and where is its output? — *Owner: Jesus Lara*.
  Does not block the scoped `ask()`/`resume()` fixes; `ask_stream()` is explicitly unchanged.
  L2 must reproduce an actual failing-tool execution on `ask()` before it counts as evidence;
  it does not prove which entry point q03 used or that the stream behavior has changed.
- [x] Should the request after the last allowed round already be the tools-disabled turn? —
  *Resolved by Jesus Lara (2026-12-11)*: no. Google separates the synthesis turn because it cannot
  combine tool calls, structured output and synthesis in one request; other models can, but keep
  the same shape for compatibility: an ordinary request first, then a separate synthesis turn only
  if tools are still requested (§2 Overview).
- [x] One default for every loop? — *Resolved by Jesus Lara (2026-12-11)*: no. The default is per
  client, not per kind of call, and `ask_stream()` gets no invocation limit. Hence: class-attribute
  defaults (15 on Converse and Mantle, none on `OpenAIBaseClient`) and both `ask_stream()` methods
  out of scope.
- [ ] Should a stream that reaches its existing 25-round safety cap get a synthesis turn? —
  *Owner: Jesus Lara*. Not built (Non-Goals, `Deferred`); does not block.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `—` · Status: skipped (exploration doc status is `review`, not `accepted`)
> · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/clients/bedrock-converse.md` — create: Bedrock Converse / Nova text client — credential
    resolution and API-key (bearer) auth with the botocore versions it supports, prompt cache
    (`cachePoint` only, model families, when it is skipped), the `ask()` / `resume()` tool loop
    with `max_iterations` (default 15), the synthesis turn and the `max_iterations_reached`
    marker, budget-finalization precedence, `answer_complete=False` for ignored terminal tools,
    and that `ask_stream()` has no such limit.
  - `wiki/clients/openai-compatible.md` — update: `max_iterations` on `OpenAIBaseClient` as a
    per-client default (`None` on the base; how a subclass or an instance sets one), the
    `tool_choice="none"` synthesis turn, which methods take a per-call argument, streams excluded.
    Explain synthesis usage accounting and reservation rounds, budget-finalization precedence
    over the iteration marker, and incomplete-answer metadata when terminal tools are ignored.
  - `wiki/clients/bedrock-mantle.md` — update: Mantle's default of 15 tool rounds on `ask()` /
    `resume()`; Mantle serves no Nova model; correct the stale "Related files" path to
    `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`.
- **API modules** (informational — docstring completeness expectation):
  - `parrot.clients.amazon.bedrock`
  - `parrot.clients.openai_base`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial draft from `sdd/proposals/amazon-bedrock-fixes.proposal.md` |
| 0.2 | 2026-12-11 | Jesus Lara | Owner review: separate synthesis turn as in `GoogleGenAIClient` (N + 2 requests); per-client defaults (15 on Converse and Mantle, none on `OpenAIBaseClient`); `ask_stream()` out of scope |
| 0.3 | 2026-12-11 | Codex | Apply all six code-review findings: shared budget-aware synthesis dispatch and usage accounting; terminal completeness; strict live availability classification; isolated bearer-auth proof; required failing-tool evidence. Add offline contract tests and AC19–24; clarify existing binary-attachment and streaming limitations. Approved by Jesus Lara. |
