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
**Status**: draft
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

- **G1 — Bounded Converse tool loop.** `BedrockConverseBase.ask()`, `ask_stream()` and `resume()`
  run at most `max_iterations` tool rounds (default 15) and then make one tools-disabled final
  request, so the caller gets an answer instead of an endless loop or an empty stream.
- **G2 — Bounded OpenAI-compatible tool loop.** The same limit and final turn in
  `OpenAIBaseClient` (`_run_tool_call_loop`, used by `ask()` and `resume()`, and `ask_stream()`),
  which is the loop `BedrockMantleClient` runs.
- **G3 — Caller control.** The limit is a per-call argument on `ask()` / `ask_stream()` and a
  client-level default set at construction. `AbstractBot` already forwards `max_iterations` to any
  client whose `ask()` / `ask_stream()` names it.
- **G4 — Observable.** An answer produced by the final turn is marked on the returned `AIMessage`.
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
- Deferred: adopting `ToolLoopGuard` (spiral halt, `loop_note`) in the Bedrock and OpenAI loops —
  build it once FEAT-1013 M1/M2 are on `dev`.
- Deferred: a `max_iterations` argument on `resume()` — the abstract `resume()` signature is shared
  by every client and no caller passes one; `resume()` uses the client-level default.
- Deferred: a `max_iterations` argument and the G4 marker on the `ask()` overrides of
  `OpenAIClient` and `MetaClient` — they call `_run_tool_call_loop` and therefore get the
  client-level limit; build the argument when a caller needs a per-call value there.
- Deferred: a different final-turn wording per stop cause — the existing finalization instruction
  is reused; build it if the live run shows models answering poorly with it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a3fa3d59022c2fa3cb59dc16efda353c5efee9879172c96e6ce2ca2c3951f950 evaluation_digest=sha256:1fc17837b18aa176ac0ada853658e1253e98132938bd4038a2305e172e5db4c6 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Meaning of `max_iterations`.** A *tool round* is one model response whose tool calls the client
executes. A call runs at most `max_iterations` tool rounds. When that many have run, the next
request is the **final turn**: the same conversation, tools disabled, plus an instruction to answer
from what is already available. A call therefore makes at most `max_iterations + 1` model requests
(a fallback-model retry and a token-budget finalization are not counted). If the model answers
before the limit, nothing changes: same requests, same payloads as today.

This differs from `GoogleGenAIClient` in one detail: Google sends one more tools-enabled request
after the last tool round and only then, if tools are still requested, the synthesis turn. Here the
request after the last tool round is already the final turn. It is one request cheaper in the
looping case and keeps each loop to a single extra branch.

**Value resolution.** `max_iterations=None` (the default of the new arguments) means the client's
`max_iterations` attribute: class default `15`, overridable with the `max_iterations=` constructor
keyword. A value that is not an `int >= 1` (a `bool` included) raises `ValueError` before any
request is sent.

**Final turn on Bedrock Converse.** Converse rejects a request that carries `toolUse` /
`toolResult` blocks without `toolConfig` (live check for this spec, 2026-12-11, `nova-lite`:
`ValidationException: The toolConfig field must be defined when using toolUse and toolResult
content blocks`). The token-budget path already solves this:
`BedrockBudgetAdapter.prepare_finalization()` deep-copies the payload, removes `toolConfig`,
rewrites every tool block as text and appends the finalization instruction. The round-limit final
turn reuses it through one new helper, `_round_limit_payload()`. The resulting payload is then
dispatched by the **existing loop body** as one more iteration, so budget admission
(`_budgeted_attempt`, phase `work`), the fallback-model retry, usage accumulation and lifecycle
events apply to it unchanged. A token-budget denial of the final turn falls into the existing
`_finalize_budgeted` path.

**Final turn on the OpenAI wire.** The request keeps `tools` and sets `tool_choice="none"`, and one
`user` message with the instruction is appended. The tool history stays protocol-valid, so no
rewrite is needed and no budget adapter is required (most OpenAI-compatible clients have none).
Bedrock Mantle accepts this shape (live check, 2026-12-11, `openai.gpt-oss-120b`, us-east-2:
`finish_reason="stop"`, no tool calls). When the request carries no `tools`, only the instruction
message is added.

**A final turn that still asks for tools.** Its tool calls are not executed. The loop ends and the
text of that response, possibly empty, is returned.

**Marker (G4).** `AIMessage.metadata["max_iterations_reached"] = True` on an answer produced by the
final turn, set by `BedrockConverseBase.ask/ask_stream/resume` and `OpenAIBaseClient.ask/
ask_stream/resume`. The key is absent otherwise. `stop_reason` keeps the provider's value. A
warning is logged with the limit.

**Token provider (G5).** `load_token` takes `**kwargs` and ignores them.

**Streaming default.** The fixed 25-round stream caps are replaced by `max_iterations`, so the
default stream limit goes from 25 to 15 for Bedrock Converse and for every OpenAI-compatible
client that inherits `OpenAIBaseClient.ask_stream()`. A caller that needs more passes
`max_iterations=` per call or per client.

### Component Diagram
```
AbstractBot.ask / ask_stream ── forwards max_iterations when the client names it (bots/base.py:1920, 2778)
        │
        ├─▶ BedrockConverseBase.ask / ask_stream / resume          (NovaClient, BedrockConverseClient)
        │       tool round 1..N ──▶ _execute_tool ──▶ toolResult
        │       after round N   ──▶ _round_limit_payload()
        │                              └─▶ BedrockBudgetAdapter.prepare_finalization()   (existing)
        │                           ──▶ same loop body: _budgeted_attempt ▶ _sdk_create / _sdk_stream
        │
        └─▶ OpenAIBaseClient.ask / resume ─▶ _run_tool_call_loop    (BedrockMantleClient and siblings)
            OpenAIBaseClient.ask_stream
                after round N   ──▶ _round_limit_request()  (instruction + tool_choice="none")
                                ──▶ _chat_completion        (existing funnel)

botocore Session.get_auth_token(signing_name=…) ─▶ _StaticBedrockTokenProvider.load_token(**kwargs)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `BedrockConverseBase` | modifies | `ask`, `ask_stream`, `resume` loops; `__init__`; two new private helpers |
| `BedrockBudgetAdapter.prepare_finalization` | uses | builds the tools-disabled payload; not modified |
| `_StaticBedrockTokenProvider` | modifies | `load_token` signature |
| `OpenAIBaseClient` | modifies | `_run_tool_call_loop`, `ask`, `ask_stream`, `resume`, `__init__`; two new private helpers |
| `BedrockMantleClient`, `NovaClient`, `BedrockConverseClient` | inherit | no edit; they override none of the loops |
| `AbstractBot` | none | already forwards `max_iterations` by signature inspection |
| `AbstractClient` (`clients/base.py`) | none | not modified |

### Data Models

None. The only new datum is the `AIMessage.metadata["max_iterations_reached"]` key.

### New Public Interfaces
```python
# Constructor keyword and attribute, both classes:
BedrockConverseBase(..., max_iterations: Optional[int] = None)   # attribute: max_iterations: int = 15
OpenAIBaseClient(..., max_iterations=...)                        # attribute: max_iterations: int = 15

# Per-call argument:
BedrockConverseBase.ask(..., max_iterations: Optional[int] = None)
BedrockConverseBase.ask_stream(..., max_iterations: Optional[int] = None, **kwargs)
OpenAIBaseClient.ask(..., max_iterations: int | None = None)
OpenAIBaseClient.ask_stream(..., max_iterations: int | None = None, **kwargs)
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: token provider keywords | R6 | `_StaticBedrockTokenProvider.load_token` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:214` | G5, AC 9 | one signature change | ~2 |
| M2: Converse round limit | R7 | `BedrockBudgetAdapter.prepare_finalization` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py:184`; `_get_budget_adapter` — verified: `bedrock.py:526`; the existing loop bodies (`bedrock.py:1424`, `1856`, `2186`). Nothing bounds the loops: Does NOT Exist `BedrockConverseBase.max_iterations` (query: `grep -n "max_iterations" packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`) | G1, G3, G4, AC 1–5, 8 | 1 attribute, 1 constructor keyword, 2 private helpers, 2 arguments, 3 loop edits | ~70 |
| M3: OpenAI-compatible round limit | R7 | `_run_tool_call_loop` — verified: `packages/ai-parrot/src/parrot/clients/openai_base.py:536`; `_chat_completion` — verified: `openai_base.py:291`. Nothing bounds `ask()`: Does NOT Exist `OpenAIBaseClient.max_iterations` (query: `grep -n "max_iterations" packages/ai-parrot/src/parrot/clients/openai_base.py`) | G2, G3, G4, AC 1–4, 6–8 | 1 constant, 1 attribute, 1 constructor keyword, 2 private helpers, 3 arguments, 2 loop edits | ~70 |
| M4: live Nova / Mantle E2E | R7 | conventions of `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py:48` (`real_llm` marker, credential preflight). No live tool-loop test exists: Does NOT Exist `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` (query: `grep -rln "real_llm" packages/*/tests \| xargs grep -ln "max_iterations"`) | G6, AC 10–12 | test module only | 0 |
| M5: FEAT-1013 cross-reference | R6 | `sdd/specs/google-tool-loop-guards.spec.md:83`, `:805` | proposal §3 "What Changes" | one revision note | 0 |
| M6: documentation | R7 | `wiki/clients/openai-compatible.md`, `wiki/clients/bedrock-mantle.md` (existing pages). No Converse page: Does NOT Exist `wiki/clients/bedrock-converse.md` (query: `ls wiki/clients/`) | AC 13 | 1 wiki page, 2 page updates | 0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 4 · est. new LOC 142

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
| M3: OpenAI-compatible round limit | yes | same | — |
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
- **Responsibility**: Bound the three Converse tool loops and produce the final turn (§2).
- **Depends on**: nothing (shares `bedrock.py` with Module 1)
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py  (modifies)
  class BedrockConverseBase(AbstractClient):  # verified: bedrock.py:223
      #: Default number of tool rounds per ask()/ask_stream()/resume() call.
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
          """Build the tools-disabled request sent after the last allowed tool round.

          Delegates to ``self._get_budget_adapter().prepare_finalization(frame)`` with
          ``frame = {"payload": payload, "completed_tool_calls": <successful calls, same
          shape as _finalize_budgeted, bedrock.py:597-601>, "pending_tool_calls": [],
          "answer_text": ""}``. Never mutates ``payload``. Logs one warning with the limit.
          """

      async def ask(self, prompt: str, ..., guardrail_version: Optional[str] = None,  # verified: bedrock.py:1250-1269
                    max_iterations: Optional[int] = None) -> AIMessage:
          """... max_iterations: tool rounds allowed before the tools-disabled final turn;
          None uses the client default. Sets metadata["max_iterations_reached"] = True when
          the answer came from the final turn."""

      async def ask_stream(self, prompt: str, ..., prompt_cache: bool = False,  # verified: bedrock.py:1728-1745
                           max_iterations: Optional[int] = None, **kwargs) -> AsyncIterator[Union[str, AIMessage]]:
          """... same contract; the final turn's text is streamed in-band before the AIMessage."""

      async def resume(self, session_id: str, user_input: str, state: Dict[str, Any],
                       tools: list | None = None) -> AIMessage:  # signature unchanged — verified: bedrock.py:2090
          """... bounded by the client-level max_iterations, counted from this resume() call."""
  ```

### Module 3: OpenAI-compatible round limit
- **Path**: `packages/ai-parrot/src/parrot/clients/openai_base.py`
- **Responsibility**: Bound `_run_tool_call_loop` and the stream loop and produce the final turn (§2).
- **Depends on**: nothing
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/clients/openai_base.py  (modifies)

  #: Instruction appended for the tools-disabled final turn. Same wording as
  #: parrot.clients.amazon.budget.FINALIZATION_INSTRUCTION (budget.py:32), which core cannot import.
  ROUND_LIMIT_INSTRUCTION: str = "Answer from the information already available. Do not request tools."

  class OpenAIBaseClient(AbstractClient):  # verified: openai_base.py:74
      #: Default number of tool rounds per ask()/ask_stream()/resume() call.
      max_iterations: int = 15

      def __init__(self, api_key: str | None = None, base_url: str | None = None, **kwargs):  # verified: openai_base.py:115
          """... kwargs may include ``max_iterations`` (popped like ``timeout``, openai_base.py:141)."""

      def _resolve_max_iterations(self, max_iterations: int | None) -> int:
          """Same contract as BedrockConverseBase._resolve_max_iterations."""

      @staticmethod
      def _round_limit_request(messages: list[dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]:
          """Prepare the tools-disabled final request.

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
          """... Runs at most ``max_iterations`` tool rounds (None: client default), then one
          final request built by _round_limit_request; tool calls in that response are not
          executed. The 5-tuple is unchanged: the returned ``round_number`` is greater than
          the limit exactly when the final turn ran."""

      async def ask(self, prompt: str, ..., lazy_loading: bool = False,  # verified: openai_base.py:809-821
                    max_iterations: int | None = None) -> AIMessage:
          """... sets metadata["max_iterations_reached"] = True when the final turn ran."""

      async def ask_stream(self, prompt: str, ..., lazy_loading: bool = False,  # verified: openai_base.py:1262-1274
                           max_iterations: int | None = None, **kwargs) -> AsyncIterator[str | AIMessage]:
          """... same contract; the final turn's text is streamed in-band."""

      async def resume(self, session_id: str, user_input: str, state: dict[str, Any],
                       tools: list | None = None) -> AIMessage:  # signature unchanged — verified: openai_base.py:1120
          """... bounded by the client-level max_iterations; sets the same marker."""
  ```

### Module 4: Live Nova / Mantle E2E
- **Path**: `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` (new)
- **Responsibility**: Live proof of G1, G2, G5 and the prompt-cache fix across the Nova text models.
  Scenarios, tools and assertions are fixed in §4 "Live scenarios".
- **Depends on**: Module 1, Module 2, Module 3
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py  (new)
  pytestmark = [pytest.mark.real_llm, pytest.mark.asyncio]   # same gate as test_bedrock_live_matrix.py:48

  NOVA_MODELS = ("nova-pro", "nova-lite", "nova-micro", "nova-2-lite")   # verified: amazon/models.py:225-230
  MANTLE_MODEL = "openai.gpt-oss-120b"                                    # verified: amazon/nova/mantle.py:103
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
| `test_ask_final_turn_after_max_iterations` | Module 2 | `_sdk_create` returns `tool_use` while the payload has `toolConfig`; with `max_iterations=3` there are 4 requests, the tool runs 3 times, the 4th payload has no `toolConfig` and no `toolUse`/`toolResult` block, the answer text is returned and the marker is set |
| `test_ask_below_limit_is_unchanged` | Module 2 | 2 tool rounds then an answer: 3 requests, every payload keeps `toolConfig`, no marker |
| `test_ask_final_turn_tool_use_not_executed` | Module 2 | a final turn answering `tool_use` ends the loop without executing a tool |
| `test_ask_stream_final_turn_is_streamed` | Module 2 | `_sdk_stream` loops on tools; with `max_iterations=2` the third stream is tools-disabled, its text is yielded and the terminal `AIMessage` carries the marker |
| `test_resume_uses_client_default` | Module 2 | a client built with `max_iterations=2` bounds `resume()` and sets the marker |
| `test_invalid_max_iterations_raises` | Module 2 | `0`, `-1`, `True` and `"3"` raise `ValueError` before any request, per call and at use of a bad client default |
| `test_final_turn_budget_denial_uses_finalize_budgeted` | Module 2 | under a token budget, a denied final turn goes through `_finalize_budgeted` and reports `stop_reason="budget_exhausted"` |
| `test_nova_client_inherits_limit` | Module 2 | `NovaClient.ask()` is bounded the same way |
| `test_loop_final_request_after_max_iterations` | Module 3 | fake completion returns tool calls while `tool_choice != "none"`; with `max_iterations=3` there are 4 completions, the last has `tool_choice="none"`, `tools` kept and the instruction as last message; `round_number == 4` |
| `test_loop_below_limit_is_unchanged` | Module 3 | no instruction message, `tool_choice` untouched, same 5-tuple as today |
| `test_loop_final_tool_calls_not_executed` | Module 3 | tool calls in the final response are not executed |
| `test_round_limit_request_without_tools` | Module 3 | `args` without `tools`: instruction appended, no `tool_choice` added, `args` not mutated |
| `test_ask_sets_marker` / `test_resume_sets_marker` | Module 3 | marker present only when the final turn ran |
| `test_ask_stream_final_turn_is_streamed` | Module 3 | third stream request has `tool_choice="none"`; text yielded; marker set |
| `test_invalid_max_iterations_raises` | Module 3 | same values as Module 2 |
| `test_mantle_client_inherits_limit` | Module 3 | `BedrockMantleClient(max_iterations=2)` stores the limit and bounds `ask()` |

> One row per behaviour with logic in NEW code (ladder R7): a branch, a loop, a parser,
> money, security. Reused code (R2–R5) is tested where it lives — no rows for it here.

### Integration Tests
| Test | Description |
|---|---|
| existing `test_bedrock_multiround_usage.py` | usage accumulation and round events unchanged below the limit |
| existing `test_token_budget_bedrock.py`, `test_token_budget_mantle.py` | budget finalization unchanged |
| existing `test_tool_loop_capability.py` | the AST audit of client tool loops still passes |

### Live scenarios (`real_llm`, Module 4 — never part of the Validation Contract)

Client construction, credential preflight and "model unavailable → skip" follow
`test_bedrock_live_matrix.py`. Each call has a wall-clock timeout of 120 s.

| ID | Wire / models | Setup | Assertions |
|---|---|---|---|
| L1 `answer_at_max_iterations` | Converse × 4 Nova models, `ask()` | tool `next_clue(step)` that always succeeds and tells the model to call it again with `step + 1`; `max_iterations=3` | returns in time; non-empty text; marker `True`; tool executed at least 3 times; `usage.extra_usage["rounds"] == 4` |
| L2 `failing_tool_is_bounded` | Converse × 4 Nova models, `ask()` | tool `read_segments(doc_id)` that always raises `ValueError("doc_id not found")`; `max_iterations=3` | returns in time; non-empty text; at most 4 model rounds; every recorded `ToolCall` has `error` set |
| L3 `stream_answer_at_max_iterations` | Converse, `nova-lite`, `ask_stream()` | as L1 | chunks yielded; terminal `AIMessage` has the marker |
| L4 `key_auth_current_botocore` | Converse, `nova-lite` | client built with the Bedrock API key; skipped unless `botocore >= 1.40.61` and a key is configured | one-word answer, no `TypeError` |
| L5 `prompt_cache_accepted` | Converse × 4 Nova models | `prompt_cache=True`, a system prompt above the cache minimum, two identical calls; skipped when `_sdk_accepts_cache_point()` is `False` | no error on either call; `cacheWriteInputTokens` or `cacheReadInputTokens` above 0 across the two calls |
| L6 `mantle_answer_at_max_iterations` | Mantle, `openai.gpt-oss-120b`, `ask()` and `ask_stream()` | as L1 | non-empty text; marker `True` |

### Validation Contract

tests:
- packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py
- packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py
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
# _chat_completion for ask()/ask_stream(); both record the kwargs of every request.
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

1. [ ] With a model that always requests tools, `BedrockConverseBase.ask()`, `ask_stream()` and
       `resume()` and `OpenAIBaseClient.ask()`, `ask_stream()` and `resume()` each make exactly
       `max_iterations + 1` model requests and return the final turn's text.
2. [ ] The default limit is 15; `max_iterations=` on the constructor changes it per client and
       `max_iterations=` on `ask()` / `ask_stream()` changes it per call.
3. [ ] A value that is not an `int >= 1` raises `ValueError` before any request is sent.
4. [ ] `AIMessage.metadata["max_iterations_reached"]` is `True` exactly when the answer came from
       the final turn, and absent otherwise.
5. [ ] The Converse final request has no `toolConfig` and no `toolUse` / `toolResult` block, and is
       built by `BedrockBudgetAdapter.prepare_finalization`.
6. [ ] The OpenAI-wire final request keeps `tools`, sets `tool_choice="none"` and ends with the
       instruction message; with no `tools` it only gains the instruction message.
7. [ ] Tool calls returned by a final turn are never executed.
8. [ ] A call that ends before the limit sends the same requests as before this feature (existing
       multi-round, budget and prompt-cache tests pass unmodified).
9. [ ] `_StaticBedrockTokenProvider("…").load_token(signing_name="bedrock")` returns the provider.
10. [ ] `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` exists, is marked
        `real_llm`, and is skipped without `PARROT_TEST_REAL_LLM=1`.
11. [ ] A live run of that module with `botocore >= 1.40.61` passes L1–L6 for `nova-pro`,
        `nova-lite`, `nova-micro`, `nova-2-lite` and the Mantle leg; a model the account cannot
        reach is reported as skipped with the provider's error. The run's output is saved to
        `artifacts/logs/feat-1015-live-e2e.txt` and summarised in the task's Completion Note.
12. [ ] The live run is made from an overlay environment; the shared `.venv` is not modified.
13. [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
14. [ ] `ruff check` passes on every touched file; the Validation Contract passes.
15. [ ] `sdd/specs/google-tool-loop-guards.spec.md` carries the FEAT-1015 note (Module 5).
16. [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
        External Dependencies (the §3 Necessity Ladder holds).
17. [ ] `AbstractClient` (`clients/base.py`), `tool_loop_guard.py`, every `pyproject.toml` and
        `uv.lock` are untouched.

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
| Converse final turn | existing loop body | assigning the returned payload to `payload` before the next iteration | `A/bedrock.py:1431-1444`, `1865-1874`, `2192-2205` |
| `OpenAIBaseClient._round_limit_request` | `call_completion(model=…, messages=…, use_tools=…, **args)` | the existing next-round call | `O:769` |
| stream final turn | `self._chat_completion(…, stream=True, **args)` | the existing round call | `O:1399-1401` |
| `max_iterations` from a bot | `client.ask` / `client.ask_stream` signature | `inspect.signature` forwarding | `packages/ai-parrot/src/parrot/bots/base.py:1920-1926`, `2778-2779` |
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
| `A/bedrock.py` | MODIFY | `        _max_tool_rounds = 25  # safety cap, same depth as ask()` | `bedrock.py:1850` | 1 |
| `A/bedrock.py` | MODIFY | `        for _round in range(_max_tool_rounds):` | `bedrock.py:1856` | 1 |
| `A/bedrock.py` | MODIFY | `        _budget_call_id_r = str(uuid.uuid4())` … `        while True:` (the `resume()` loop) | `bedrock.py:2183`, `2186` | 1 (`while True:` alone: 2) |
| `O` | MODIFY | `        self._timeout = kwargs.pop("timeout", self._default_timeout)` | `openai_base.py:141` | 1 |
| `O` | MODIFY | `        default_tool_name: str \| None = None,` | `openai_base.py:553` | 1 |
| `O` | MODIFY | `        while getattr(result, "tool_calls", None):` | `openai_base.py:640` | 1 |
| `O` | MODIFY | `        _max_tool_rounds = 25  # safety cap` | `openai_base.py:1380` | 1 |
| `O` | MODIFY | `        for _round in range(_max_tool_rounds):` | `openai_base.py:1386` | 1 |
| `packages/ai-parrot/tests/clients/test_bedrock_credentials.py` | MODIFY | `        provider = _StaticBedrockTokenProvider("ABSK-TOKEN")` | `test_bedrock_credentials.py:152` | 1 |
| `sdd/specs/google-tool-loop-guards.spec.md` | MODIFY | `- **Tool disabling, forced final turn and a round limit in the OpenAI, Anthropic and Bedrock clients.**` (line start) | `google-tool-loop-guards.spec.md:83` | 1 |
| `wiki/clients/openai-compatible.md`, `wiki/clients/bedrock-mantle.md` | MODIFY | — (append a section) | — | — |
| `packages/ai-parrot-client-amazon/tests/unit/test_bedrock_max_iterations.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_openai_base_max_iterations.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/clients/test_bedrock_nova_live_e2e.py` | CREATE | — | — | — |
| `wiki/clients/bedrock-converse.md` | CREATE | — | — | — |

The `ask()` / `ask_stream()` signature lines (`prompt_cache: bool = False,` occurs twice in
`A/bedrock.py`; `lazy_loading: bool = False,` three times in `O`) are ambiguous as anchors: attach
the new argument by the method's `async def` line and the line numbers in "Existing Class
Signatures".

---

## 7. Implementation Notes & Constraints

> Architecture decisions stay with the thinking model. A delegated
> implementation may only express a decision already recorded here and in
> the TASK's implementation blocks — it must never invent an API, choose a
> file, or resolve an open design question.

### Patterns to Follow

- **One extra branch per loop, no second dispatch site.** In each Converse loop, after a tool round
  is appended to the conversation, check whether the number of executed tool rounds equals the
  limit; if so replace `payload` with `_round_limit_payload(...)` and record that the final turn is
  pending. The next iteration dispatches it through the code that is already there. After that
  iteration the loop ends whatever the stop reason.
- **Counting.** Count executed tool rounds, not requests: `ask()` and `resume()` already have
  `_lc_round_number`; `ask_stream()` has `_round`. A fallback-model retry is not a round.
- **Streams.** Replace `range(_max_tool_rounds)` with a range of `limit + 1` and remove the
  constant; the last index is the final turn.
- **OpenAI wire.** In `_run_tool_call_loop`, the check sits just before the next-round completion
  (`O:769`): when `round_number` equals the limit, call `_round_limit_request(messages, args)` and
  use its return value for that one completion; after it, leave the loop without inspecting
  `tool_calls`. `args` itself is never changed, so a caller holding it sees no difference.
- **Marker.** `ask()` and `resume()` of `OpenAIBaseClient` derive it from the returned
  `round_number` (greater than the limit); the Bedrock methods from their own flag.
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
- **Default stream limit drops from 25 to 15** for Bedrock Converse and every client inheriting
  `OpenAIBaseClient.ask_stream()`, the dev-loop Nova coding seat included. A flow that needs 16–25
  rounds now gets a final turn at 15. Mitigation: per-call or per-client `max_iterations`; state
  it in the wiki pages and the PR description.
- **`OpenAIClient` and `MetaClient` become bounded at 15** in `ask()` through the shared loop,
  with no per-call argument (Non-Goals). Before this feature they were unbounded.
- **No test asserts the 25-round cap** (`grep -rn "_max_tool_rounds" packages/*/tests` finds only
  the unrelated `_invoke_max_tool_rounds` of the Google client), so removing the constant needs no
  test change. Existing tests must pass unmodified (AC 8).
- **Final-turn history is rewritten on Converse.** Tool blocks become text and reasoning blocks are
  kept as they are. Under extended thinking the service may reject the rewritten conversation; a
  failure of the final request propagates like any other request error. Not covered by the live
  scenarios (Nova text models do not use it there).
- **`prepare_finalization` serialises the payload as JSON.** A payload holding raw `bytes` (an
  attached image or document) may not serialise. This limit already exists on the token-budget
  path; it is not widened here. See Known Shortcuts.
- **`tool_choice="none"` on other OpenAI-compatible endpoints** is verified live only on Bedrock
  Mantle. An endpoint that rejects it fails only when the limit is reached, where before it would
  have kept looping.
- **Structured output.** A final-turn answer goes through the normal structured-output parsing;
  the existing fallback to raw text applies when it does not parse.
- **The shared `.venv` has botocore 1.35.36.** There `cachePoint` is skipped, so L5 skips, and L4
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
  skips a model or endpoint the account cannot reach.
- **L5 on models without prompt caching.** If a Nova model accepts the request but reports no cache
  tokens on two identical calls, record the output and mark that one parameter `xfail` with the
  evidence in the reason; do not weaken the assertion for the other models.
- **Release gap.** Every published version still sends `promptCaching` and still has the
  `load_token` defect; users get the fixes with the next release.

### External Dependencies

None. No package is added or re-pinned.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | final turn reuses `BedrockBudgetAdapter.prepare_finalization` and its fixed instruction | cannot serialise a payload with raw `bytes` attachments; one wording for budget and round-limit finalization | a round limit is hit on a call with binary attachments, or the live run shows the wording gives poor answers |
| M3 | final turn relies on `tool_choice="none"` | endpoints that ignore or reject the value | a supported endpoint is found that rejects it — then drop `tools` for that client |

---

## Consequences

<!-- decision-audit: input_digest=sha256:a3fa3d59022c2fa3cb59dc16efda353c5efee9879172c96e6ce2ca2c3951f950 evaluation_digest=sha256:1fc17837b18aa176ac0ada853658e1253e98132938bd4038a2305e172e5db4c6 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/amazon-bedrock-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: bedrock, botocore, mantle, nova, tool-loop
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "bedrock",
      "botocore",
      "mantle",
      "nova",
      "tool-loop"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/amazon-bedrock-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:1fc17837b18aa176ac0ada853658e1253e98132938bd4038a2305e172e5db4c6",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a3fa3d59022c2fa3cb59dc16efda353c5efee9879172c96e6ce2ca2c3951f950",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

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
  Does not block: every entry point is bounded by this feature, and L2 reproduces the shape of the
  failure (a tool that always fails on an unknown id).
- [ ] The final turn replaces the request that `GoogleGenAIClient` would still send with tools
  enabled (§2 Overview), and the default stream limit drops from 25 to 15 — *Owner: Jesus Lara*.
  Proceeding as written; say so before `/sdd-task` if either should differ.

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
    (`cachePoint` only, model families, when it is skipped), the tool loop with `max_iterations`,
    the final turn and the `max_iterations_reached` marker, and how it interacts with token budgets.
  - `wiki/clients/openai-compatible.md` — update: `max_iterations` on `OpenAIBaseClient`
    (default 15, replaces the 25-round stream cap), the `tool_choice="none"` final turn, which
    subclasses get a per-call argument.
  - `wiki/clients/bedrock-mantle.md` — update: the round limit applies through `OpenAIBaseClient`;
    Mantle serves no Nova model; correct the stale "Related files" path to
    `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`.
- **API modules** (informational — docstring completeness expectation):
  - `parrot.clients.amazon.bedrock`
  - `parrot.clients.openai_base`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial draft from `sdd/proposals/amazon-bedrock-fixes.proposal.md` |
