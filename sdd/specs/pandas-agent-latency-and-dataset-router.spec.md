---
type: feature
base_branch: dev
projects:
  - ai-parrot
  - ai-parrot-client-google
  - ai-parrot-server
tags:
  - pandas-agent
  - google-client
  - latency
  - dataset-manager
  - routing
docs:
  policy: required
  pages:
    - wiki/bots/pandas-agent-capabilities.md
  api_modules:
    - parrot.bots.data
    - parrot.clients.google.client
    - parrot.tools.dataset_manager.tool
    - parrot.tools.manager
    - parrot.clients.base
    - parrot.bots.base
---

# Feature Specification: PandasAgent Latency Reduction & Optional DatasetManager Router

**Feature ID**: FEAT-931
**Date**: 2026-12-01
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement
`PandasAgent` instances running on `gemini-3.8-flash` (such as `agents/pokemon_finance.py`) experience **30–43 second latency** even on simple conversational prompts (e.g., *"Hi, my name is Jesus Lara, I'm a developer on TROC and I'm testing this bot, is OK?"*). Live empirical telemetry isolated two distinct architectural causes (in addition to a separate Closed Tool Manifest bug fixed independently):

1. **Constrained-decoding TTFT stall on Gemini 3.7/3.8 Flash (`response_schema` + `combined_mode`)**:
   - Even with a **36-token prompt and zero tools**, sending `response_schema=PandasAgentResponse` to `gemini-3.8-flash` or `gemini-3.7-flash` stalls **27–40s in Time-To-First-Token (TTFT)** while token decoding itself takes `< 0.8s`.
   - Combining `tools` with `response_mime_type="application/json"` on `gemini-3.8-flash` still stalls (~12.5s), whereas **`tools` + plain-text fast-path inline JSON** (`PandasAgent._build_fast_path_json_addendum`) completes in **~2.9–3.1s**, and **no-tool JSON mode** (`response_mime_type="application/json"` without `response_schema`) completes in **~2.16s**.
   - Currently, `GoogleGenAIClient._default_combined_call_prefixes` includes `"gemini-3.8-flash"` and `"gemini-3.7-flash"`, forcing `combined_mode=True` (`tools + response_schema`) on every turn and bypassing the fast-path inline JSON parser that already exists in `GoogleGenAIClient.ask()`.
   - Additionally, `PandasAgent._is_conversational_query()` only skips forced `PandasAgentResponse` for bare greetings (`^\s*(?:hi|hello|...)\b[\s!.?]*$`), causing conversational introductions and casual meta-questions to pay the full structured-output + tool-schema penalty.

2. **DatasetManager tool-surface bloat and unconditional tool injection**:
   - `DatasetManager.exclude_tools` only excludes 4 methods (`setup`, `add_dataset`, `list_available`, `replay_datasources`), exposing **34 `dataset_*` tools** to the LLM on every turn — including ~13 programmatic/admin/deprecated methods (`add_airtable_source`, `add_deltatable_source`, `add_iceberg_source`, `add_mongo_source`, `add_smartsheet_source`, `add_table_source`, `create_deltatable_from_parquet`, `create_iceberg_from_dataframe`, `get_active_dataframes_lazy`, `load_data`, `materialize`, `set_filters`, `get_datasets_summary`).
   - Combined with REPL, skill, glossary, and episodic-memory tools, `PokemonFinance` sends **51–52 tool declarations (~12,864 prompt tokens)** on *every* request — including greetings and *"what can you do?"* questions that need zero data tools.
   - There is currently no optional pre-call router in `PandasAgent.ask()` to conditionally inject `DatasetManager` (and data-analysis) tools only when the user's question actually requires dataset operations.

### Goals
- **G1 (Google structured-output latency)**: Eliminate the 27–40s `response_schema` TTFT stall on `gemini-3.8-flash` and `gemini-3.7-flash` by:
  - Removing `"gemini-3.8-flash"` and `"gemini-3.7-flash"` from `GoogleGenAIClient._default_combined_call_prefixes` so tool-using turns use the fast-path inline JSON flow (~3s) with automatic two-phase fallback (`_reformat_to_structured`).
  - Adding a configurable `_default_prompt_schema_prefixes` gate (default `("gemini-3.8-flash", "gemini-3.7-flash")`) so non-tool structured calls (`ask(use_tools=False)` / `invoke()`) on affected models use `response_mime_type="application/json"` + compact JSON schema guidance in the prompt instead of server-side constrained `response_schema`, keeping latency ~2–3s while preserving Pydantic validation and fallback parsing.
  - Updating `_default_reformat_model` to `"gemini-3.6-flash"` (verified ~1.93s with full `PandasAgentResponse` `response_schema`, avoiding deprecated `gemini-3.5-flash` while staying off the slow 3.7/3.8 constrained-decoding path).
- **G2 (DatasetManager tool-surface hygiene)**: Trim `DatasetManager.exclude_tools` to exclude programmatic source-registration, storage-creation, deprecated, and internal Python-only methods from the default LLM tool list, cutting tool count from 34 to ~21 without breaking any Python API or existing agent.
- **G3 (Optional router in `PandasAgent.ask()` and `ask_stream()`)**: Add an opt-in, concurrency-safe pre-LLM router (`dataset_router: bool = False` on `PandasAgent`) with a two-tier decision pipeline. Initial support is Google-only, gated by the enforced-overlay capability described in §2. Explicit `use_tools=False` skips classification and sends no tools:
  - **Tier 0 (0ms heuristic)**: Expanded `_is_conversational_query()` catches greetings, self-introductions, and meta/capability questions immediately with zero LLM overhead.
  - **Tier 1 (Lightweight LLM classifier)**: Calls a fast lightweight model (e.g., `gemini-3.1-flash-lite` via `self._llm.invoke()`, `max_tokens=64`, tight timeout, fail-open) to decide whether the turn requires:
    - `data_analysis`: inject `DatasetManager` + pandas/prophet/to_json tools via per-call `tools=[...]` overlay (never mutating shared `ToolManager`) and keep `PandasAgentResponse`.
    - `non_data_tools`: omit `DatasetManager`/data tools, keep lightweight persistent non-data tools (e.g., skills, glossary, episodic memory), skip forced `PandasAgentResponse` unless caller explicitly requested `structured_output`.
    - `conversational`: pass `use_tools=False` (0 tool declarations sent), skip forced `PandasAgentResponse`, and keep a compact dataset catalog summary so *"what datasets do you have?"* is still answered accurately.
- **G4 (Isolated and enforced request tools)**: Bind Google request tools in a client-owned ContextVar and dispatch them through the owning ToolManager, preserving all policy, grant, confirmation, credential, observer, and output handling. Cover `ask`, `ask_stream`, and `invoke`, including nested calls, cancellation, and stream closure. Never register overlays persistently or dispatch them directly with `tool.execute()`.

### Non-Goals (explicitly out of scope)
- Fixing the Closed Tool Manifest `str(t)` bug at `client.py:3959` (handled immediately as an independent bugfix).
- Changing tool-routing behavior when `dataset_router=False`. The global schema strategy, conversational schema exemption, and documented default-tool trimming still apply; agents needing excluded tools must use `expose_admin_tools=True`.
- Extending enforced request overlays to OpenAI, Anthropic, or other providers in this feature. Their router-disabled use remains supported; router opt-in is rejected until equivalent support is implemented and tested.
- Removing any Python method from `DatasetManager` — excluded methods remain fully callable from Python code (`await dm.add_table_source(...)`, etc.).
- Modifying `IntentRouterMixin` or FEAT-224 embedding-based `OutputMode` routing (the new `DatasetManager` router composes cleanly alongside it).
- Removing `combined_call_prefixes` configurability introduced by FEAT-193.
- Committing a `dataset_router = True` opt-in for `PokemonFinance`. `agents/pokemon_finance.py` is gitignored (`/agents/*`) and untracked; it is opted in only locally for the manual live check in §4, never with `git add -f`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:61e2736382c646df374a60f8a7f12979b36803a6e82b2735fd7b45823c61d980 evaluation_digest=sha256:a3911849aa67991d856f088b1caaf521c8ae5f6ec26794231c703a307fa69a0c rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
This feature introduces three orthogonal, composable latency improvements:

1. **Google Client Schema-Strategy Gate (`packages/ai-parrot-client-google`)**:
   - Separates two independent capabilities on `GoogleGenAIClient`:
     1. `_combined_call_prefixes`: models that send `tools` + `response_schema` in one call. Removing `"gemini-3.8-flash"` and `"gemini-3.7-flash"` restores the fast-path inline JSON flow (`PandasAgent._build_fast_path_json_addendum` → `GoogleGenAIClient` fast-path parser → `_reformat_to_structured` recovery).
     2. `_prompt_schema_prefixes` (default `("gemini-3.8-flash", "gemini-3.7-flash")`, overridable via constructor kwarg `prompt_schema_prefixes`): models where even no-tool `response_schema` exhibits high TTFT latency. For these models, `_apply_structured_output_schema()` sets `response_mime_type="application/json"` without setting `response_schema` and retains its schema-dict return contract. Callers append separate `_build_prompt_schema_instruction()` guidance to `system_instruction` (or `format_prompt`), validate with `_parse_structured_output()`, and recover or raise explicitly on validation failure.
   - Updates `PandasAgent._client_uses_split_structured_with_tools(client)` to check whether the resolved model actually runs in split mode (i.e. `not client._supports_combined_tools_and_schema(model, client._combined_call_prefixes)`), so the inline JSON addendum is appended only when the client uses split mode.

2. **DatasetManager Default Tool Hygiene (`packages/ai-parrot`)**:
   - Expands `DatasetManager.exclude_tools` to exclude programmatic registration, storage creation, deprecated, and internal Python-only methods from `get_tools()`.
   - Adds an opt-in `expose_admin_tools: bool = False` constructor flag (or caller-passed `exclude_tools` override via `AbstractToolkit`) for rare agents that explicitly want the LLM to register external sources dynamically.

3. **Optional Pre-LLM DatasetManager Router (`packages/ai-parrot`)**:
   - When `PandasAgent(..., dataset_router=True)` is configured:
     - `_get_default_tools()` registers non-data tools normally in `self.tool_manager`, while storing the data-analysis tool group (`PythonPandasTool`, `ProphetForecastTool`, `ToJsonTool`, and `DatasetManager` tools) separately (not in persistent `self.tool_manager`).
     - In both `PandasAgent.ask()` and the inherited streaming path, after client/history/output-mode resolution and caller-disable handling but before system prompt construction, `_route_data_tools(question, rendered_history)` classifies the turn into `DataToolRoute` (`CONVERSATIONAL`, `NON_DATA_TOOLS`, or `DATA_ANALYSIS`) via Tier 0 regex + Tier 1 lightweight LLM call (fail-open on classifier timeout/ordinary error only when tools are permitted; cancellation propagates).
     - When `DATA_ANALYSIS` is chosen, the agent resolves fresh `DatasetManager` tools + pandas/prophet/to_json tools and passes them per-call via `llm_kwargs["tools"] = data_tools`, which Google binds in a client-owned ContextVar and forwards to ToolManager for enforced request-local lookup. This is permitted only when the caller allows tools.
     - When `CONVERSATIONAL` is chosen, `use_tools=False` and `return_structured=False` (unless caller passed explicit `structured_output`), skipping all 51 tool schemas and `PandasAgentResponse`.

### Request precedence and supported providers

Apply these rules identically to `ask()` and `ask_stream()`:

1. Resolve the effective client, including any per-call `llm` override, before routing. With router opt-in, require `supports_enforced_request_tools=True`. Default this capability to `False` on AbstractClient; Google advertises it only after M1 is complete. Reject unsupported clients with an actionable `ValueError` before classifier/provider calls or registry mutation, even when tools are disabled. Recheck after client replacement; a `tools` parameter alone is not evidence of support.
2. For a supported client, explicit `use_tools=False` wins over every route, schema, output mode, and fail-open result. Skip Tier 0/Tier 1 classification, send `use_tools=False` and no overlay, and preserve explicit structured output. An output schema does not authorize tool execution.
3. When tools are permitted, explicit structured output or a visual/tabular mode forces `DATA_ANALYSIS`; otherwise classify. Compute `effective_use_tools = use_tools and route != DataToolRoute.CONVERSATIONAL`. Only `DATA_ANALYSIS` receives the data bundle. `NON_DATA_TOOLS` withholds REPL, Prophet, ToJson, and DatasetManager while retaining non-data tools.
4. Preserve explicit `structured_output` and `return_structured=False`. Otherwise analytical routes retain the entry point's default structured behavior. Build the prompt and client kwargs from the same request-local decision.

### Enforced request-tool dispatch

- Add an optional keyword-only `request_tools` mapping to `ToolManager.execute_tool()` and forward it to `_execute_tool_impl()`. Resolve from that mapping first, then persistent registration; validate that each key matches its tool name. Empty mappings must not inherit another call's overlay. Do not mutate `_tools` or clone/swap the shared manager per request.
- After lookup, use the existing execution path exactly once: observer, TOOL_CALL guardrails, grant and confirmation checks, permission resolver and credential broker propagation, redaction/TOOL_OUTPUT handling, result envelopes, and cancellation behavior. Deferred tools must receive the policy configuration normally supplied during registration/execution. Denial prevents the callable from running.
- AbstractClient forwards only its current overlay to this manager entry point; `_tool_param_names()` uses the same lookup for context filtering. Google removes its direct overlay `tool.execute()` branch and delegates to the common path after alias translation. The ContextVar must be owned by the client instance, not a shared unkeyed module global.
- Google binds a fresh mapping, including an empty one for tool-less calls, on `ask`, `ask_stream`, and `invoke`, and resets its token in `finally`. Streaming keeps the scope active through iteration, then resets on exhaustion, exceptions, cancellation, and `aclose()`. Nested calls restore the outer mapping. Declaration building, manifests, aliases, lazy discovery, parameter introspection, and dispatch must agree on request-visible tools; lookup caches must not retain an earlier request's tools.

### Streaming integration

PandasAgent currently inherits `BaseBot.ask_stream()`. M3 adds a protected request-preparation hook to BaseBot with a no-op default for other bots, invoked after effective-client/history/output-mode resolution and before system-prompt construction. PandasAgent implements it using the same preparation helper as its custom `ask()`. Returned request-local options control `tools_enabled`, structured output, and final client `tools`/`use_tools` kwargs. Preserve chunks, history persistence, guardrails, and budget handling; do not emulate streaming by buffering `ask()`. Tests must exercise the inherited public `PandasAgent.ask_stream()` path.

### Split structured invocation

Changing `_default_combined_call_prefixes` also changes `GoogleGenAIClient.invoke()`. Before removing the affected models, M1 must replace its legacy text-only first phase with a bounded tool loop: execute all returned function calls through ToolManager, return their results to the model, and continue until final text is available. Only then parse or reformat. Unexecuted function-call responses are never a valid input to the structured second phase.

### Component Diagram
```
User Question ──► PandasAgent.ask() / ask_stream()
                      │
                      ├── dataset_router=False ──► Existing path (trimmed DatasetManager tools)
                      │
                      └── dataset_router=True
                              │
                              ▼
                  Validate client; honor use_tools=False first
                              │
                  _route_data_tools(question, history) if tools permitted
                      │
                      ├── Tier 0: _is_conversational_query() ──► CONVERSATIONAL (0ms)
                      │
                      └── Tier 1: lightweight LLM invoke() (~300ms, fail-open)
                              │
                              ├── CONVERSATIONAL  ──► use_tools=False, return_structured=False (0 tools)
                              ├── NON_DATA_TOOLS  ──► persistent non-data tools only (skills/glossary/memory)
                              └── DATA_ANALYSIS   ──► inject DatasetManager + REPL tools via ContextVar
                                                      request-scoped tools=[...]
                                                      ToolManager enforcement before execution
                                                              │
                                                              ▼
                                              GoogleGenAIClient.ask() / ask_stream()
                                                ├── 3.7/3.8-flash: tools + inline JSON fast-path (~3s)
                                                │     └── parse fail? ──► _reformat_to_structured(3.6-flash)
                                                └── 3.6/4.x/Pro: combined_mode (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GoogleGenAIClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py`) | modifies | Updates `_default_combined_call_prefixes`, `_default_reformat_model`, adds `_default_prompt_schema_prefixes` & `ContextVar`-backed `_request_tools` |
| `AbstractClient` (`packages/ai-parrot/src/parrot/clients/base.py`) | modifies | Owns client-local request lookup, capability default, manager forwarding, and parameter introspection |
| `ToolManager` (`packages/ai-parrot/src/parrot/tools/manager.py`) | modifies | Adds request-local lookup to enforced execution without registry mutation |
| `BaseBot` (`packages/ai-parrot/src/parrot/bots/base.py`) | modifies | Adds no-op streaming preparation hook; PandasAgent supplies routing |
| `AgentTalk` (`packages/ai-parrot-server/src/parrot/handlers/agent.py`) | modifies | Uses scoped deferred REPL accessors for router-enabled sessions |
| `DatasetManager` (`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`) | modifies | Expands `exclude_tools` tuple to hide programmatic/internal/deprecated methods |
| `PandasAgent` (`packages/ai-parrot/src/parrot/bots/data.py`) | modifies | Adds `dataset_router`, `dataset_router_model`, `dataset_router_timeout` params, `_route_data_tools()`, expands `_GREETING_PATTERNS`, refines `_client_uses_split_structured_with_tools()` |
| `IntentRouterMixin` (`packages/ai-parrot/src/parrot/bots/mixins/intent_router.py`) | coexists | Runs output-mode routing independently; if output-mode router resolves `STRUCTURED_CHART`/`TABLE`/`MAP`, forces `DATA_ANALYSIS` without Tier 1 only when tools are permitted; never overrides `use_tools=False` |

### Data Models
```python
from enum import Enum
from pydantic import BaseModel, Field


class DataToolRoute(str, Enum):
    """Per-turn tool-injection route decided by the PandasAgent dataset router."""

    CONVERSATIONAL = "conversational"
    NON_DATA_TOOLS = "non_data_tools"
    DATA_ANALYSIS = "data_analysis"


class DataRouteDecision(BaseModel):
    """Structured decision returned by the lightweight DatasetManager router."""

    route: DataToolRoute = Field(
        default=DataToolRoute.DATA_ANALYSIS,
        description=(
            "'conversational' for greetings, introductions, thanks, or general "
            "capability/meta questions answerable without tools; "
            "'non_data_tools' for glossary, skill, or memory operations that do "
            "not touch datasets; 'data_analysis' for any question requiring "
            "dataset inspection, querying, calculations, forecasting, or charts."
        ),
    )
    reason: str = Field(default="", description="Short 1-sentence rationale for logging.")
```

### New Public Interfaces
```python
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):
    def __init__(
        self,
        ...,
        dataset_router: bool = False,
        dataset_router_model: Optional[str] = None,
        dataset_router_timeout: float = 3.0,
        **kwargs,
    ) -> None: ...

    async def _route_data_tools(
        self,
        question: str,
        *,
        rendered_history: Optional[Sequence[Any]] = None,
        output_mode: Any = None,
        structured_output: Optional[Any] = None,
    ) -> DataRouteDecision: ...


# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
class GoogleGenAIClient(AbstractClient):
    _default_prompt_schema_prefixes: tuple[str, ...] = (
        "gemini-3.8-flash",
        "gemini-3.7-flash",
    )

    def __init__(
        self,
        ...,
        prompt_schema_prefixes: Optional[tuple[str, ...]] = None,
        **kwargs,
    ) -> None: ...

    @staticmethod
    def _uses_prompt_json_schema(
        model: "str | GoogleModel | None",
        prefixes: "tuple[str, ...]",
    ) -> bool: ...
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Google Schema Strategy & Enforced Request Tools | yes | `_default_combined_call_prefixes`, `_default_prompt_schema_prefixes`, `_default_reformat_model`, `_uses_prompt_json_schema()`, `_apply_structured_output_schema()`, client-owned ContextVar, enforced manager dispatch, split-invoke execution | — |
| M2: DatasetManager Default Tool Hygiene | yes | Expanded `DatasetManager.exclude_tools` tuple + optional `expose_admin_tools: bool = False` kwarg | — |
| M3: PandasAgent Router, Streaming & Session Integration | yes | `DataToolRoute`, `DataRouteDecision`, `dataset_router`/`dataset_router_model`/`dataset_router_timeout` init kwargs, `_route_data_tools()`, `_is_conversational_query()`, shared streaming preparation, caller-disable precedence, supported-provider gate, scoped session tools | — |
| M4: Documentation Update | yes | Update `wiki/bots/pandas-agent-capabilities.md` with DatasetManager router config and Gemini 3.7/3.8 schema strategy notes | — |

### Module 1: Google Schema Strategy & Enforced Request Tools
- **Paths**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py`, `packages/ai-parrot/src/parrot/clients/base.py`, `packages/ai-parrot/src/parrot/tools/manager.py`
- **Responsibility**:
  - Remove `"gemini-3.8-flash"` and `"gemini-3.7-flash"` from `_default_combined_call_prefixes` so tool-using requests take the fast-path inline JSON flow instead of the 30s constrained-decoding path.
  - Add `_default_prompt_schema_prefixes = ("gemini-3.8-flash", "gemini-3.7-flash")` and constructor kwarg `prompt_schema_prefixes`. When `_uses_prompt_json_schema(model, self._prompt_schema_prefixes)` is True on a non-tool structured call (`ask(use_tools=False)` or `invoke()`), `_apply_structured_output_schema()` sets `response_mime_type="application/json"` without setting `response_schema`, and callers append a compact JSON schema instruction to `system_instruction`.
  - Update `_default_reformat_model` from `GoogleModel.GEMINI_3_5_FLASH.value` to `GoogleModel.GEMINI_3_6_FLASH.value` (verified 1.93s with `PandasAgentResponse`, non-deprecated).
  - Implement the complete enforced request-tool contract in §2, including parameter introspection and all three entry points. Migrated Google calls must not fall back to a shared-instance `_request_tools` dict. Other providers retain their existing behavior with capability defaulting to `False`.
  - Add `supports_enforced_request_tools: bool = False` to AbstractClient; enable it on Google only with full isolation/enforcement support.
  - Repair split `invoke()` before changing the combined prefixes. Run a bounded chat/tool loop on the requested model without response schema. Execute every returned call through the enforced manager, send function responses back, and continue to final text. Preserve call identifiers, multiple calls per round, tool error/denial semantics, truncation, cancellation, and iteration limits. Exhaustion raises `InvokeError` rather than formatting an unfinished tool request.
  - Parse final text against the requested output type; if needed, use `_reformat_to_structured()` on `_reformat_model`, then validate again. Preserve InvokeResult usage/model metadata across both phases and existing budget/truncation behavior. Recovery never replays completed tools.
  - Preserve `_apply_structured_output_schema()`'s optional schema-dict return contract and render prompt guidance separately with `_build_prompt_schema_instruction()`, using the actual resolved model. For no-tool `ask()` and `invoke()`, a raw-string parse failure triggers recovery or explicit failure; never silently treat raw text as the requested Pydantic model.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/clients/base.py
  # Construct one ContextVar per client instance, not a shared module global.
  # Class-level capability defaults to False; Google opts in after M1.
  supports_enforced_request_tools: bool = False

  # packages/ai-parrot-client-google/src/parrot/clients/google/client.py  (modifies client.py:152, client.py:1477, client.py:1647, client.py:3756, client.py:4665)
  class GoogleGenAIClient(AbstractClient):  # verified: client.py:124
      _default_combined_call_prefixes: tuple[str, ...] = (
          "gemini-4-neon",
          "gemini-4-argon",
          "gemini-4-carbon",
          "gemini-4-hydrogen",
          "gemini-3.6-flash",
          "gemini-3.5-flash",
          "gemini-3.5-flash-lite",
          "gemini-3.1-pro",
          "gemini-3.1-flash-lite",
      )
      _default_prompt_schema_prefixes: tuple[str, ...] = (
          "gemini-3.8-flash",
          "gemini-3.7-flash",
      )
      _default_reformat_model: str = GoogleModel.GEMINI_3_6_FLASH.value

      @staticmethod
      def _uses_prompt_json_schema(
          model: "str | GoogleModel | None",
          prefixes: "tuple[str, ...]",
      ) -> bool:
          """Return True when ``model`` should use JSON mode + prompt schema instead of server-side response_schema."""

      def _build_prompt_schema_instruction(self, output_config: StructuredOutputConfig) -> Optional[str]:
          """Render a concise JSON schema instruction block for prompt-guided JSON mode."""
  ```

### Module 2: DatasetManager Default Tool Hygiene
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
- **Responsibility**:
  - Expand `DatasetManager.exclude_tools` to exclude programmatic registration, storage creation, deprecated, and internal Python-only methods from LLM tool generation:
    - Existing: `"setup"`, `"add_dataset"`, `"list_available"`, `"replay_datasources"`
    - Added: `"add_airtable_source"`, `"add_deltatable_source"`, `"add_iceberg_source"`, `"add_mongo_source"`, `"add_smartsheet_source"`, `"add_table_source"`, `"create_deltatable_from_parquet"`, `"create_iceberg_from_dataframe"`, `"get_active_dataframes_lazy"`, `"get_datasets_summary"`, `"load_data"`, `"materialize"`, `"set_filters"`
  - Add optional `expose_admin_tools: bool = False` kwarg to `DatasetManager.__init__()` so callers that explicitly need LLM-driven source registration can opt back in cleanly.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py  (modifies tool.py:692, tool.py:723)
  class DatasetManager(AbstractToolkit):  # verified: tool.py:668
      _ADMIN_AND_INTERNAL_TOOLS: Tuple[str, ...] = (
          "add_airtable_source",
          "add_deltatable_source",
          "add_iceberg_source",
          "add_mongo_source",
          "add_smartsheet_source",
          "add_table_source",
          "create_deltatable_from_parquet",
          "create_iceberg_from_dataframe",
          "get_active_dataframes_lazy",
          "get_datasets_summary",
          "load_data",
          "materialize",
          "set_filters",
      )
      exclude_tools = ("setup", "add_dataset", "list_available", "replay_datasources") + _ADMIN_AND_INTERNAL_TOOLS

      def __init__(
          self,
          ...,
          expose_admin_tools: bool = False,
          **kwargs,
      ) -> None:
          """Initialize DatasetManager; when ``expose_admin_tools=True``, retain source-registration tools."""
  ```

### Module 3: PandasAgent Router, Streaming & Session Integration
- **Paths**: `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**:
  - Add `DataToolRoute` enum and `DataRouteDecision` Pydantic model.
  - Add opt-in constructor arguments `dataset_router: bool = False`, `dataset_router_model: Optional[str] = None`, `dataset_router_timeout: float = 3.0` to `PandasAgent.__init__()` (plus class-attribute defaults so subclasses like `PokemonFinance` can declare `dataset_router: bool = True` declaratively).
  - Expand `_GREETING_PATTERNS` / `_CONVERSATIONAL_PATTERNS` to cover conversational introductions (e.g., *"Hi, my name is …"*, *"Hello, I'm testing …"*) when no analytical/data keywords are present.
  - Update `_get_default_tools()` so when `self._dataset_router_enabled` is True, the data-analysis tool bundle (`PythonPandasTool`, `ProphetForecastTool`, `ToJsonTool`, and `DatasetManager` tools) is held in `self._deferred_data_tools` instead of being registered into persistent `self.tool_manager`, while still keeping `self._get_python_pandas_tool()` and `_sync_dataframes_from_dm()` working against the held `PythonPandasTool` / `ProphetForecastTool` instances.
  - Implement `async def _route_data_tools(...) -> DataRouteDecision`:
    - Called only after supported-client validation and caller-disable handling. When tools are permitted, short-circuits to `DATA_ANALYSIS` if caller passed explicit `structured_output` or output-mode routing resolved a visual/tabular mode (`STRUCTURED_CHART`, `STRUCTURED_TABLE`, `STRUCTURED_MAP`, `TABLE`, `A2UI`).
    - Tier 0: if `_is_conversational_query(question)` is True → returns `DataToolRoute.CONVERSATIONAL` (0ms).
    - Tier 1: invoke the effective client with `output_type=DataRouteDecision`, `dataset_router_model` (fallback to its `_lightweight_model`), `max_tokens=64`, `temperature=0.0`, `use_tools=False`, and `asyncio.wait_for` using the configured timeout. Include the last 1–2 rendered turn snippets in the prompt rather than passing an unsupported `history` argument to invoke. Read `InvokeResult.output`; invalid/missing decisions, ambiguity, timeout, or ordinary exceptions fail open. Propagate `CancelledError`.
  - Share request preparation between custom `ask()` and inherited `ask_stream()` via the §2 hook; do not load history twice:
    - With caller `use_tools=False`: skip classification, inject no overlay, send `use_tools=False`, and preserve explicit output requirements.
    - On `CONVERSATIONAL`: sets `effective_use_tools=False`, skips implicit structured output while preserving explicit schemas, and passes a compact 1-line dataset catalog summary into the tool-less prompt so capability/dataset-inventory questions remain accurate.
    - On `NON_DATA_TOOLS`: keeps `effective_use_tools = use_tools` without injecting `DatasetManager`/REPL tools, skips forced `PandasAgentResponse`.
    - On `DATA_ANALYSIS`: only when tools are permitted, preserves `return_structured=False` and collects fresh `self._collect_deferred_data_tools()` (held REPL/Prophet/ToJson + live `self._dataset_manager.get_tools()`) and passes them as `llm_kwargs["tools"] = data_tools`.
  - Validate the effective client capability before routing, including client overrides, on both entry points. Unsupported clients raise before LLM calls or registration.
  - Add scoped deferred session-tool accessors for AgentTalk; keep Python/Prophet lookup, dataframe synchronization, and `attach_dm()` working with the deferred instances. Router-enabled session REPL clones must never enter persistent registration and must be restored on every exit. Keep existing session registration for router-disabled agents.
  - Refine `_client_uses_split_structured_with_tools(client, model=None)` so it returns True only when the client/model actually runs in split mode (checking `_supports_combined_tools_and_schema` when available).
- **Depends on**: Module 1, Module 2
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/bots/data.py  (modifies data.py:425, data.py:627, data.py:1247, data.py:1350, data.py:1573)
  class PandasAgent(IntentRouterMixin, BasicAgent):  # verified: data.py:425
      dataset_router: bool = False
      dataset_router_model: Optional[str] = None
      dataset_router_timeout: float = 3.0

      def _collect_deferred_data_tools(self) -> List[AbstractTool]:
          """Return the per-request data tool bundle (REPL, Prophet, ToJson, live DatasetManager tools)."""

      async def _route_data_tools(
          self,
          question: str,
          *,
          rendered_history: Optional[Sequence[Any]] = None,
          output_mode: Any = None,
          structured_output: Optional[Any] = None,
      ) -> DataRouteDecision:
          """Classify whether this turn requires DatasetManager/REPL tools, non-data tools, or no tools."""

      @staticmethod
      def _client_uses_split_structured_with_tools(client: Any, model: Optional[str] = None) -> bool:
          """Return True when ``client`` splits tools + structured_output into two phases for ``model``."""
  ```

### Module 4: Documentation Update
- **Path**: `wiki/bots/pandas-agent-capabilities.md`
- **Responsibility**: Document Google-only initial support and unsupported-provider errors, streaming parity, caller-disable precedence, enforcement guarantees, router configuration, and the trimmed `DatasetManager` default tool list (`expose_admin_tools=True` opt-in), and the Gemini 3.7/3.8 Flash structured-output latency mitigation.
- **Depends on**: Module 1, Module 2, Module 3

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_combined_call_prefixes_excludes_3_7_and_3_8_flash` | M1 | Verifies `gemini-3.8-flash` and `gemini-3.7-flash` are NOT in `_default_combined_call_prefixes`, while `gemini-3.6-flash`, `gemini-4-*`, and `gemini-3.1-pro` remain whitelisted |
| `test_prompt_schema_prefixes_uses_json_mode_without_response_schema` | M1 | Verifies `_apply_structured_output_schema` omits `response_schema` and sets `response_mime_type="application/json"` for `gemini-3.8-flash` / `gemini-3.7-flash` when `_uses_prompt_json_schema` is True, and preserves `response_schema` for `gemini-3.6-flash` |
| `test_request_tools_contextvar_isolation` | M1 | Runs two concurrent `GoogleGenAIClient.ask()` calls (one with `tools=[dm_tool]`, one without) and asserts zero cross-contamination in `_build_tools()` and `_execute_tool()` |
| `test_dataset_manager_default_exclude_tools` | M2 | Asserts `DatasetManager().get_tools()` excludes `dataset_add_table_source`, `dataset_add_airtable_source`, `dataset_create_iceberg_from_dataframe`, `dataset_load_data`, `dataset_get_active_dataframes_lazy`, `dataset_materialize`, `dataset_set_filters`, while keeping core analysis tools (`dataset_list_datasets`, `dataset_fetch_dataset`, `dataset_get_metadata`, `dataset_get_dataframe`, `dataset_store_dataframe`, etc.) |
| `test_dataset_manager_expose_admin_tools_opt_in` | M2 | Asserts `DatasetManager(expose_admin_tools=True).get_tools()` restores the admin source-registration tools |
| `test_pandas_agent_router_disabled_by_default` | M3 | Verifies default `PandasAgent()` registers `DatasetManager` tools in `tool_manager` and makes zero router calls |
| `test_pandas_agent_router_conversational_skips_tools_and_schema` | M3 | Verifies `"Hi, my name is Jesus Lara, I'm testing this bot, is OK?"` and `"what can you do?"` route to `CONVERSATIONAL` with `use_tools=False`, no `PandasAgentResponse`, and 0 router LLM calls (Tier 0) |
| `test_pandas_agent_router_data_analysis_injects_dm_tools` | M3 | Verifies analytical questions route to `DATA_ANALYSIS`, inject `DatasetManager` + `python_repl_pandas` via per-call `tools=[...]`, and leave persistent `tool_manager` unmutated |
| `test_pandas_agent_router_non_data_tools_omits_dm_tools` | M3 | Verifies glossary/skill questions route to `NON_DATA_TOOLS` with `use_tools=True`, no `DatasetManager` tools injected, and persistent non-data tools available |
| `test_pandas_agent_router_fail_open_on_timeout_and_error` | M3 | Verifies router timeout or LLM exception fails open to `DATA_ANALYSIS` so data questions are never blocked |
| `test_client_uses_split_structured_with_tools_model_aware` | M3 | Verifies `_client_uses_split_structured_with_tools` returns `True` for `gemini-3.8-flash` and `False` for `gemini-3.6-flash` / `gemini-4-argon` |
| `test_request_tools_enforcement_parity` | M1 | Parameterize persistent and request-only tools: policy denial, denied grant/confirmation, missing credentials/resolver denial prevent execution; approval executes once; output policy/redaction and full result envelopes match |
| `test_request_tools_scope_lifecycle` | M1 | Cover `ask`, `ask_stream`, `invoke`, same-task nested calls across different clients, exception/cancellation, generator `aclose`, empty overlays, name collisions, alias/lazy lookup, and restoration; persistent registry is unchanged |
| `test_split_invoke_executes_tools_before_structuring` | M1 | For both affected models, mock multiple returned function calls and a second round; assert enforced execution and function-result messages occur before parsing/reformatting; success returns the requested model |
| `test_split_invoke_denial_and_iteration_exhaustion` | M1 | Denied calls never execute; error responses retain existing semantics; exhaustion/truncation raises; recovery never replays tools; combined-mode control models still work |
| `test_prompt_schema_validation_recovery` | M1 | Invalid no-tool JSON for `ask`/`invoke` triggers recovery or explicit failure; requested Pydantic output is never silently replaced by raw text |
| `test_router_rejects_unsupported_effective_client` | M3 | OpenAI/Anthropic clients (or faithful registration spies) and generic unsupported clients raise before classifier/provider calls or registration; cover construction/configuration and per-call override, both entry points, and `use_tools=False`; router-disabled controls continue working |
| `test_router_respects_caller_tool_disable` | M3 | Both entry points send zero declarations and no overlay for `use_tools=False`, with no classifier call; parameterize conversational/non-data/analytical prompts, explicit schema, visual modes, and a classifier stub that would timeout if called |
| `test_router_preserves_output_overrides` | M3 | Explicit schemas survive caller tool disable; `return_structured=False` survives analytical routing; visual modes force analysis only when tools are permitted |
| `test_router_streaming_public_entrypoint` | M3 | Exercise inherited public `PandasAgent.ask_stream()` with all routes: analytical tools execute, greetings send zero declarations, non-data routes omit data tools; first chunks are yielded before stream completion |
| `test_default_stream_preparation_is_noop` | M3 | Other bot classes and router-disabled PandasAgent preserve existing tool kwargs, chunks, output schemas, persistence, and budget behavior |

### Integration Tests
| Test | Description |
|---|---|
| `test_pandas_agent_concurrent_conversational_and_analytical_turns` | Runs a conversational greeting and an analytical DataFrame query concurrently on one `PandasAgent(dataset_router=True)` instance and verifies the greeting receives 0 tools while the analytical query executes `python_repl_pandas` + `dataset_fetch_dataset` cleanly |
| `test_pandas_agent_mixed_entrypoint_isolation` | Interleave `ask`, `ask_stream`, and router `invoke` calls, then run `NON_DATA_TOOLS`; use distinct tool names and execution spies to prove visibility, dispatch, and persistent registry isolation after success, cancellation, and early stream closure |
| `test_pandas_agent_deferred_tool_policy_denial` | Configure a real TOOL_CALL denial for `python_repl_pandas` and a DatasetManager tool; model tool requests on both agent entry points must not reach either callable |
| `test_agenttalk_router_session_tools` | Session clones/attached DatasetManagers resolve through deferred accessors, retain enforcement, and restore on success/error; neither analytical nor subsequent non-data requests persist the session REPL in ToolManager |

### Live Validation (manual, not a CI gate)
`PokemonFinance` (`agents/pokemon_finance.py`, `gemini-3.8-flash`) is the agent the 30–43s baseline was measured on. The file is gitignored and untracked, so the opt-in is a local edit only: after the implementation tasks pass, set `dataset_router = True` on it locally (no tracked file changes, never `git add -f`) and run the same prompts with the router off and on:

| Prompt | Expected route | Expected tool surface |
|---|---|---|
| The self-introduction greeting from §1 | `conversational` | 0 tool declarations, no `PandasAgentResponse` schema |
| A non-data question that needs a skill or episodic-memory lookup | `non_data_tools` | Skill / memory tools present; no `dataset_*`, REPL, Prophet or ToJson tools |
| An analytical P&L question against `pokemon_projections_exec_detail` | `data_analysis` | DatasetManager + REPL tools, `PandasAgentResponse` |

For each prompt and router setting, record the route, tool-declaration count, prompt tokens, TTFT and total latency in `artifacts/logs/feat-931-pokemon-finance-live.log`. The check makes billable Gemini calls and reads the agent's live data sources, so the operator runs it from the host. It never runs in CI or in a worker sandbox, and it is not part of the Validation Contract.

### Validation Contract

tests:
- packages/ai-parrot-client-google/tests/unit/test_google_client_fixes.py
- packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py
- packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py
- packages/ai-parrot/tests/tools/test_request_tool_enforcement.py
- packages/ai-parrot/tests/test_dataset_manager.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py
- packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py
markers: none

> New test files above are implementation deliverables, not existing tests. Provider responses must be mocked; ordinary validation requires no provider credentials or billable calls. Run the existing tool-enforcement and bot-streaming regression suites selected by the repository test selector alongside these targeted tests. Capture validation logs under `artifacts/logs/`.

### Test Data / Fixtures
```python
@pytest.fixture
def sample_sales_df():
    return pd.DataFrame({"period": ["2026-11", "2026-12"], "amount": [125000.0, 142500.0]})
```

---

## 5. Acceptance Criteria

- [ ] All unit tests in the Validation Contract pass (`pytest` with `PYTHONPATH` as needed)
- [ ] `ruff check` passes with zero errors on all modified files
- [ ] On `gemini-3.8-flash`, `PandasAgent.ask()` with tools uses the fast-path inline JSON route (no server-side `response_schema` in `combined_mode`) and non-tool structured calls use `response_mime_type="application/json"` + prompt schema
- [ ] `DatasetManager().get_tools()` exposes <= 21 tools by default (down from 34), excluding programmatic source-registration, deprecated, and internal helpers
- [ ] `PandasAgent(dataset_router=True).ask("Hi, my name is Jesus Lara, I'm testing this bot, is OK?")` sends 0 tool declarations and no `PandasAgentResponse` schema, without mutating `self.tool_manager`
- [ ] Request-only tools traverse the same manager enforcement, credential, observer, redaction/output, and result-envelope path as registered tools; configured denials prevent execution
- [ ] Concurrent and nested `ask()` / `ask_stream()` / `invoke()` calls do not leak request tools across tasks or clients, and restore scope on exceptions, cancellation, and early stream closure
- [ ] Router opt-in supports only clients advertising enforced overlays (Google initially); OpenAI/Anthropic and unsupported client overrides reject before LLM calls/registration, leaving the shared registry unchanged
- [ ] Analytical `PandasAgent.ask_stream()` retains DatasetManager/REPL access and incremental streaming; conversational/non-data routes match `ask()` tool visibility and normal streaming lifecycle behavior
- [ ] Structured Google `invoke(use_tools=True)` on both 3.7/3.8 Flash executes all requested tool rounds before structured parsing/recovery; no unexecuted function response is treated as final content
- [ ] Explicit `use_tools=False` skips the classifier and sends zero tools on both agent entry points, regardless of explicit schema, output mode, or potential fail-open route; explicit output contracts remain intact
- [ ] Router timeout, invalid decision, or ordinary error fails open to `DATA_ANALYSIS` only when tools were permitted; cancellation propagates
- [ ] AgentTalk session overrides never persist deferred data tools into the shared manager and retain session-appropriate data access and enforcement
- [ ] Documentation page `wiki/bots/pandas-agent-capabilities.md` updated and passes `parrot sdd techwiki check`
- [ ] With `dataset_router=False`, existing registration and streaming behavior remain intact except the documented global schema strategy, conversational schema exemption, and default-tool hygiene changes; `expose_admin_tools=True` restores the excluded admin surface
- [ ] Manual live check (§4 Live Validation) on `PokemonFinance` with a local, uncommitted `dataset_router = True`: each prompt reaches its expected route and tool surface, the greeting no longer shows the 27–40s TTFT stall, and the router-off/router-on evidence is saved to `artifacts/logs/feat-931-pokemon-finance-live.log`

---

## 6. Codebase Contract

### Verified Imports
```python
from contextvars import ContextVar  # stdlib
from parrot.bots.data import PandasAgent, PandasAgentResponse  # verified: packages/ai-parrot/src/parrot/bots/data.py:134,425
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/src/parrot/clients/base.py:219
from parrot.clients.google.client import GoogleGenAIClient  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:124
from parrot.clients.google.models import GoogleModel  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/models.py:11
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:668
```

### Existing Class Signatures
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
class GoogleGenAIClient(AbstractClient):
    _default_combined_call_prefixes: tuple[str, ...]  # line 152
    _default_reformat_model: str  # line 175
    _lightweight_model: str  # line 134
    def _apply_structured_output_schema(
        self,
        generation_config: Dict[str, Any],
        output_config: Optional[StructuredOutputConfig],
        *,
        model: Any = None,
    ) -> Optional[Dict[str, Any]]: ...  # line 1477
    def _build_tools(
        self,
        tool_type: str,
        filter_names: Optional[List[str]] = None,
        *,
        model: Any = None,
    ) -> Optional[List[types.Tool]]: ...  # line 1647
    async def ask(self, prompt: str, ..., tools: Optional[List[Dict[str, Any]]] = None, use_tools: Optional[bool] = None, **kwargs) -> AIMessage: ...  # line 3640
    async def invoke(self, prompt: str, ..., structured_output: ..., tools: ..., **kwargs) -> Any: ...  # line 6260

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):
    tool_prefix: str = "dataset"  # line 688
    exclude_tools = ("setup", "add_dataset", "list_available", "replay_datasources")  # line 692
    def __init__(self, df_prefix: str = "df", ..., **kwargs): ...  # line 723

# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):  # line 425
    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]: ...  # line 627
    @staticmethod
    def _client_uses_split_structured_with_tools(client: Any) -> bool: ...  # line 1247
    def _is_conversational_query(self, question: str) -> bool: ...  # line 1350
    async def ask(self, question: str, ..., return_structured: bool = True, use_tools: bool = True, **kwargs) -> AIMessage: ...  # line 1573
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `GoogleGenAIClient._uses_prompt_json_schema()` | `GoogleGenAIClient._apply_structured_output_schema()` | method call | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:1477` |
| Client-owned request mapping | Client dispatch, `_tool_param_names()`, Google declarations, ToolManager lookup | ContextVar scope plus explicit manager mapping | `clients/base.py:1704,1761`, Google `client.py:1725,2322`, `tools/manager.py:1814,1931` |
| `DatasetManager.exclude_tools` | `AbstractToolkit.get_tools()` | class attribute / instance override | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:692` |
| `PandasAgent._route_data_tools()` | `PandasAgent.ask()` | `await self._route_data_tools(...)` before `create_system_prompt()` | `packages/ai-parrot/src/parrot/bots/data.py:1758` |

### Does NOT Exist (Anti-Hallucination)
- ~~`PandasAgent._define_tools()`~~ — does not exist; the real method is `PandasAgent._get_default_tools()` (`data.py:627`).
- ~~`GoogleGenAIClient._request_tools_var`~~ — does not exist yet; today `self._request_tools` is a plain instance dict (`client.py:3756, 4665`).
- ~~`DatasetManager.expose_admin_tools`~~ — does not exist yet; introduced by Module 2.
- ~~`parrot.bots.data.DataToolRoute`~~ — does not exist yet; introduced by Module 3.

### Edit Sites (Blueprint Anchors)
Original anchors: `d973448564`; review additions checked against `2f7dbacb42`. Historical line numbers below are navigation hints; verify named symbols before implementation.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `_default_combined_call_prefixes: tuple[str, ...] = (` | `client.py:152` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `def _apply_structured_output_schema(` | `client.py:1477` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `def _build_tools(` | `client.py:1647` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `# Indexed by tool name; request-scoped tools win on collisions.\n        self._request_tools = {getattr(t, "name", None): t for t in (tools or []) if getattr(t, "name", None)}` | `client.py:3755-3756` (also `client.py:4665` in `ask_stream`) | 2 (1 per method) |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `request_tools = getattr(self, "_request_tools", None) or {}` | `base.py:1779` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `exclude_tools = ("setup", "add_dataset", "list_available", "replay_datasources")` | `tool.py:692` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `class PandasAgent(IntentRouterMixin, BasicAgent):` | `data.py:425` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:` | `data.py:627` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `def _client_uses_split_structured_with_tools(client: Any) -> bool:` | `data.py:1247` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `def _is_conversational_query(self, question: str) -> bool:` | `data.py:1350` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `async def ask(` | `data.py:1573` | 1 |
| `packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `async def execute_tool(` / `async def _execute_tool_impl(` | manager.py:1814,1875 | 1 each |
| `packages/ai-parrot/src/parrot/clients/base.py` | MODIFY | `async def _execute_tool(` / `def _tool_param_names(` | base.py:1704,1761 | 1 each |
| `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | MODIFY | `async def invoke(` / `async def _execute_tool(` | client.py:6311,2322 | 1 each |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `async def ask_stream(` | base.py:2141 | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `agent.tool_manager._tools[session_pandas_tool.name] = session_pandas_tool` | agent.py:1956, with restoration at 2170 | 1 |
| `packages/ai-parrot-client-google/tests/unit/test_google_request_tools.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/tools/test_request_tool_enforcement.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py` | CREATE | — | — | — |
| `wiki/bots/pandas-agent-capabilities.md` | MODIFY | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Async-first throughout; never block the event loop.
- Use `self._llm.invoke()` for the lightweight router call (never call provider SDKs directly).
- Use `ContextVar` with `try / finally: var.reset(token)` for per-request tool isolation.
- Follow `black` (line-length 120) and `ruff check` conventions.
- Check `AgentTalk` session isolation (`packages/ai-parrot-server/src/parrot/handlers/agent.py:1949-1959,2169-2170`): when `dataset_router=True`, ensure `agent._get_python_pandas_tool()` still locates the held `PythonPandasTool` even though it is not registered in `self.tool_manager`, and that `attach_dm()` updates the live `DatasetManager` whose tools `_collect_deferred_data_tools()` reads per call.

### Known Risks / Gotchas
- **Router false negatives (withholding tools on an analytical follow-up)**: Short follow-up questions like *"and by month?"* or *"show me top 5"* can look non-analytical out of context. Mitigate by: (a) passing the last 1–2 turn snippets from `rendered_history` to the Tier 1 router prompt, (b) keeping Tier 0 regex strictly for greetings/introductions/meta capability phrases that contain no analytical terms, and (c) failing open to `DATA_ANALYSIS` on any ambiguity, error, or timeout.
- **Google upstream fix**: If Google later fixes the `response_schema` TTFT regression on `gemini-3.8-flash`, operators can immediately re-enable combined mode via `combined_call_prefixes` / `prompt_schema_prefixes` kwargs without a code change.
- **Session-isolated REPL**: the existing handler inserts session clones into `tool_manager._tools` and restores the original there. M3 must use scoped deferred accessors instead when routing is enabled; otherwise non-data turns regain the REPL. Lookup prefers the request-scoped session override, then the deferred default. Restore scope on every exit; preserve the old path only for router-disabled agents.

### External Dependencies
None (uses existing `pydantic`, `google-genai`, and `parrot` primitives).

---

## Decisions

```yaml
schema_version: 1
document_id: pandas-agent-latency-and-dataset-router
entries:
  - id: google-38-flash-split-and-prompt-schema
    statement: Gemini 3.7 Flash and 3.8 Flash MUST NOT send server-side constrained response_schema by default (neither in combined_mode with tools nor in single-call structured mode); they MUST use inline fast-path JSON with two-phase fallback or JSON-mode prompt schema instead. Split invoke MUST execute and return tool results before structured parsing or recovery.
    relation: constrains
    about:
      - clients
    targets:
      - file:packages/ai-parrot-client-google/src/parrot/clients/google/client.py
    contradicts: []
    supersedes: []
    rationale: Live telemetry confirmed 27-40s TTFT stalls on gemini-3.7-flash and gemini-3.8-flash whenever server-side response_schema is supplied (even with 36 prompt tokens and 0 tools), compared to 2.1-3.1s without response_schema.
    rejected_alternatives:
      - Keep combined_mode enabled for gemini-3.8-flash and only widen greeting regex (leaves all real analytical turns at 30-40s TTFT).
  - id: dataset-manager-hide-admin-tools-by-default
    statement: DatasetManager MUST exclude programmatic source-registration, storage-creation, deprecated, and internal Python-only methods from LLM tool generation by default, requiring explicit opt-in via expose_admin_tools=True.
    relation: constrains
    about:
      - tools
    targets:
      - file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
    contradicts: []
    supersedes: []
    rationale: Exposing 34 dataset_* tools adds ~12.8k prompt tokens per turn and invites invalid LLM calls to admin/Python-only methods like get_active_dataframes_lazy and add_airtable_source.
    rejected_alternatives:
      - Keep all 34 tools exposed and rely solely on lazy_loading=True (adds an extra search_tools round-trip on every analytical query).
  - id: pandas-agent-opt-in-dataset-router
    statement: PandasAgent MUST keep dataset_router=False by default; opt-in requires enforced request-tool support (Google initially), identical ask/ask_stream routing, and authoritative caller use_tools=False. Allowed data tools use client-owned ContextVar isolation and ToolManager enforcement without persistent registration.
    relation: requires
    about:
      - bots
    targets:
      - file:packages/ai-parrot/src/parrot/bots/data.py
      - file:packages/ai-parrot/src/parrot/bots/base.py
      - file:packages/ai-parrot/src/parrot/clients/base.py
      - file:packages/ai-parrot/src/parrot/tools/manager.py
      - file:packages/ai-parrot-server/src/parrot/handlers/agent.py
    contradicts: []
    supersedes: []
    rationale: Preserves caller control and enforcement while allowing supported agents to omit data tools on conversational and non-data turns, including streaming and concurrent requests.
    rejected_alternatives:
      - Temporarily add/remove DatasetManager tools on self.tool_manager per ask() call (unsafe under concurrent asyncio requests on a shared agent instance).
```

## Consequences

<!-- decision-audit: input_digest=sha256:61e2736382c646df374a60f8a7f12979b36803a6e82b2735fd7b45823c61d980 evaluation_digest=sha256:a3911849aa67991d856f088b1caaf521c8ae5f6ec26794231c703a307fa69a0c rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
- Unmapped tags: dataset-manager, google-client, latency, pandas-agent, routing
- Targets resolved: 7/7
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 7,
    "targets_total": 7,
    "unmapped_tags": [
      "dataset-manager",
      "google-client",
      "latency",
      "pandas-agent",
      "routing"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:a3911849aa67991d856f088b1caaf521c8ae5f6ec26794231c703a307fa69a0c",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:61e2736382c646df374a60f8a7f12979b36803a6e82b2735fd7b45823c61d980",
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
    "structural_revision": "sha256:ec735ec7172148bf75b95750ac262beee259a0da8b1e54b1389808dc95ea4344",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Should `PokemonFinance` (`agents/pokemon_finance.py`) opt in to `dataset_router = True` immediately as part of this feature, or in a follow-up agent-config PR? — *Owner: Jesus Lara*. **Resolved 2026-12-01: in this feature, as a manual live check only.** The file is gitignored and untracked, so no PR ships the opt-in. It is set locally after implementation, and before/after evidence is recorded per §4 Live Validation and the last §5 criterion.
- [x] `NON_DATA_TOOLS` withholds REPL alongside DatasetManager/Prophet/ToJson; analytical requests retain them. This is required for route isolation.

---

## 9. Design Research Cross-Check

The independent read-only review confirmed enforcement bypass, provider registration leakage, and streaming loss; all three findings were verified against source. The primary review additionally confirmed split-invoke execution loss and caller-disable override. This revision addresses all five in the design; runtime fixes and regression evidence remain implementation deliverables.

| Finding | Ledger issue | Required correction | Validation |
|---|---|---|---|
| Enforcement bypass | `cd8434a8bd04` | M1 manager-enforced request lookup | Enforcement parity and agent denial tests |
| Provider isolation | `338233bd0d18` | M1 capability + M3 unsupported-client rejection | Provider/client-override rejection before calls or registration |
| Split invoke | `be9c556fc62f` | M1 tool loop before parsing/recovery | Multiple rounds, denials, exhaustion, and no replay |
| Streaming data tools | `cafeee9e16aa` | M3 shared preparation and inherited streaming hook | Public streaming, cancellation, and mixed-entrypoint tests |
| Caller tool disable | `38db8436fa6f` | M3 precedence before classification | Both entry points, schemas, modes, and skipped classifier |

Ledger issues remain open until runtime implementation and verification; editing the spec is not proof of an implemented fix.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/pandas-agent-capabilities.md` — update: document `dataset_router` / `dataset_router_model` / `dataset_router_timeout`, Google-only initial router support, streaming parity, authoritative caller tool disable, enforced overlays, the trimmed DatasetManager surface and migration opt-in, and Gemini schema/invoke behavior.
- **API modules**:
  - `parrot.bots.data`
  - `parrot.clients.google.client`
  - `parrot.tools.dataset_manager.tool`
  - `parrot.tools.manager`
  - `parrot.clients.base`
  - `parrot.bots.base`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara | Initial draft from live PandasAgent / gemini-3.8-flash latency investigation |
| 0.2 | 2026-12-01 | Codex | Address all five review findings; specify enforced overlays, provider gating, streaming/session integration, split invoke execution, caller precedence, and regression coverage |
| 0.3 | 2026-12-01 | Claude Code | Resolve §8 PokemonFinance question (owner decision): local opt-in as a manual live check; add §4 Live Validation, a §5 criterion and a Non-Goal |
