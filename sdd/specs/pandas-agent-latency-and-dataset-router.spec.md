---
type: feature
base_branch: dev
projects:
  - ai-parrot
  - ai-parrot-client-google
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
---

# Feature Specification: PandasAgent Latency Reduction & Optional DatasetManager Router

**Feature ID**: FEAT-TBD *(pending `parrot sdd ids reserve` once unrelated UI working-tree edits are clean)*
**Date**: 2026-12-01
**Author**: Jesus Lara
**Status**: draft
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
- **G3 (Optional LLM-based DatasetManager router in `PandasAgent.ask()`)**: Add an opt-in, concurrency-safe pre-LLM router (`dataset_router: bool = False` on `PandasAgent`) with a two-tier decision pipeline:
  - **Tier 0 (0ms heuristic)**: Expanded `_is_conversational_query()` catches greetings, self-introductions, and meta/capability questions immediately with zero LLM overhead.
  - **Tier 1 (Lightweight LLM classifier)**: Calls a fast lightweight model (e.g., `gemini-3.1-flash-lite` via `self._llm.invoke()`, `max_tokens=64`, tight timeout, fail-open) to decide whether the turn requires:
    - `data_analysis`: inject `DatasetManager` + pandas/prophet/to_json tools via per-call `tools=[...]` overlay (never mutating shared `ToolManager`) and keep `PandasAgentResponse`.
    - `non_data_tools`: omit `DatasetManager`/data tools, keep lightweight persistent non-data tools (e.g., skills, glossary, episodic memory), skip forced `PandasAgentResponse` unless caller explicitly requested `structured_output`.
    - `conversational`: pass `use_tools=False` (0 tool declarations sent), skip forced `PandasAgentResponse`, and keep a compact dataset catalog summary so *"what datasets do you have?"* is still answered accurately.
- **G4 (Concurrency-safe per-request tool overlay)**: Migrate `self._request_tools` in `AbstractClient` / `GoogleGenAIClient` to a `ContextVar` (or preserve per-task isolation) so concurrent `ask()` calls on a shared `PandasAgent` (one conversational, one analytical) never leak or clobber each other's request-scoped tools.

### Non-Goals (explicitly out of scope)
- Fixing the Closed Tool Manifest `str(t)` bug at `client.py:3959` (handled immediately as an independent bugfix).
- Changing `PandasAgent` behavior when `dataset_router=False` (the default stays `False` for full backward compatibility).
- Removing any Python method from `DatasetManager` — excluded methods remain fully callable from Python code (`await dm.add_table_source(...)`, etc.).
- Modifying `IntentRouterMixin` or FEAT-224 embedding-based `OutputMode` routing (the new `DatasetManager` router composes cleanly alongside it).
- Removing `combined_call_prefixes` configurability introduced by FEAT-193.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fc121731347fddff80584a58a1743bf94938bd94a7421f6ee437cd6ac5d4ffe6 evaluation_digest=sha256:3a6eb723a95bea2f635bd76ac511b33593f14a0de2604d9dced3333ee31331e0 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
This feature introduces three orthogonal, composable latency improvements:

1. **Google Client Schema-Strategy Gate (`packages/ai-parrot-client-google`)**:
   - Separates two independent capabilities on `GoogleGenAIClient`:
     1. `_combined_call_prefixes`: models that send `tools` + `response_schema` in one call. Removing `"gemini-3.8-flash"` and `"gemini-3.7-flash"` restores the fast-path inline JSON flow (`PandasAgent._build_fast_path_json_addendum` → `GoogleGenAIClient` fast-path parser → `_reformat_to_structured` recovery).
     2. `_prompt_schema_prefixes` (default `("gemini-3.8-flash", "gemini-3.7-flash")`, overridable via constructor kwarg `prompt_schema_prefixes`): models where even no-tool `response_schema` exhibits high TTFT latency. For these models, `_apply_structured_output_schema()` sets `response_mime_type="application/json"` without setting `response_schema` and returns a compact schema prompt addendum to append to `system_instruction` (or `format_prompt`), relying on `_parse_structured_output()` to validate against the Pydantic model.
   - Updates `PandasAgent._client_uses_split_structured_with_tools(client)` to check whether the resolved model actually runs in split mode (i.e. `not client._supports_combined_tools_and_schema(model, client._combined_call_prefixes)`), so the inline JSON addendum is appended only when the client uses split mode.

2. **DatasetManager Default Tool Hygiene (`packages/ai-parrot`)**:
   - Expands `DatasetManager.exclude_tools` to exclude programmatic registration, storage creation, deprecated, and internal Python-only methods from `get_tools()`.
   - Adds an opt-in `expose_admin_tools: bool = False` constructor flag (or caller-passed `exclude_tools` override via `AbstractToolkit`) for rare agents that explicitly want the LLM to register external sources dynamically.

3. **Optional Pre-LLM DatasetManager Router (`packages/ai-parrot`)**:
   - When `PandasAgent(..., dataset_router=True)` is configured:
     - `_get_default_tools()` registers non-data tools normally in `self.tool_manager`, while storing the data-analysis tool group (`PythonPandasTool`, `ProphetForecastTool`, `ToJsonTool`, and `DatasetManager` tools) separately (not in persistent `self.tool_manager`).
     - In `PandasAgent.ask()`, before system prompt construction and `client.ask()`, `_route_data_tools(question, rendered_history)` classifies the turn into `DataToolRoute` (`CONVERSATIONAL`, `NON_DATA_TOOLS`, or `DATA_ANALYSIS`) via Tier 0 regex + Tier 1 lightweight LLM call (fail-open to `DATA_ANALYSIS` on any timeout/error).
     - When `DATA_ANALYSIS` is chosen, the agent resolves fresh `DatasetManager` tools + pandas/prophet/to_json tools and passes them per-call via `llm_kwargs["tools"] = data_tools`, which `GoogleGenAIClient` / `AbstractClient` binds in a task-local `ContextVar` (`_request_tools_var`) for concurrency safety.
     - When `CONVERSATIONAL` is chosen, `use_tools=False` and `return_structured=False` (unless caller passed explicit `structured_output`), skipping all 51 tool schemas and `PandasAgentResponse`.

### Component Diagram
```
User Question ──► PandasAgent.ask()
                      │
                      ├── dataset_router=False ──► Existing path (trimmed DatasetManager tools)
                      │
                      └── dataset_router=True
                              │
                              ▼
                  _route_data_tools(question, history)
                      │
                      ├── Tier 0: _is_conversational_query() ──► CONVERSATIONAL (0ms)
                      │
                      └── Tier 1: lightweight LLM invoke() (~300ms, fail-open)
                              │
                              ├── CONVERSATIONAL  ──► use_tools=False, return_structured=False (0 tools)
                              ├── NON_DATA_TOOLS  ──► persistent non-data tools only (skills/glossary/memory)
                              └── DATA_ANALYSIS   ──► inject DatasetManager + REPL tools via ContextVar
                                                      request-scoped tools=[...]
                                                              │
                                                              ▼
                                              GoogleGenAIClient.ask()
                                                ├── 3.7/3.8-flash: tools + inline JSON fast-path (~3s)
                                                │     └── parse fail? ──► _reformat_to_structured(3.6-flash)
                                                └── 3.6/4.x/Pro: combined_mode (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GoogleGenAIClient` (`packages/ai-parrot-client-google/src/parrot/clients/google/client.py`) | modifies | Updates `_default_combined_call_prefixes`, `_default_reformat_model`, adds `_default_prompt_schema_prefixes` & `ContextVar`-backed `_request_tools` |
| `AbstractClient` (`packages/ai-parrot/src/parrot/clients/base.py`) | modifies | Reads task-local `_request_tools_var` alongside `self._request_tools` fallback in `_execute_tool()` |
| `DatasetManager` (`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`) | modifies | Expands `exclude_tools` tuple to hide programmatic/internal/deprecated methods |
| `PandasAgent` (`packages/ai-parrot/src/parrot/bots/data.py`) | modifies | Adds `dataset_router`, `dataset_router_model`, `dataset_router_timeout` params, `_route_data_tools()`, expands `_GREETING_PATTERNS`, refines `_client_uses_split_structured_with_tools()` |
| `IntentRouterMixin` (`packages/ai-parrot/src/parrot/bots/mixins/intent_router.py`) | coexists | Runs output-mode routing independently; if output-mode router resolves `STRUCTURED_CHART`/`TABLE`/`MAP`, forces `DATA_ANALYSIS` without needing Tier 1 LLM call |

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
| M1: Google Client Schema-Strategy Gate & Request-Tools ContextVar | yes | `_default_combined_call_prefixes`, `_default_prompt_schema_prefixes`, `_default_reformat_model`, `_uses_prompt_json_schema()`, `_apply_structured_output_schema()`, `_request_tools_var` ContextVar | — |
| M2: DatasetManager Default Tool Hygiene | yes | Expanded `DatasetManager.exclude_tools` tuple + optional `expose_admin_tools: bool = False` kwarg | — |
| M3: PandasAgent Optional DatasetManager Router & Conversational Expansion | yes | `DataToolRoute`, `DataRouteDecision`, `dataset_router`/`dataset_router_model`/`dataset_router_timeout` init kwargs, `_route_data_tools()`, `_is_conversational_query()`, per-call `tools=[...]` overlay | — |
| M4: Documentation Update | yes | Update `wiki/bots/pandas-agent-capabilities.md` with DatasetManager router config and Gemini 3.7/3.8 schema strategy notes | — |

### Module 1: Google Client Schema-Strategy Gate & Request-Tools ContextVar
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (and `packages/ai-parrot/src/parrot/clients/base.py` for `_request_tools_var` lookup in `_execute_tool`)
- **Responsibility**:
  - Remove `"gemini-3.8-flash"` and `"gemini-3.7-flash"` from `_default_combined_call_prefixes` so tool-using requests take the fast-path inline JSON flow instead of the 30s constrained-decoding path.
  - Add `_default_prompt_schema_prefixes = ("gemini-3.8-flash", "gemini-3.7-flash")` and constructor kwarg `prompt_schema_prefixes`. When `_uses_prompt_json_schema(model, self._prompt_schema_prefixes)` is True on a non-tool structured call (`ask(use_tools=False)` or `invoke()`), `_apply_structured_output_schema()` sets `response_mime_type="application/json"` without setting `response_schema`, and callers append a compact JSON schema instruction to `system_instruction`.
  - Update `_default_reformat_model` from `GoogleModel.GEMINI_3_5_FLASH.value` to `GoogleModel.GEMINI_3_6_FLASH.value` (verified 1.93s with `PandasAgentResponse`, non-deprecated).
  - Back request-scoped tools with a `ContextVar[Optional[Dict[str, Any]]]` (`_request_tools_var` in `parrot/clients/base.py`, read in `AbstractClient._execute_tool()` and `GoogleGenAIClient._build_tools()` / `_execute_tool()`) reset in `finally` blocks so concurrent `ask()` calls are isolated.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/clients/base.py  (modifies base.py:1779)
  _request_tools_var: ContextVar[Optional[Dict[str, Any]]] = ContextVar("_request_tools_var", default=None)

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

### Module 3: PandasAgent Optional DatasetManager Router & Conversational Expansion
- **Path**: `packages/ai-parrot/src/parrot/bots/data.py`
- **Responsibility**:
  - Add `DataToolRoute` enum and `DataRouteDecision` Pydantic model.
  - Add opt-in constructor arguments `dataset_router: bool = False`, `dataset_router_model: Optional[str] = None`, `dataset_router_timeout: float = 3.0` to `PandasAgent.__init__()` (plus class-attribute defaults so subclasses like `PokemonFinance` can declare `dataset_router: bool = True` declaratively).
  - Expand `_GREETING_PATTERNS` / `_CONVERSATIONAL_PATTERNS` to cover conversational introductions (e.g., *"Hi, my name is …"*, *"Hello, I'm testing …"*) when no analytical/data keywords are present.
  - Update `_get_default_tools()` so when `self._dataset_router_enabled` is True, the data-analysis tool bundle (`PythonPandasTool`, `ProphetForecastTool`, `ToJsonTool`, and `DatasetManager` tools) is held in `self._deferred_data_tools` instead of being registered into persistent `self.tool_manager`, while still keeping `self._get_python_pandas_tool()` and `_sync_dataframes_from_dm()` working against the held `PythonPandasTool` / `ProphetForecastTool` instances.
  - Implement `async def _route_data_tools(...) -> DataRouteDecision`:
    - Short-circuits to `DATA_ANALYSIS` if caller passed explicit `structured_output` or output-mode routing resolved a visual/tabular mode (`STRUCTURED_CHART`, `STRUCTURED_MAP`, `TABLE`, `A2UI`).
    - Tier 0: if `_is_conversational_query(question)` is True → returns `DataToolRoute.CONVERSATIONAL` (0ms).
    - Tier 1: calls `self._llm.invoke()` with `dataset_router_model` (fallback `getattr(self._llm, "_lightweight_model", None)`), `max_tokens=64`, `temperature=0.0`, `use_tools=False`, wrapped in `asyncio.wait_for(..., timeout=self._dataset_router_timeout)`. Fails open to `DataToolRoute.DATA_ANALYSIS` on any exception or timeout.
  - In `PandasAgent.ask()`:
    - On `CONVERSATIONAL`: sets `effective_use_tools = False`, `return_structured = False`, and passes a compact 1-line dataset catalog summary into the tool-less prompt so capability/dataset-inventory questions remain accurate.
    - On `NON_DATA_TOOLS`: keeps `effective_use_tools = True` without injecting `DatasetManager`/REPL tools, skips forced `PandasAgentResponse`.
    - On `DATA_ANALYSIS`: collects fresh `self._collect_deferred_data_tools()` (held REPL/Prophet/ToJson + live `self._dataset_manager.get_tools()`) and passes them as `llm_kwargs["tools"] = data_tools`.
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
      ) -> DataRouteDecision:
          """Classify whether this turn requires DatasetManager/REPL tools, non-data tools, or no tools."""

      @staticmethod
      def _client_uses_split_structured_with_tools(client: Any, model: Optional[str] = None) -> bool:
          """Return True when ``client`` splits tools + structured_output into two phases for ``model``."""
  ```

### Module 4: Documentation Update
- **Path**: `wiki/bots/pandas-agent-capabilities.md`
- **Responsibility**: Document `dataset_router`, `dataset_router_model`, `dataset_router_timeout`, the trimmed `DatasetManager` default tool list (`expose_admin_tools=True` opt-in), and the Gemini 3.7/3.8 Flash structured-output latency mitigation.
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

### Integration Tests
| Test | Description |
|---|---|
| `test_pandas_agent_concurrent_conversational_and_analytical_turns` | Runs a conversational greeting and an analytical DataFrame query concurrently on one `PandasAgent(dataset_router=True)` instance and verifies the greeting receives 0 tools while the analytical query executes `python_repl_pandas` + `dataset_fetch_dataset` cleanly |

### Validation Contract

tests:
- packages/ai-parrot-client-google/tests/unit/test_google_client_fixes.py
- packages/ai-parrot-client-google/tests/unit/test_google_schema_latency_gate.py
- packages/ai-parrot/tests/test_dataset_manager.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
markers: none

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
- [ ] Concurrent `ask()` calls on a shared `PandasAgent(dataset_router=True)` do not leak request-scoped tools across asyncio tasks
- [ ] Router timeout or error fails open to `DATA_ANALYSIS`
- [ ] Documentation page `wiki/bots/pandas-agent-capabilities.md` updated and passes `parrot sdd techwiki check`
- [ ] No breaking changes when `dataset_router=False` (default)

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
| `_request_tools_var` | `AbstractClient._execute_tool()` & `GoogleGenAIClient._build_tools()` | `ContextVar.get()/set()/reset()` | `packages/ai-parrot/src/parrot/clients/base.py:1779`, `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:1725` |
| `DatasetManager.exclude_tools` | `AbstractToolkit.get_tools()` | class attribute / instance override | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:692` |
| `PandasAgent._route_data_tools()` | `PandasAgent.ask()` | `await self._route_data_tools(...)` before `create_system_prompt()` | `packages/ai-parrot/src/parrot/bots/data.py:1758` |

### Does NOT Exist (Anti-Hallucination)
- ~~`PandasAgent._define_tools()`~~ — does not exist; the real method is `PandasAgent._get_default_tools()` (`data.py:627`).
- ~~`GoogleGenAIClient._request_tools_var`~~ — does not exist yet; today `self._request_tools` is a plain instance dict (`client.py:3756, 4665`).
- ~~`DatasetManager.expose_admin_tools`~~ — does not exist yet; introduced by Module 2.
- ~~`parrot.bots.data.DataToolRoute`~~ — does not exist yet; introduced by Module 3.

### Edit Sites (Blueprint Anchors)
Verified against: `d973448564`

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
| `wiki/bots/pandas-agent-capabilities.md` | MODIFY | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Async-first throughout; never block the event loop.
- Use `self._llm.invoke()` for the lightweight router call (never call provider SDKs directly).
- Use `ContextVar` with `try / finally: var.reset(token)` for per-request tool isolation.
- Follow `black` (line-length 120) and `ruff check` conventions.
- Check `AgentTalk` session isolation (`packages/ai-parrot-server/src/parrot/handlers/agent.py:2070-2092`): when `dataset_router=True`, ensure `agent._get_python_pandas_tool()` still locates the held `PythonPandasTool` even though it is not registered in `self.tool_manager`, and that `attach_dm()` updates the live `DatasetManager` whose tools `_collect_deferred_data_tools()` reads per call.

### Known Risks / Gotchas
- **Router false negatives (withholding tools on an analytical follow-up)**: Short follow-up questions like *"and by month?"* or *"show me top 5"* can look non-analytical out of context. Mitigate by: (a) passing the last 1–2 turn snippets from `rendered_history` to the Tier 1 router prompt, (b) keeping Tier 0 regex strictly for greetings/introductions/meta capability phrases that contain no analytical terms, and (c) failing open to `DATA_ANALYSIS` on any ambiguity, error, or timeout.
- **Google upstream fix**: If Google later fixes the `response_schema` TTFT regression on `gemini-3.8-flash`, operators can immediately re-enable combined mode via `combined_call_prefixes` / `prompt_schema_prefixes` kwargs without a code change.
- **Session-isolated `PythonPandasTool` in `AgentTalk`**: `AgentTalk` replaces `agent.tool_manager._tools[original_pandas_tool.name]` per session. When `dataset_router=True`, `_get_python_pandas_tool()` and `_collect_deferred_data_tools()` should honor any session-overridden `PythonPandasTool` in `self.tool_manager` first before falling back to the deferred instance.

### External Dependencies
None (uses existing `pydantic`, `google-genai`, and `parrot` primitives).

---

## Decisions

```yaml
schema_version: 1
document_id: pandas-agent-latency-and-dataset-router
entries:
  - id: google-38-flash-split-and-prompt-schema
    statement: Gemini 3.7 Flash and 3.8 Flash MUST NOT send server-side constrained response_schema by default (neither in combined_mode with tools nor in single-call structured mode); they MUST use inline fast-path JSON with two-phase fallback or JSON-mode prompt schema instead.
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
    statement: PandasAgent MUST keep dataset_router=False by default and, when enabled, inject DatasetManager and REPL tools per request via ContextVar-isolated request_tools without mutating self.tool_manager.
    relation: requires
    about:
      - bots
    targets:
      - file:packages/ai-parrot/src/parrot/bots/data.py
    contradicts: []
    supersedes: []
    rationale: Preserves full backward compatibility while allowing agents like PokemonFinance to skip 50+ tool definitions on greetings and meta questions safely under concurrent requests.
    rejected_alternatives:
      - Temporarily add/remove DatasetManager tools on self.tool_manager per ask() call (unsafe under concurrent asyncio requests on a shared agent instance).
```

## Consequences

<!-- decision-audit: input_digest=sha256:fc121731347fddff80584a58a1743bf94938bd94a7421f6ee437cd6ac5d4ffe6 evaluation_digest=sha256:3a6eb723a95bea2f635bd76ac511b33593f14a0de2604d9dced3333ee31331e0 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: dataset-manager, google-client, latency, pandas-agent, routing
- Targets resolved: 3/3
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
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "dataset-manager",
      "google-client",
      "latency",
      "pandas-agent",
      "routing"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:3a6eb723a95bea2f635bd76ac511b33593f14a0de2604d9dced3333ee31331e0",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:fc121731347fddff80584a58a1743bf94938bd94a7421f6ee437cd6ac5d4ffe6",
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
    "structural_revision": "sha256:981f04ecea72ab74e88129e992f54dcc2950891a7f42c28c44555934c13ff3f6",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] Should `PokemonFinance` (`agents/pokemon_finance.py`) opt in to `dataset_router = True` immediately as part of this feature, or in a follow-up agent-config PR? — *Owner: Jesus Lara*
- [ ] For `dataset_router=True` when `route == NON_DATA_TOOLS`, should `python_repl_pandas` stay withheld alongside `DatasetManager` tools (default in this spec), or stay always available? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Independent design opinion: Status: skipped (direct spec from live latency investigation; no prior brainstorm/proposal doc).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/bots/pandas-agent-capabilities.md` — update: document `dataset_router` / `dataset_router_model` / `dataset_router_timeout`, the trimmed `DatasetManager` default tool surface (`expose_admin_tools`), and the Gemini 3.7/3.8 Flash structured-output schema gate.
- **API modules**:
  - `parrot.bots.data`
  - `parrot.clients.google.client`
  - `parrot.tools.dataset_manager.tool`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara | Initial draft from live PandasAgent / gemini-3.8-flash latency investigation |
