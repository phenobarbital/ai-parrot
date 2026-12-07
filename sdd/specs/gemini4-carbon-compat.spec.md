---
type: feature
base_branch: dev
projects: [ai-parrot-client-google, ai-parrot]
tags: [clients, gemini-4, gemini-carbon, interactions-api, managed-agents, antigravity]
docs:
  policy: required
  pages:
    - wiki/clients/gemini4-client.md
  api_modules:
    - parrot.clients.google.gemini4
    - parrot.clients.google.gemini4_io
    - parrot.clients.google.models
---

# Feature Specification: Gemini 4 Native Client (`GeminiClient`) — Carbon, Neon & Hydrogen with Async Interactions API and Managed Agents

**Feature ID**: FEAT-937
**Date**: 2026-12-02
**Author**: Jesus Lara
**Status**: approved
**Target version**: 1.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

`GoogleGenAIClient` in `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` (~6,856 lines) carries multi-generation compatibility branching for Gemini 2.5, 3.x, Imagen, Veo, and legacy `generate_content` / `chats.create` workarounds (`thinking_budget`, OpenAPI schema cleaning, two-phase structured-output reformatting, and synchronous `interactions.create` inside `_deep_research_ask`). Meanwhile, the Gemini 4 generation (`gemini-4-carbon`, `gemini-4-neon`, `gemini-4-hydrogen`) introduces first-class workflows built on the **Gemini Interactions API** (`client.aio.interactions.create(...)` in `google-genai>=3.6.1`):

1. **Unified 1M-token context & long decodes**: automatic multi-hop continuation (`automatic_continuation=True`, resumable `ContinuationInterruptedError`) and server-managed background execution (`background=True`, `store=True`, `previous_interaction_id`).
2. **Rich native multimodal inputs**: text, images, audio, video, PDF, CSV, Microsoft Office (`.docx`, `.pptx`, `.xlsx`), and OpenDocument (`.odt`, `.ods`, `.odp`) documents via typed Interactions content blocks with per-item resolution control (`low`, `medium`, `high`, `ultra_high`).
3. **Managed Agents (Antigravity agents & remote sandboxes)**: server-hosted stateful agents (`agent="antigravity-preview-09-2026"`, `agent_config={"type": "antigravity", "model": ...}`) executing inside Google-hosted Linux sandboxes (`environment="remote"` or structured `Environment` with inline sources / persistent `environment_id`), backed by async environment and file operations (`client.aio.environments.*`).
4. **Clean Gemini 4 model hygiene**: strict Gemini 4 model validation covering only active models (`gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon`) and excluding deprecated `gemini-4-argon`; model-aware `thinking_level` (`low`/`medium`/`high` on Carbon; `low`/`medium`/`high`/`xhigh` on Neon and Hydrogen; rejecting `minimal` and never sending legacy `thinking_budget`); and native JSON Schema 2020-12 structured output (`response_format`) combined with tool calling in a single loop.

Extending `GoogleGenAIClient` with a dedicated, focused **`GeminiClient`** inside `packages/ai-parrot-client-google/src/parrot/clients/google/` keeps `GoogleGenAIClient` and its existing `GoogleClient` alias untouched while giving AI-Parrot bots, crews, and direct callers a native async Gemini 4 client built on `client.aio.interactions.*`.

### Goals
- **Goal 1**: Ship `GeminiClient(GoogleGenAIClient)` in `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py`, exported from `parrot.clients.google` and registered as the `gemini` entry point in `parrot.clients` (plus `GOOGLE_PROVIDER_KEYS`), accepting strictly active Gemini 4 models (`gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon`) via `Gemini4Model` and rejecting `gemini-4-argon` and pre-4.x models.
- **Goal 2**: Route `ask()`, `ask_stream()`, `invoke()`, and `resume()` natively through the async Interactions API (`client.aio.interactions.create`, `get`, `cancel`, `delete`) with zero synchronous/blocking SDK calls on the event loop, preserving `AbstractClient` memory-less history rendering (FEAT-524), per-call request-tool scoping (FEAT-931), `ToolManager` dispatch, `HumanInteractionInterrupt` / `resume()`, `OutputScrubber`, `GenerationBudget`, and accurate `CompletionUsage` mapping (`cache_read_tokens`, `reasoning_output_tokens`).
- **Goal 3**: Support Gemini 4 Carbon long decodes: SDK `automatic_continuation` (default `True`), structured handling of `ContinuationInterruptedError` (preserving `continuation_token`, `interaction_id`, and partial output), and server-managed background execution (`background=True`) paired with async `get_interaction()`, `wait_for_interaction()`, `cancel_interaction()`, and `delete_interaction()`.
- **Goal 4**: Support native Gemini 4 multimodal inputs (`files` and typed `MediaInput` items) for images, audio, video, PDF, CSV, Microsoft Office (`.docx`/`.xlsx`/`.pptx`), and OpenDocument (`.odt`/`.ods`/`.odp`), with optional per-item `resolution` (`low`/`medium`/`high`/`ultra_high`).
- **Goal 5**: Support Managed Agents (Google Antigravity agents and Deep Research agents) via `run_managed_agent()` / `stream_managed_agent()` and async sandbox environment operations (`create_environment`, `upload_environment_file`, `download_environment_file`, `list_environment_files`, `delete_environment`), maintaining multi-turn sandbox continuity via `previous_interaction_id` and `environment_id`.

### Non-Goals (explicitly out of scope)
- Supporting Gemini 2.5, Gemini 3.x, `gemini-4-argon`, Imagen, Veo, or Lyria in `GeminiClient` — callers needing those models continue using `GoogleGenAIClient` / `GeminiLiveClient`.
- Removing `GoogleModel.GEMINI_4_ARGON` from `GoogleModel` / `VertexAIModel` or rewriting existing `GoogleGenAIClient` defaults — handled independently to preserve backwards compatibility on `dev` without breaking existing `GoogleGenAIClient` tests.
- Replacing or breaking the existing `GoogleClient = GoogleGenAIClient` alias in `parrot/clients/google/__init__.py` or colliding with `parrot.interfaces.google.GoogleClient` (Google OAuth/Drive client).
- Modifying `parrot/clients/base.py` (`AbstractClient` stays unchanged).
- Implementing bidirectional WebSocket audio/video streaming (`aio.interactions.connect`) — live audio/video belongs to `GeminiLiveClient`.
- Deferred: `aio.triggers`, `aio.webhooks`, and `aio.decisions` client wrappers — no AI-Parrot workflow currently requires server-scheduled triggers, webhooks, or Decisions API endpoints; build when an orchestration flow specifies them.
- Deferred: `aio.agents.create`/`list`/`delete` server-side agent registry CRUD — inline `agent="antigravity-preview-09-2026"` + `agent_config` satisfies managed-agent invocation; add persistent agent CRUD when users author reusable remote agent definitions.
- Deferred: Vertex AI Interactions routing — Interactions API and Antigravity managed agents currently ship on the Gemini Developer API (`v1beta`); add Vertex routing when Google exposes Interactions/Managed Agents on Vertex endpoints.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:28ea60348eb0efbac5e9fc4710c5892ee29c573c5c4cb81c5f0e7f8ea0466086 evaluation_digest=sha256:24a3723b92880f61d36b0754b8e75bfba8a92b662c835922e085a8f934e97716 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`GeminiClient` subclasses `GoogleGenAIClient` inside `packages/ai-parrot-client-google/src/parrot/clients/google/` so it inherits credential loading (`GOOGLE_API_KEY`, `http_options={"api_version": "v1beta"}`), per-loop SDK lifecycle (`_ensure_client`, `get_client`, `close`), `ToolManager` and ContextVar request-tool binding (`bind_request_tools`, `reset_request_tools`, `_execute_tool`), schema preparation (`_prepare_tool_json_schema`, `_register_sanitized_name`), structured-output parsing (`_get_structured_config`, `_parse_structured_output`), `OutputScrubber`, and `GenerationBudget`.

Instead of calling `aio.chats.create` / `aio.models.generate_content`, `GeminiClient` delegates wire translation to a pure, stateless helper module (`gemini4_io.py`) and calls `client.aio.interactions.*` and `client.aio.environments.*` directly from `google-genai>=3.6.1`:

- **Model validation & thinking levels**: `_validate_gemini4_model()` restricts every call to `Gemini4Model` (`gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon`), raising `ValueError` for `gemini-4-argon` or any older/unknown model. Default model is `gemini-4-neon` (fast frontier default for interactive chat), `_lightweight_model` and `_fallback_model` are `gemini-4-hydrogen`, and `gemini-4-carbon` is first-class for deep reasoning and long decodes. `thinking_level` is validated per model (`low`/`medium`/`high`/`xhigh` for Neon & Hydrogen; `low`/`medium`/`high` for Carbon; `minimal` rejected; legacy `thinking_budget` and `temperature` are never sent).
- **Multi-round tool calling**: `ask()` and `ask_stream()` send user input + `history` + tool declarations (`type="function"`, plus optional built-in `google_search`, `code_execution`, `url_context`, `file_search`, `mcp_server`) to `await sdk.aio.interactions.create(...)`. When the response contains `FunctionCallStep` items (or `status == "requires_action"`), `GeminiClient` executes each tool via `self._execute_tool(...)` (honouring `HumanInteractionInterrupt` and `stop_tools`) and continues the loop by passing `previous_interaction_id=interaction.id` with a list of `FunctionResultStep` dicts (`{"type": "function_result", "call_id": ..., "name": ..., "result": ..., "is_error": ...}`). Usage is accumulated across rounds via `CompletionUsage.__add__`.
- **Streaming & multi-hop continuation**: `ask_stream()` uses the same producer-task + `asyncio.Queue(maxsize=1)` isolation pattern as `GoogleGenAIClient.ask_stream()` (isolating request-tool ContextVars). It iterates `async for event in stream:` over `AsyncStream[InteractionSSEEvent]`, dispatching `step.delta` (`text`, `thought_summary`), `step.start`/`step.stop`, `interaction.created`, `interaction.status_update`, `interaction.completed`, and `error`. Following the verified `google-genai 3.6.1` contract, an `interaction.completed` event with `status == "requires_continuation"` is treated as an intermediate hop, not terminal; only a final status (`completed`, `requires_action`, `incomplete`, `failed`, `cancelled`, `budget_exceeded`) closes the turn.
- **Long decodes & background mode**: `automatic_continuation` defaults to `True` on `ask()` and `ask_stream()`. If `google.genai.errors.ContinuationInterruptedError` is raised after partial progress, `GeminiClient` attaches `interaction_id`, `continuation_token`, `continuation_ids`, and partial text/usage metadata (or returns a resumable error/partial `AIMessage` per caller option `return_partial_on_interrupt=True`, default `False` which re-raises with structured logging). Passing `background=True` sets `store=True` and returns an `AIMessage` carrying `metadata["interaction_id"]` and `metadata["status"]` so callers can poll via `get_interaction()` / `wait_for_interaction()` or cancel via `cancel_interaction()`.
- **Multimodal inputs**: `build_interaction_input()` converts `files` (local `Path`/`str`) and explicit `media: Sequence[MediaInput]` into typed Interactions API content blocks (`TextContent`, `ImageContent`, `AudioContent`, `VideoContent`, `DocumentContent`) supporting PDF, CSV, Office (`.docx`, `.xlsx`, `.pptx`, `.doc`, `.xls`, `.ppt`, `.dotx`), OpenDocument (`.odt`, `.ods`, `.odp`), images, audio, and video, with base64 encoding for local bytes/files (validating path existence and size/MIME allowlist) or URI passthrough (`uri=`), plus optional `resolution`.
- **Managed Agents (Antigravity) & Environments**: `run_managed_agent()` and `stream_managed_agent()` call `await sdk.aio.interactions.create(agent=..., agent_config=..., environment=..., previous_interaction_id=..., ...)` with `AntigravityAgentConfig` (`{"type": "antigravity", "model": ..., "max_total_tokens": ...}`) or Deep Research configs, propagating `interaction_id` and `environment_id` in `AIMessage.metadata`. Five thin async wrappers expose `client.aio.environments.*` and `client.aio.environments.files.*` for managing persistent sandboxes and workspace files.

### Component Diagram
```
LLMFactory ("gemini:gemini-4-carbon") / Agent / AgentCrew
                        │
                        ▼
           GeminiClient (gemini4.py)
        ┌─── extends GoogleGenAIClient ───┐
        │ reuses: get_client/v1beta,      │
        │ ToolManager, bind_request_tools,│
        │ _execute_tool, OutputScrubber,  │
        │ GenerationBudget, schema utils  │
        └───────────────┬─────────────────┘
                        │ delegates pure wire I/O
                        ▼
           gemini4_io.py + models.py (Gemini4Model, ManagedAgent)
        ┌───────────────────┬──────────────────────┐
        ▼                   ▼                      ▼
  Input/Tool/Config    SSE & Output          Pydantic Models
  Builders             Extractors            (MediaInput,
  (multimodal,         (steps, Usage ->       EnvironmentConfig,
   thinking_level,      CompletionUsage,      ManagedAgentConfig,
   response_format)     requires_continuation) InteractionHandle)
                        │
                        ▼
         google-genai >= 3.6.1 Async SDK
     ┌──────────────────┴──────────────────┐
     ▼                                     ▼
sdk.aio.interactions.*             sdk.aio.environments.*
(create/get/cancel/delete,         (create/delete/files.upload/
 automatic_continuation,            files.download/files.list)
 background, Antigravity agents)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GoogleGenAIClient` (`parrot/clients/google/client.py:110`) | extends | Inherits credentials, `get_client()`, `_ensure_client()`, `close()`, `_execute_tool()`, `_prepare_tool_json_schema()`, `_register_sanitized_name()`, `OutputScrubber`, `GenerationBudget` |
| `AbstractClient` (`parrot/clients/base.py`) | indirect extends | Honours memory-less `history: Sequence[HistoryMessage]` (FEAT-524), `bind_request_tools` / `reset_request_tools` (FEAT-931), `ask` / `ask_stream` / `invoke` / `resume` return types (`AIMessage`, `InvokeResult`) |
| `LLMFactory` (`parrot/clients/factory.py:146`) | entry point | Discovers `gemini = "parrot.clients.google:GeminiClient"` via `importlib.metadata.entry_points(group="parrot.clients")`; `LLMFactory.list_models("gemini")` reads `GeminiClient.models` (`Gemini4Model`) |
| `GOOGLE_PROVIDER_KEYS` (`parrot/bots/flows/crew/credentials.py:24`) | config set | Adds `"gemini"` so `AgentCrew` and `resolve_component_llm` inject `CREW_GOOGLE_API_KEY` / `GOOGLE_API_KEY` automatically |
| `CompletionUsage` (`parrot/models/basic.py:48`) | uses | Populates `prompt_tokens`, `completion_tokens`, `total_tokens`, `cache_read_tokens`, `reasoning_output_tokens`, `extra_usage` |
| `MODEL_WINDOWS` (`parrot/memory/compaction/budget.py:60`) | uses (existing) | `"gemini-": 1_048_576` already covers all `gemini-4-*` models at 1M unified context with zero code change |
| `pricing/google.json` (`parrot/observability/cost/pricing/google.json:103-133`) | uses (existing) | Already contains pricing entries for `gemini-4-neon`, `gemini-4-hydrogen`, and `gemini-4-carbon` |

### Data Models
```python
class Gemini4Model(Enum):
    """Active Gemini 4.x model identifiers (Argon excluded)."""

    GEMINI_4_NEON = "gemini-4-neon"
    GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    GEMINI_4_CARBON = "gemini-4-carbon"


class ManagedAgent(Enum):
    """Google-hosted managed agent identifiers for the Interactions API."""

    ANTIGRAVITY = "antigravity-preview-09-2026"
    DEEP_RESEARCH = "deep-research-preview-04-2026"
    DEEP_RESEARCH_MAX = "deep-research-max-preview-04-2026"


class MediaInput(BaseModel):
    """Typed multimodal input item for Gemini 4 Interactions API."""

    path: Optional[Path] = None
    data: Optional[bytes] = None
    uri: Optional[str] = None
    mime_type: Optional[str] = None
    resolution: Optional[Literal["low", "medium", "high", "ultra_high"]] = None


class EnvironmentSource(BaseModel):
    """Inline file/instruction mounted into a remote sandbox environment."""

    type: Literal["inline"] = "inline"
    target: str
    content: str


class EnvironmentConfig(BaseModel):
    """Configuration for a remote Linux sandbox environment."""

    type: Literal["remote"] = "remote"
    environment_id: Optional[str] = None
    mode: Optional[Literal["on_demand", "self_hosted"]] = None
    sources: List[EnvironmentSource] = Field(default_factory=list)
    env: Optional[Dict[str, str]] = None
    network: Optional[Dict[str, Any]] = None
    system_instruction: Optional[str] = None


class ManagedAgentConfig(BaseModel):
    """Configuration for invoking a Google-hosted Managed Agent (e.g. Antigravity)."""

    agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY
    agent_type: Literal["antigravity", "deep-research", "dynamic"] = "antigravity"
    model: Optional[Union[str, Gemini4Model]] = None
    max_total_tokens: Optional[int] = None
    thinking_summaries: Optional[Literal["auto", "none"]] = None


class InteractionHandle(BaseModel):
    """Snapshot of a Gemini Interactions API resource (for background/resumable runs)."""

    id: str
    status: str
    model: Optional[str] = None
    agent: Optional[str] = None
    environment_id: Optional[str] = None
    previous_interaction_id: Optional[str] = None
    continuation_token: Optional[str] = None
    continuation_ids: List[str] = Field(default_factory=list)
    output_text: Optional[str] = None
    usage: Optional[CompletionUsage] = None
    errors: List[Dict[str, Any]] = Field(default_factory=list)
```

### New Public Interfaces
```python
from parrot.clients.google import (
    GeminiClient,
    Gemini4Model,
    ManagedAgent,
    MediaInput,
    EnvironmentSource,
    EnvironmentConfig,
    ManagedAgentConfig,
    InteractionHandle,
)

# Direct or factory construction:
client = GeminiClient(model=Gemini4Model.GEMINI_4_CARBON, thinking_level="high")
# or: LLMFactory.create("gemini:gemini-4-carbon")
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Gemini 4 Model & Agent Enums | R7 | `GoogleModel` / `VertexAIModel` pattern — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/models.py:11-98`. Nothing defines a Gemini-4-only or ManagedAgent enum: Does NOT Exist `parrot.clients.google.models.Gemini4Model` (query: `rg -n "class Gemini4Model" packages/`) and `antigravity-preview` (query: `rg -n "antigravity-preview" packages/`) | Goal 1, Goal 5, AC 1, AC 5 | 2 small `Enum` classes (`Gemini4Model`, `ManagedAgent`) appended to `models.py` | ~25 |
| M2: Interactions Wire I/O & Models | R7 | `HistoryMessage` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:62`; `CompletionUsage` / `ToolCall` — verified: `packages/ai-parrot/src/parrot/models/basic.py:23,48`; `google-genai>=3.6.1` (`pyproject.toml:39`); stdlib `base64`, `mimetypes`. Nothing translates AI-Parrot inputs/tools/SSE events to Interactions API wire payloads: Does NOT Exist `parrot.clients.google.gemini4_io.build_interaction_input` (query: `rg -n "def build_interaction_input" packages/`) | Goal 2, Goal 3, Goal 4, Goal 5, AC 2, AC 3, AC 4 | 5 Pydantic models + 5 pure translation/extraction functions in `gemini4_io.py` | ~220 |
| M3: `GeminiClient` Async Interactions & Managed Agents Client | R7 | `GoogleGenAIClient` (`get_client`, `_ensure_client`, `close`, `_execute_tool`, `_prepare_tool_json_schema`, `_register_sanitized_name`, `OutputScrubber`, `GenerationBudget`) — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110,851,886,1029,1105,1214,2370`; `AbstractClient` (`bind_request_tools`, `reset_request_tools`, `_current_request_tools`, `_get_structured_config`, `_parse_structured_output`, `_resolve_max_tokens`, `_resolve_invoke_model`, `_resolve_invoke_max_tokens`) — verified: `packages/ai-parrot/src/parrot/clients/base.py:1785,1790,1817,1974,2205,2266,2359,2768`; `google-genai>=3.6.1` (`pyproject.toml:39`). No Gemini-4-only Interactions/Managed-Agent client exists: Does NOT Exist `parrot.clients.google.GeminiClient` (query: `rg -n "class GeminiClient" packages/`), `run_managed_agent` (query: `rg -n "def run_managed_agent" packages/`), `aio.environments` (query: `rg -n "aio\.environments" packages/`) | Goal 1, Goal 2, Goal 3, Goal 4, Goal 5, AC 1–AC 7 | `GeminiClient(GoogleGenAIClient)` in `gemini4.py` | ~340 |
| M4: Package Exports, Entry Point & Crew Credentials Wiring | R6 | `parrot.clients.google.__all__` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:8-16`; `parrot.clients` entry points — verified: `packages/ai-parrot-client-google/pyproject.toml:47-50`; `GOOGLE_PROVIDER_KEYS` — verified: `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:24` | Goal 1, AC 1, AC 6 | 3 single-site MODIFY edits (`__init__.py`, `pyproject.toml`, `credentials.py`) | ~20 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 3 · deferred 3 · est. new LOC ~605

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Gemini 4 Model & Agent Enums | yes | Exact `Gemini4Model` and `ManagedAgent` enum members and `__all__` additions in `models.py` | — |
| M2: Interactions Wire I/O & Models | yes | Exact Pydantic schemas, MIME allowlist, per-model `thinking_level` matrix, tool dict builders, `Usage -> CompletionUsage` mapping, and v3.6.1 SSE event parser contract fixed in skeleton | — |
| M3: `GeminiClient` Async Interactions & Managed Agents Client | yes | Inherits `GoogleGenAIClient`; exact signatures for `ask`, `ask_stream`, `invoke`, `resume`, `get_interaction`, `wait_for_interaction`, `cancel_interaction`, `delete_interaction`, `run_managed_agent`, `stream_managed_agent`, and 5 async environment helpers fixed in skeleton | — |
| M4: Package Exports, Entry Point & Crew Credentials Wiring | yes | Exact 3 edit sites (`__init__.py`, `pyproject.toml`, `credentials.py`) preserving `GoogleClient = GoogleGenAIClient` | — |

### Module 1: Gemini 4 Model & Agent Enums
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/models.py`
- **Responsibility**: Define pure-data `Gemini4Model` (Neon, Hydrogen, Carbon only — excluding deprecated Argon) and `ManagedAgent` (`antigravity-preview-09-2026`, Deep Research agents) enums with no I/O or client imports.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/models.py  (modifies models.py:98)
  class Gemini4Model(Enum):
      """Active Gemini 4.x model catalogue (excludes deprecated gemini-4-argon)."""

      GEMINI_4_NEON = "gemini-4-neon"
      GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
      GEMINI_4_CARBON = "gemini-4-carbon"


  class ManagedAgent(Enum):
      """Google-hosted managed agent identifiers for the Interactions API."""

      ANTIGRAVITY = "antigravity-preview-09-2026"
      DEEP_RESEARCH = "deep-research-preview-04-2026"
      DEEP_RESEARCH_MAX = "deep-research-max-preview-04-2026"
  ```

### Module 2: Interactions Wire I/O & Models
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py`
- **Responsibility**: Pure, stateless Pydantic request/handle models and wire-format builders/parsers between AI-Parrot types and `google-genai>=3.6.1` Interactions API payloads (multimodal content blocks, model/thinking-level validation, tool declarations, structured output `response_format`, `Interaction` output/usage extraction, and v3.6.1 SSE event normalization).
- **Depends on**: Module 1 (`Gemini4Model`, `ManagedAgent`), `parrot.models.basic` (`CompletionUsage`, `ToolCall`), `parrot.memory.render` (`HistoryMessage`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py  (new)
  from pathlib import Path
  from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
  from pydantic import BaseModel, Field

  from ...memory.render import HistoryMessage  # verified: parrot/clients/google/client.py:62
  from ...models.basic import CompletionUsage, ToolCall  # verified: parrot/models/basic.py:23,48
  from .models import Gemini4Model, ManagedAgent  # Module 1

  GEMINI4_THINKING_LEVELS: Dict[str, Tuple[str, ...]]
  """Per-model allowed lowercase thinking levels:
  gemini-4-neon -> ('low', 'medium', 'high', 'xhigh'),
  gemini-4-hydrogen -> ('low', 'medium', 'high', 'xhigh'),
  gemini-4-carbon -> ('low', 'medium', 'high')."""

  SUPPORTED_DOCUMENT_MIME_TYPES: frozenset[str]
  """Allowlist of Gemini 4 native DocumentContent MIME types (PDF, CSV, Office, OpenDocument)."""


  class MediaInput(BaseModel):
      """Typed multimodal attachment for Gemini 4 Interactions API.

      Trust-boundary validation: exactly one of ``path``, ``data``, or ``uri`` must be
      provided; ``data`` requires ``mime_type``; ``uri`` must use ``https://``, ``http://``,
      ``gs://``, or ``files/`` scheme; raises ``ValueError`` otherwise.
      """

      path: Optional[Path] = None
      data: Optional[bytes] = None
      uri: Optional[str] = None
      mime_type: Optional[str] = None
      resolution: Optional[Literal["low", "medium", "high", "ultra_high"]] = None


  class EnvironmentSource(BaseModel):
      """Inline file mounted into a remote sandbox environment.

      Trust-boundary validation: rejects empty ``target`` or parent-traversal (``..``) paths.
      """

      type: Literal["inline"] = "inline"
      target: str
      content: str


  class EnvironmentConfig(BaseModel):
      """Remote sandbox environment specification for Interactions API."""

      type: Literal["remote"] = "remote"
      environment_id: Optional[str] = None
      mode: Optional[Literal["on_demand", "self_hosted"]] = None
      sources: List[EnvironmentSource] = Field(default_factory=list)
      env: Optional[Dict[str, str]] = None
      network: Optional[Dict[str, Any]] = None
      system_instruction: Optional[str] = None

      def to_wire_dict(self) -> Dict[str, Any]:
          """Serialize non-None fields to an Interactions API Environment dict."""


  class ManagedAgentConfig(BaseModel):
      """Managed agent invocation settings (Antigravity / Deep Research / dynamic)."""

      agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY
      agent_type: Literal["antigravity", "deep-research", "dynamic"] = "antigravity"
      model: Optional[Union[str, Gemini4Model]] = None
      max_total_tokens: Optional[int] = None
      thinking_summaries: Optional[Literal["auto", "none"]] = None

      def to_agent_config_dict(self) -> Dict[str, Any]:
          """Validate optional ``model`` against ``Gemini4Model`` and return ``agent_config`` dict."""


  class InteractionHandle(BaseModel):
      """Normalized snapshot of an Interactions API resource."""

      id: str
      status: str
      model: Optional[str] = None
      agent: Optional[str] = None
      environment_id: Optional[str] = None
      previous_interaction_id: Optional[str] = None
      continuation_token: Optional[str] = None
      continuation_ids: List[str] = Field(default_factory=list)
      output_text: Optional[str] = None
      usage: Optional[CompletionUsage] = None
      errors: List[Dict[str, Any]] = Field(default_factory=list)


  class ParsedSSEEvent(BaseModel):
      """Normalized record extracted from a v3.6.1 ``InteractionSSEEvent``."""

      event_type: str
      event_id: Optional[str] = None
      interaction_id: Optional[str] = None
      status: Optional[str] = None
      text_delta: Optional[str] = None
      thought_delta: Optional[str] = None
      function_calls: List[Dict[str, Any]] = Field(default_factory=list)
      usage: Optional[CompletionUsage] = None
      is_terminal: bool = False
      error_message: Optional[str] = None


  def validate_gemini4_model(model: Union[str, Gemini4Model, None], *, default: str) -> str:
      """Normalize and validate that ``model`` is an active ``Gemini4Model`` value.

      Rejects ``gemini-4-argon``, Gemini 2.5/3.x, and unrecognized names with ``ValueError``.
      """


  def build_generation_config(
      *,
      model: str,
      thinking_level: Optional[Union[str, Any]] = None,
      thinking_summaries: Optional[Literal["auto", "none"]] = None,
      max_tokens: Optional[int] = None,
      top_p: Optional[float] = None,
      stop_sequences: Optional[Sequence[str]] = None,
      seed: Optional[int] = None,
  ) -> Optional[Dict[str, Any]]:
      """Build an Interactions API ``generation_config`` dict for a Gemini 4 model.

      Validates ``thinking_level`` against ``GEMINI4_THINKING_LEVELS[model]`` (rejects
      ``minimal``, rejects ``xhigh`` on ``gemini-4-carbon`` with ``ValueError``), never
      emits legacy ``thinking_budget`` or ``temperature``, and returns ``None`` when empty.
      """


  def build_interaction_input(
      prompt: str,
      *,
      history: Optional[Sequence[HistoryMessage]] = None,
      files: Optional[Sequence[Union[str, Path]]] = None,
      media: Optional[Sequence[MediaInput]] = None,
  ) -> Union[str, List[Dict[str, Any]]]:
      """Build ``InteractionsInputParam`` from prompt, history, local files, and media items.

      Trust-boundary validation: verifies local file existence (raises ``FileNotFoundError``),
      classifies MIME types into ``image``/``audio``/``video``/``document`` content dicts
      (rejects unsupported MIME types with ``ValueError``), base64-encodes local bytes, and
      renders ``history`` as ``user_input`` / ``model_output`` steps ahead of the current turn.
      """


  def build_interaction_tools(
      tool_sources: Sequence[Any],
      *,
      sanitize_name: Callable[[str], str],
      prepare_schema: Callable[[Dict[str, Any]], Dict[str, Any]],
      google_search: bool = False,
      code_execution: bool = False,
      url_context: bool = False,
      file_search_store_names: Optional[Sequence[str]] = None,
      mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
  ) -> List[Dict[str, Any]]:
      """Convert AI-Parrot tools and native Gemini 4 built-in tools to Interactions tool dicts.

      Emits ``{"type": "function", "name": ..., "description": ..., "parameters": ...}``
      using native JSON Schema 2020-12 plus optional ``google_search``, ``code_execution``,
      ``url_context``, ``file_search``, and ``mcp_server`` entries.
      """


  def extract_interaction_usage(usage_obj: Any, *, total_time: Optional[float] = None) -> CompletionUsage:
      """Map ``interactions.Usage`` to ``CompletionUsage`` including cache and thought tokens."""


  def extract_interaction_outputs(
      interaction: Any,
  ) -> Tuple[str, Optional[str], List[Dict[str, Any]], List[Dict[str, Any]], CompletionUsage]:
      """Extract ``(text, reasoning, function_calls, media_outputs, usage)`` from an ``Interaction``.

      Reads ``steps`` (``model_output``, ``thought``, ``function_call``) with fallback to
      ``output_text`` / ``output_image`` / ``output_audio`` / ``output_video`` without raising
      on unknown step variants.
      """


  def interaction_to_handle(interaction: Any) -> InteractionHandle:
      """Convert a raw SDK ``Interaction`` into a validated ``InteractionHandle``."""


  def parse_sse_event(event: Any) -> ParsedSSEEvent:
      """Normalize a v3.6.1 ``InteractionSSEEvent`` into a ``ParsedSSEEvent``.

      Treats ``interaction.completed`` with ``status == 'requires_continuation'`` as non-terminal
      (``is_terminal=False``) so multi-hop ``automatic_continuation`` streams seamlessly.
      """
  ```

### Module 3: `GeminiClient` Async Interactions & Managed Agents Client
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py`
- **Responsibility**: Concrete Gemini-4-only client extending `GoogleGenAIClient` that routes `ask()`, `ask_stream()`, `invoke()`, and `resume()` through `client.aio.interactions.*`, provides background interaction lifecycle controls, Antigravity / Deep Research managed-agent execution, and remote sandbox environment file operations.
- **Depends on**: Module 1 (`Gemini4Model`, `ManagedAgent`), Module 2 (`gemini4_io`), `GoogleGenAIClient` (`parrot/clients/google/client.py:110`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py  (new)
  from pathlib import Path
  from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union

  from ...memory.render import HistoryMessage  # verified: parrot/clients/google/client.py:62
  from ...models import AIMessage, StructuredOutputConfig  # verified: parrot/clients/google/client.py:67-75
  from ...models.responses import InvokeResult  # verified: parrot/clients/google/client.py:76
  from .client import GoogleGenAIClient  # verified: parrot/clients/google/client.py:110
  from .gemini4_io import (
      EnvironmentConfig,
      InteractionHandle,
      ManagedAgentConfig,
      MediaInput,
  )
  from .models import Gemini4Model, ManagedAgent


  class GeminiClient(GoogleGenAIClient):  # GoogleGenAIClient verified: parrot/clients/google/client.py:110
      """Gemini 4 native async client built on the Google GenAI Interactions API.

      Strictly supports Gemini 4 models (``gemini-4-neon``, ``gemini-4-hydrogen``,
      ``gemini-4-carbon``; excludes deprecated ``gemini-4-argon`` and pre-4.x models),
      multimodal inputs (including PDF/Office/OpenDocument), long decodes with
      ``automatic_continuation`` / ``background`` execution, and Google Managed Agents
      (Antigravity agents + remote sandbox environments).
      """

      client_type: str = "gemini"
      client_name: str = "gemini"
      provider_keys: tuple[str, ...] = ("gemini",)
      models: type[Gemini4Model] = Gemini4Model
      _default_model: str = Gemini4Model.GEMINI_4_NEON.value
      _fallback_model: str = Gemini4Model.GEMINI_4_HYDROGEN.value
      _lightweight_model: str = Gemini4Model.GEMINI_4_HYDROGEN.value
      supports_enforced_request_tools: bool = True

      def __init__(
          self,
          model: Optional[Union[str, Gemini4Model]] = None,
          *,
          thinking_level: Optional[Union[str, Any]] = None,
          thinking_summaries: Optional[Literal["auto", "none"]] = None,
          automatic_continuation: bool = True,
          store: bool = True,
          **kwargs: Any,
      ) -> None:
          """Initialize a Gemini-4-only client.

          Validates ``model`` against ``Gemini4Model`` (raises ``ValueError`` for
          ``gemini-4-argon`` or non-4.x models) and delegates credential/SDK setup to
          ``GoogleGenAIClient.__init__``.
          """

      async def ask(
          self,
          prompt: str,
          model: Optional[Union[str, Gemini4Model]] = None,
          max_tokens: Optional[int] = None,
          temperature: Optional[float] = None,
          files: Optional[List[Union[str, Path]]] = None,
          media: Optional[Sequence[MediaInput]] = None,
          system_prompt: Optional[str] = None,
          structured_output: Union[type, StructuredOutputConfig, None] = None,
          history: Optional[Sequence[HistoryMessage]] = None,
          tools: Optional[List[Dict[str, Any]]] = None,
          use_tools: Optional[bool] = None,
          use_thinking: Optional[bool] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          previous_interaction_id: Optional[str] = None,
          environment: Optional[Union[str, EnvironmentConfig]] = None,
          background: bool = False,
          store: Optional[bool] = None,
          automatic_continuation: Optional[bool] = None,
          return_partial_on_interrupt: bool = False,
          google_search: bool = False,
          code_execution: bool = False,
          url_context: bool = False,
          file_search_store_names: Optional[List[str]] = None,
          mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
          max_iterations: int = 15,
          stop_tools: Optional[set] = None,
          timeout: Optional[float] = None,
          **kwargs: Any,
      ) -> AIMessage:
          """Send a prompt via ``client.aio.interactions.create`` and return an ``AIMessage``.

          Enforces Gemini 4 model validation, request-tool ContextVar scoping
          (``bind_request_tools``/``reset_request_tools``), multi-round tool dispatch
          via ``previous_interaction_id`` + ``FunctionResultStep``, ``HumanInteractionInterrupt``
          suspension state (carrying ``interaction_id`` + ``tool_call_id``), native JSON Schema
          ``response_format``, ``OutputScrubber`` redaction, and ``GenerationBudget`` checks.
          On ``ContinuationInterruptedError``: returns partial ``AIMessage`` with
          ``metadata['continuation_token']`` when ``return_partial_on_interrupt=True``, else
          logs and re-raises with resumability metadata intact.
          """

      async def ask_stream(
          self,
          prompt: str,
          model: Optional[Union[str, Gemini4Model]] = None,
          max_tokens: Optional[int] = None,
          temperature: Optional[float] = None,
          files: Optional[List[Union[str, Path]]] = None,
          media: Optional[Sequence[MediaInput]] = None,
          system_prompt: Optional[str] = None,
          structured_output: Union[type, StructuredOutputConfig, None] = None,
          history: Optional[Sequence[HistoryMessage]] = None,
          tools: Optional[List[Dict[str, Any]]] = None,
          use_tools: Optional[bool] = None,
          use_thinking: Optional[bool] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          previous_interaction_id: Optional[str] = None,
          environment: Optional[Union[str, EnvironmentConfig]] = None,
          store: Optional[bool] = None,
          automatic_continuation: Optional[bool] = None,
          google_search: bool = False,
          code_execution: bool = False,
          url_context: bool = False,
          file_search_store_names: Optional[List[str]] = None,
          mcp_servers: Optional[Sequence[Dict[str, Any]]] = None,
          max_iterations: int = 15,
          timeout: Optional[float] = None,
          **kwargs: Any,
      ) -> AsyncIterator[Union[str, AIMessage]]:
          """Stream text deltas via ``client.aio.interactions.create(stream=True)``.

          Uses a producer-task + bounded ``asyncio.Queue`` to isolate request-tool ContextVars,
          transparently bridges multi-hop ``requires_continuation`` events and multi-round
          tool calls, applies ``OutputScrubber``, and yields a single terminal ``AIMessage``.
          """

      async def invoke(
          self,
          prompt: str,
          *,
          output_type: Optional[type] = None,
          structured_output: Optional[StructuredOutputConfig] = None,
          model: Optional[Union[str, Gemini4Model]] = None,
          system_prompt: Optional[str] = None,
          max_tokens: Optional[int] = None,
          temperature: Optional[float] = None,
          files: Optional[List[Union[str, Path]]] = None,
          media: Optional[Sequence[MediaInput]] = None,
          use_tools: bool = False,
          tools: Optional[list] = None,
          thinking_level: Optional[Union[str, Any]] = None,
          timeout: Optional[float] = None,
      ) -> InvokeResult:
          """Stateless Gemini 4 invocation via ``client.aio.interactions.create(store=False)``.

          Defaults ``thinking_level='low'`` when structured output is requested and no explicit
          level is given, sends native JSON Schema 2020-12 via ``response_format``, supports
          bounded tool loops (up to ``_invoke_max_tool_rounds``), and parses structured output
          via ``_parse_structured_output()``; raises ``InvokeError`` on failure.
          """

      async def resume(
          self,
          session_id: str,
          user_input: str,
          state: Dict[str, Any],
      ) -> AIMessage:
          """Resume a HITL-suspended interaction via ``previous_interaction_id``.

          Validates required ``state['interaction_id']`` and ``state['tool_call_id']``
          (raises ``ValueError`` if missing), submits a ``FunctionResultStep`` carrying
          ``user_input`` via ``client.aio.interactions.create``, and returns the resumed ``AIMessage``.
          """

      async def get_interaction(
          self,
          interaction_id: str,
          *,
          include_input: bool = False,
      ) -> InteractionHandle:
          """Fetch current status/output of an interaction via ``client.aio.interactions.get``."""

      async def wait_for_interaction(
          self,
          interaction_id: str,
          *,
          poll_interval: float = 2.0,
          timeout: float = 600.0,
      ) -> AIMessage:
          """Poll a background interaction asynchronously until terminal status or timeout.

          Raises ``TimeoutError`` if ``timeout`` elapses before reaching a terminal status,
          and ``RuntimeError`` when the interaction ends in ``failed`` or ``cancelled``.
          """

      async def cancel_interaction(self, interaction_id: str) -> InteractionHandle:
          """Cancel an in-progress interaction via ``client.aio.interactions.cancel``."""

      async def delete_interaction(self, interaction_id: str) -> None:
          """Delete a stored interaction via ``client.aio.interactions.delete``."""

      async def run_managed_agent(
          self,
          prompt: str,
          *,
          agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
          agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
          model: Optional[Union[str, Gemini4Model]] = None,
          environment: Optional[Union[str, EnvironmentConfig]] = "remote",
          environment_id: Optional[str] = None,
          previous_interaction_id: Optional[str] = None,
          system_instruction: Optional[str] = None,
          files: Optional[List[Union[str, Path]]] = None,
          media: Optional[Sequence[MediaInput]] = None,
          tools: Optional[List[Dict[str, Any]]] = None,
          background: bool = False,
          max_total_tokens: Optional[int] = None,
          timeout: Optional[float] = None,
      ) -> AIMessage:
          """Invoke a Google Managed Agent (Antigravity / Deep Research) asynchronously.

          Routes through ``client.aio.interactions.create(agent=..., agent_config=...,
          environment=...)``, validates any override ``model`` against ``Gemini4Model``,
          and records ``interaction_id``, ``environment_id``, ``agent``, and ``status`` in
          ``AIMessage.metadata`` for seamless multi-turn continuation.
          """

      async def stream_managed_agent(
          self,
          prompt: str,
          *,
          agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
          agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
          model: Optional[Union[str, Gemini4Model]] = None,
          environment: Optional[Union[str, EnvironmentConfig]] = "remote",
          environment_id: Optional[str] = None,
          previous_interaction_id: Optional[str] = None,
          system_instruction: Optional[str] = None,
          files: Optional[List[Union[str, Path]]] = None,
          media: Optional[Sequence[MediaInput]] = None,
          tools: Optional[List[Dict[str, Any]]] = None,
          max_total_tokens: Optional[int] = None,
          timeout: Optional[float] = None,
      ) -> AsyncIterator[Union[str, AIMessage]]:
          """Stream text deltas and terminal ``AIMessage`` from a Google Managed Agent."""

      async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]:
          """Provision a remote sandbox environment via ``client.aio.environments.create``."""

      async def upload_environment_file(
          self,
          environment_id: str,
          remote_path: str,
          file: Union[str, Path, bytes],
          *,
          mime_type: Optional[str] = None,
          overwrite: bool = True,
      ) -> Dict[str, Any]:
          """Upload a file into a remote sandbox via ``client.aio.environments.files.upload``.

          Rejects empty ``environment_id`` or parent-traversal ``remote_path`` with ``ValueError``.
          """

      async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes:
          """Download a file from a remote sandbox via ``client.aio.environments.files.download``."""

      async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]:
          """List files in a remote sandbox via ``client.aio.environments.files.list``."""

      async def delete_environment(self, environment_id: str) -> None:
          """Delete a remote sandbox via ``client.aio.environments.delete``."""
  ```

### Module 4: Package Exports, Entry Point & Crew Credentials Wiring
- **Path**: `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py`, `packages/ai-parrot-client-google/pyproject.toml`, `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py`
- **Responsibility**: Export `GeminiClient` and Gemini 4 models from `parrot.clients.google` while keeping `GoogleClient = GoogleGenAIClient` intact; register the `gemini` entry point under `[project.entry-points."parrot.clients"]`; add `"gemini"` to `GOOGLE_PROVIDER_KEYS` so `AgentCrew` and `resolve_component_llm` inject Google credentials for `gemini:<model>`.
- **Depends on**: Module 1, Module 2, Module 3
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py  (modifies __init__.py:6-16)
  from .gemini4 import GeminiClient
  from .gemini4_io import (
      EnvironmentConfig,
      EnvironmentSource,
      InteractionHandle,
      ManagedAgentConfig,
      MediaInput,
  )
  from .models import Gemini4Model, GoogleModel, ManagedAgent, VertexAIModel  # verified: __init__.py:3

  GoogleClient = GoogleGenAIClient  # verified: __init__.py:6 (preserved unchanged)

  # packages/ai-parrot-client-google/pyproject.toml  (modifies pyproject.toml:47-50)
  # [project.entry-points."parrot.clients"]
  # gemini = "parrot.clients.google:GeminiClient"

  # packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py  (modifies credentials.py:24)
  GOOGLE_PROVIDER_KEYS: frozenset[str] = frozenset({"google", "gemini", "gemini-live", "google-compat"})
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_gemini4_model_enum_excludes_argon` | Module 1 | Verifies `Gemini4Model` exposes only `gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon` and rejects `gemini-4-argon` |
| `test_managed_agent_enum_values` | Module 1 | Verifies `ManagedAgent.ANTIGRAVITY == "antigravity-preview-09-2026"` and Deep Research values |
| `test_validate_gemini4_model_rejects_argon_and_legacy` | Module 2 | Verifies `validate_gemini4_model` accepts Neon/Hydrogen/Carbon and raises `ValueError` for `gemini-4-argon`, `gemini-3.8-flash`, `gemini-2.5-flash` |
| `test_build_generation_config_thinking_levels` | Module 2 | Verifies `xhigh` accepted on Neon & Hydrogen, rejected on Carbon; `minimal` rejected on all; `thinking_budget` and `temperature` never emitted |
| `test_build_interaction_input_multimodal_and_office` | Module 2 | Verifies text, image, audio, video, PDF, CSV, `.docx`/`.xlsx`/`.pptx`, `.odt`/`.ods`/`.odp`, URI passthrough, `resolution`, and `HistoryMessage` turn ordering; rejects missing files and unsupported MIME types |
| `test_build_interaction_tools_and_builtins` | Module 2 | Verifies custom `AbstractTool`/`ToolDefinition` conversion with JSON Schema 2020-12 plus `google_search`, `code_execution`, `url_context`, `file_search`, and `mcp_server` |
| `test_extract_interaction_outputs_and_usage` | Module 2 | Verifies step parsing (`model_output`, `thought`, `function_call`, media outputs) and `Usage -> CompletionUsage` mapping (`cache_read_tokens`, `reasoning_output_tokens`) |
| `test_parse_sse_event_continuation_vs_terminal` | Module 2 | Verifies `interaction.completed` with `status="requires_continuation"` sets `is_terminal=False`, while `completed`/`requires_action`/`failed` set `is_terminal=True` |
| `test_gemini_client_ask_multiturn_tools_and_structured` | Module 3 | Verifies `ask()` calls `aio.interactions.create`, executes tools via `ToolManager`, continues via `previous_interaction_id` + `FunctionResultStep`, parses structured `response_format`, scrubs output, and accumulates `CompletionUsage` |
| `test_gemini_client_ask_continuation_interrupted` | Module 3 | Verifies `ContinuationInterruptedError` surfaces `continuation_token` / `interaction_id` when `return_partial_on_interrupt=True` and re-raises by default |
| `test_gemini_client_ask_stream_multihop_and_tools` | Module 3 | Verifies `ask_stream()` streams deltas across `requires_continuation` hops and tool rounds, isolates request-tool ContextVars, and yields terminal `AIMessage` |
| `test_gemini_client_invoke_stateless_and_structured` | Module 3 | Verifies `invoke()` passes `store=False`, defaults `thinking_level="low"` for structured output, uses native `response_format`, and returns `InvokeResult` |
| `test_gemini_client_resume_hitl` | Module 3 | Verifies `resume()` validates `interaction_id`/`tool_call_id` and sends `FunctionResultStep` via `previous_interaction_id` |
| `test_gemini_client_background_lifecycle` | Module 3 | Verifies `background=True`, `get_interaction()`, `wait_for_interaction()` polling + timeout/failure handling, `cancel_interaction()`, and `delete_interaction()` |
| `test_gemini_client_managed_agent_antigravity_and_env` | Module 3 | Verifies `run_managed_agent()` / `stream_managed_agent()` pass `agent="antigravity-preview-09-2026"`, `agent_config={"type": "antigravity", "model": ...}`, `environment` / `environment_id`, `previous_interaction_id`, and reject non-Gemini-4 override models |
| `test_gemini_client_environment_file_helpers_and_validation` | Module 3 | Verifies async `create_environment`, `upload_environment_file`, `download_environment_file`, `list_environment_files`, `delete_environment`, and path-traversal rejection |
| `test_entry_points_and_crew_credentials_include_gemini` | Module 4 | Verifies `test_entry_points.py`, `LLMFactory.create("gemini:gemini-4-carbon")`, `LLMFactory.list_models("gemini")`, preserved `GoogleClient is GoogleGenAIClient`, and `GOOGLE_PROVIDER_KEYS` includes `"gemini"` |

### Integration Tests
| Test | Description |
|---|---|
| `test_gemini_client_bot_and_factory_wiring` | Instantiates `GeminiClient` via `LLMFactory.create("gemini:gemini-4-carbon")` and drives `ask()` + `ask_stream()` with mocked `aio.interactions.create` and a real `ToolManager` + `HistoryMessage` sequence |

### Validation Contract

tests:
- packages/ai-parrot-client-google/tests/unit/test_entry_points.py
- packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py
- packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py
- packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py
- packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py
markers: none

### Test Data / Fixtures
```python
@pytest.fixture
def fake_interactions_sdk():
    sdk = MagicMock()
    sdk.aio.interactions.create = AsyncMock()
    sdk.aio.interactions.get = AsyncMock()
    sdk.aio.interactions.cancel = AsyncMock()
    sdk.aio.interactions.delete = AsyncMock()
    sdk.aio.environments.create = AsyncMock()
    sdk.aio.environments.delete = AsyncMock()
    sdk.aio.environments.files.upload = AsyncMock()
    sdk.aio.environments.files.download = AsyncMock()
    sdk.aio.environments.files.list = AsyncMock()
    sdk.aio.aclose = AsyncMock()
    return sdk
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

- [ ] **AC 1**: `GeminiClient` subclasses `GoogleGenAIClient` in `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py`, is exported from `parrot.clients.google` alongside unchanged `GoogleClient = GoogleGenAIClient`, is discoverable via `LLMFactory.create("gemini:gemini-4-carbon")`, and `Gemini4Model` exposes strictly `gemini-4-neon`, `gemini-4-hydrogen`, and `gemini-4-carbon` (rejecting `gemini-4-argon` and pre-4.x models with `ValueError`).
- [ ] **AC 2**: `ask()`, `ask_stream()`, `invoke()`, and `resume()` execute exclusively over async `client.aio.interactions.*` (no blocking sync calls), honour memory-less `history` (FEAT-524), request-tool ContextVar scoping (FEAT-931), `ToolManager` tool loops, `HumanInteractionInterrupt`, `OutputScrubber`, `GenerationBudget`, and accurate `CompletionUsage` mapping (`cache_read_tokens`, `reasoning_output_tokens`).
- [ ] **AC 3**: Gemini 4 Carbon long decodes work end-to-end: `automatic_continuation` defaults to `True`, intermediate `requires_continuation` SSE events do not terminate streaming, `ContinuationInterruptedError` surfaces resumable state when requested, and `background=True` integrates with `get_interaction()`, `wait_for_interaction()`, `cancel_interaction()`, and `delete_interaction()`.
- [ ] **AC 4**: Native multimodal inputs work for text, images, audio, video, PDF, CSV, Office (`.docx`/`.xlsx`/`.pptx`), and OpenDocument (`.odt`/`.ods`/`.odp`) via `files` and `MediaInput` (including `uri` and `resolution`), with strict file-existence and MIME validation.
- [ ] **AC 5**: Managed Agents (`run_managed_agent()`, `stream_managed_agent()`) support `agent="antigravity-preview-09-2026"` with `AntigravityAgentConfig`, remote environments (`environment="remote"`, `EnvironmentConfig`, `environment_id`), multi-turn `previous_interaction_id`, and async sandbox file helpers (`create_environment`, `upload_environment_file`, `download_environment_file`, `list_environment_files`, `delete_environment`).
- [ ] **AC 6**: All unit and integration tests in the Validation Contract pass (`pytest` with `PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src`), `ruff check` passes cleanly, and `test_entry_points.py` + `test_crew_credentials.py` pass with `"gemini"` registered.
- [ ] **AC 7**: Documentation page `wiki/clients/gemini4-client.md` declared in §10 exists under `wiki/` (`parrot sdd techwiki check`).
- [ ] **AC 8**: No breaking changes to existing `GoogleGenAIClient`, `GoogleClient`, `GoogleModel`, or `AbstractClient` public APIs.
- [ ] **AC 9**: No public symbol, file, or dependency beyond §3 Interface Skeletons, §6 Edit Sites, and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

### Verified Imports
```python
from google import genai  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:26
from google.genai import errors as genai_errors  # ContinuationInterruptedError verified live in google-genai==3.6.1
from google.genai import types  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:36
from parrot.clients.base import AbstractClient, ToolDefinition  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:61
from parrot.clients.google import GoogleGenAIClient, GoogleClient, GoogleModel, VertexAIModel  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:1-16
from parrot.memory.render import HistoryMessage  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:62
from parrot.models import AIMessage, ToolCall, StructuredOutputConfig, OutputFormat, CompletionUsage  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:67-74
from parrot.models.responses import InvokeResult  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:76
from parrot.exceptions import InvokeError  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:77
from parrot.core.exceptions import HumanInteractionInterrupt  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:84
from parrot.observability.context import current_session_id, current_user_id  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:66
from parrot.tools.abstract import AbstractTool  # verified: packages/ai-parrot-client-google/src/parrot/clients/google/client.py:83
from parrot.bots.flows.crew.credentials import GOOGLE_PROVIDER_KEYS  # verified: packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:24
```

### Existing Class Signatures
```python
# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis):  # line 110
    client_type: str = "google"  # line 124
    provider_keys: tuple[str, ...] = ("google",)  # line 130
    models: type[Enum] = GoogleModel  # line 131
    supports_enforced_request_tools: bool = True  # line 175
    _invoke_max_tool_rounds: int = 10  # line 177
    def __init__(self, vertexai: bool = False, model_garden: bool = False, ..., thinking_level: Optional[Union[str, Any]] = None, **kwargs): ...  # line 193
    async def _ensure_client(self, model: str = None, **hints: Any) -> genai.Client: ...  # line 851
    async def get_client(self, model: str = None, **kwargs) -> genai.Client: ...  # line 886
    def _api_key_http_options(self, provided: Any = None) -> HttpOptions: ...  # line 957 (pins v1beta)
    async def _reserve_generation_budget(self, generation_budget: GenerationBudget, *, model: Any, history: Any, contents: Any, config: Any) -> None: ...  # line 997
    async def close(self) -> None: ...  # line 1029
    def _register_sanitized_name(self, original: str) -> str: ...  # line 1105
    def _prepare_tool_json_schema(self, schema: dict, *, is_root: bool = True) -> dict: ...  # line 1214
    async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any], tool_context: Optional[Dict[str, Any]] = None) -> Any: ...  # line 2370

# packages/ai-parrot/src/parrot/clients/base.py
class AbstractClient(ABC):
    def bind_request_tools(self, tools: Optional[Iterable[Any]]) -> "Token": ...  # line 1785
    def reset_request_tools(self, token: "Token") -> None: ...  # line 1790
    def _current_request_tools(self) -> Dict[str, Any]: ...  # line 1817
    def _existing_files(self, files: Optional[List[Union[str, Path]]]) -> Optional[List[Union[str, Path]]]: ...  # line 1900
    def _get_structured_config(self, structured_output: Any) -> Optional[StructuredOutputConfig]: ...  # line 1974
    def _resolve_invoke_model(self, model: Optional[str] = None) -> str: ...  # line 2205
    def _resolve_max_tokens(self, max_tokens: Optional[int] = None) -> Optional[int]: ...  # line 2266
    def _resolve_invoke_max_tokens(self, max_tokens: Optional[int] = None) -> int: ...  # line 2359
    async def _parse_structured_output(self, ...) -> Any: ...  # line 2768

# packages/ai-parrot/src/parrot/models/basic.py
class CompletionUsage(BaseModel):  # line 48
    prompt_tokens: int  # line 76
    completion_tokens: int  # line 79
    total_tokens: int  # line 82
    total_time: Optional[float]  # line 88
    extra_usage: Dict[str, Any]  # line 94
    cache_read_tokens: int  # line 97
    cache_creation_tokens: int  # line 100
    reasoning_output_tokens: int  # line 106

# google-genai==3.6.1 verified live async surfaces
# client.aio.interactions.create(*, request=None, api_version=None, extra_headers=None,
#     extra_query=None, extra_body=None, timeout=None, automatic_continuation=None, **body)
#   -> Interaction | AsyncStream[InteractionSSEEvent]
# client.aio.interactions.get(id: str, *, include_input=None, last_event_id=None, stream=False, ...)
# client.aio.interactions.cancel(id: str, ...) -> Interaction
# client.aio.interactions.delete(id: str, ...) -> Any
# client.aio.environments.create(**kwargs) / delete(**kwargs) / get(**kwargs) / list(**kwargs)
# client.aio.environments.files.upload(*, path, file, environment=None, environment_id=None, mime_type=None, overwrite=None, extract=None, ...)
# client.aio.environments.files.download(*, path, environment=None, environment_id=None, ...) -> bytes
# client.aio.environments.files.list(**kwargs)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `GeminiClient` | `GoogleGenAIClient` | subclass inheritance (`_ensure_client`, `get_client`, `_execute_tool`, `_scrubber`, `generation_budget`) | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110` |
| `GeminiClient` | `LLMFactory` | `[project.entry-points."parrot.clients"]` key `gemini` | `packages/ai-parrot-client-google/pyproject.toml:47-50` |
| `GeminiClient` | `AgentCrew` / `resolve_component_llm` | `GOOGLE_PROVIDER_KEYS` membership (`"gemini"`) | `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:24` |
| `GeminiClient` | `sdk.aio.interactions.*` / `sdk.aio.environments.*` | async SDK calls on loop-local `genai.Client` | `packages/ai-parrot-client-google/pyproject.toml:39` (`google-genai>=3.6.1`) |
| `GeminiClient` | `test_entry_points_cover_provider_keys` | `provider_keys = ("gemini",)` matching `pyproject.toml` entry point | `packages/ai-parrot-client-google/tests/unit/test_entry_points.py:10-17` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.clients.google.GeminiClient`~~ — does not exist yet (created by M3; verified empty: `rg -n "class GeminiClient" packages/`)
- ~~`parrot.clients.google.models.Gemini4Model`~~ — does not exist yet (created by M1; verified empty: `rg -n "class Gemini4Model" packages/`)
- ~~`parrot.clients.google.gemini4_io.build_interaction_input`~~ — does not exist yet (created by M2; verified empty: `rg -n "def build_interaction_input" packages/`)
- ~~`GoogleGenAIClient.run_managed_agent()`~~ — does not exist (created on `GeminiClient` in M3; verified empty: `rg -n "def run_managed_agent" packages/`)
- ~~`parrot.bots.GoogleClient`~~ — clients do NOT live under `parrot/bots/`; `parrot.interfaces.google.GoogleClient` is an unrelated Google OAuth/Drive client (`packages/ai-parrot/src/parrot/interfaces/google.py:404`)
- ~~`google.genai._interactions.types`~~ — does not exist in `google-genai==3.6.1` (internal GAOS types live under `google.genai._gaos.types.interactions`, but callers MUST pass plain typed dicts or public `google.genai` surfaces rather than importing private `_gaos` internals)
- ~~`InteractionSSEEvent` types `"interaction.start"` / `"content.delta"` / `"interaction.complete"`~~ — legacy pre-v3 event names (as still seen in `client.py:6146-6162`); in `google-genai==3.6.1` the real event types are `interaction.created`, `interaction.status_update`, `interaction.completed`, `step.start`, `step.delta`, `step.stop`, and `error`
- ~~`ThinkingLevel.MINIMAL` on Gemini 4~~ — rejected with `400 INVALID_ARGUMENT` by all Gemini 4 models; `XHIGH` is unsupported on `gemini-4-carbon`

### Edit Sites (Blueprint Anchors)

Verified against: `8e152a7dd5`

Review follow-up (FEAT-937): lifecycle events, complete suspend/resume, stateless replay, redaction and
legacy-surface rejection were not covered by the Necessity Ladder size estimate. The client was split into
`gemini4.py`, `gemini4_runtime.py` and `gemini4_agents.py`, and is several times that estimate.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/models.py` | MODIFY | `__all__ = ["GoogleModel", "VertexAIModel"]` | `models.py:98` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` | CREATE | — | — | — |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` | CREATE | — | — | — |
| `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` | MODIFY | `GoogleClient = GoogleGenAIClient` | `__init__.py:6` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` | MODIFY | `    "GEMINI_OPENAI_BASE_URL",` | `__init__.py:15` | 1 |
| `packages/ai-parrot-client-google/pyproject.toml` | MODIFY | `google-compat = "parrot.clients.google:GeminiOpenAICompatClient"` | `pyproject.toml:50` | 1 |
| `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py` | MODIFY | `GOOGLE_PROVIDER_KEYS: frozenset[str] = frozenset({"google", "gemini-live", "google-compat"})` | `credentials.py:24` | 1 |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_runtime.py` | CREATE | — | review follow-up | — |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` | CREATE | — | review follow-up | — |
| `packages/ai-parrot-client-google/src/parrot/clients/google/openai_compat.py` | MODIFY | `    models = GoogleModel` | review follow-up | — |
| `packages/ai-parrot/src/parrot/observability/attributes.py` | MODIFY | `PROVIDER_TO_GEN_AI_SYSTEM` | review follow-up | — |

---

## 7. Implementation Notes & Constraints

> Architecture decisions stay with the thinking model. A delegated
> implementation may only express a decision already recorded here and in
> the TASK's implementation blocks — it must never invent an API, choose a
> file, or resolve an open design question.

### Patterns to Follow
- **Public SDK boundary only**: pass plain JSON-serializable dicts for Interactions API `input`, `tools`, `generation_config`, `agent_config`, `environment`, and `response_format` into `client.aio.interactions.create(...)` (matching `reel/omni.py:164-172`) rather than importing private `google.genai._gaos.*` modules that may relocate in minor SDK updates.
- **Async-first everywhere**: every network and file-wait call uses `await client.aio.interactions.*`, `await client.aio.environments.*`, and `await asyncio.sleep(...)` — never `time.sleep(...)` or synchronous `client.interactions.*`.
- **Producer-queue stream isolation**: `ask_stream()` and `stream_managed_agent()` must wrap their inner async generator in the bounded `asyncio.Queue(maxsize=1)` + producer task pattern (`client.py:4711-4770`) so `bind_request_tools()` / `reset_request_tools()` ContextVars cannot leak across tasks or break on early consumer close.
- **Entry-point invariant**: `test_entry_points.py:10-17` asserts that every class in `parrot.clients.google.__all__` has every key in its `provider_keys` registered in `pyproject.toml` pointing back to that exact class. `GeminiClient.provider_keys` MUST be `("gemini",)` (never inheriting `("google",)`).
- **Scrubbing & budget**: apply `self._scrubber.scrub(...)` whenever `self.enable_redaction` is `True` and honour `self.generation_budget` before non-streaming calls.

### Known Risks / Gotchas
- **Multi-hop streaming `interaction.completed` trap**: with `automatic_continuation=True` and `stream=True`, `google-genai 3.6.1` emits an `interaction.completed` SSE event at the end of *each* intermediate hop with `event.interaction.status == "requires_continuation"`, followed by `interaction.created` for the next hop. Breaking out of the stream loop on `event_type == "interaction.completed"` without checking `status != "requires_continuation"` would truncate long Gemini 4 Carbon decodes.
- **Per-hop streamed usage**: in streaming mode, `event.interaction.usage` reflects only that hop, not cumulative usage; `ask_stream()` must sum hop usages across continuation hops and tool rounds.
- **Experimental SDK warnings**: accessing `client.aio.agents` or `client.aio.environments` emits a `UserWarning` in `google-genai 3.6.1`; do not touch `client.aio.environments` during `GeminiClient.__init__` or normal `ask()` calls—access it lazily inside the environment helper methods only.
- **Billing on foreground continuation**: with `background=False`, each continuation hop re-prefills the conversation prefix and bills input tokens per hop; document `background=True` for very long Gemini 4 Carbon decodes in `wiki/clients/gemini4-client.md`.
- **Package editable install for new entry points**: adding `gemini = "parrot.clients.google:GeminiClient"` to `pyproject.toml` requires updating package metadata in dev/CI environments where `importlib.metadata.entry_points` reads installed dist-info (unit tests can test both live entry points and monkeypatched metadata).
- **Concurrent Argon deprecation branch**: `feat/google-gemini-deprecations-2026-12` cleans up legacy `GoogleModel.GEMINI_4_ARGON` defaults across `ai-parrot`; leaving `GoogleModel.GEMINI_4_ARGON` untouched in this feature prevents merge conflicts while ensuring `Gemini4Model` and `GeminiClient` never accept Argon.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `google-genai` | `>=3.6.1` | Already declared in `packages/ai-parrot-client-google/pyproject.toml:39`; provides async `client.aio.interactions.*`, `client.aio.environments.*`, `automatic_continuation`, `ContinuationInterruptedError`, and Antigravity managed agent schemas |

---

## Decisions

```yaml
schema_version: 1
document_id: gemini4-carbon-compat
entries:
  - id: gemini4-dedicated-client-name
    statement: The Gemini 4 native Interactions client is named GeminiClient in parrot.clients.google.gemini4 with provider key "gemini", preserving GoogleClient as the backwards-compatible alias of GoogleGenAIClient.
    relation: constrains
    about: [clients]
    targets: [dir:packages/ai-parrot-client-google/src/parrot/clients/google, file:packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py]
    contradicts: []
    supersedes: []
    rationale: Avoids breaking existing GoogleClient = GoogleGenAIClient callers and avoids name collision with parrot.interfaces.google.GoogleClient (OAuth/Drive client) while satisfying test_entry_points.py's 1:1 provider_keys invariant.
    rejected_alternatives:
      - Rebinding GoogleClient in parrot.clients.google.__init__ to the Gemini-4-only class (breaks existing callers using Gemini 2.5/3.x via GoogleClient).
      - Placing the client under parrot/bots/ (violates the FEAT-523 satellite client layout where all LLM clients live under packages/ai-parrot-client-*).
  - id: gemini4-async-interactions-only
    statement: GeminiClient routes ask, ask_stream, invoke, resume, and managed-agent execution exclusively through google-genai's async client.aio.interactions and client.aio.environments APIs and strictly rejects gemini-4-argon and pre-4.x models.
    relation: requires
    about: [clients]
    targets: [dir:packages/ai-parrot-client-google/src/parrot/clients/google, file:packages/ai-parrot-client-google/src/parrot/clients/google/models.py]
    contradicts: []
    supersedes: []
    rationale: google-genai>=3.6.1 exposes native async aio.interactions.create with automatic_continuation, background long decodes, multimodal documents, and Antigravity managed agents; excluding gemini-4-argon aligns with its imminent shutdown.
    rejected_alternatives:
      - Wrapping synchronous client.interactions.create in asyncio.to_thread (unnecessary blocking thread pool overhead now that aio.interactions is native in 3.6.1).
      - Adding Interactions/Managed Agents branching directly inside the 6,856-line GoogleGenAIClient.
```

## Consequences

<!-- decision-audit: input_digest=sha256:28ea60348eb0efbac5e9fc4710c5892ee29c573c5c4cb81c5f0e7f8ea0466086 evaluation_digest=sha256:24a3723b92880f61d36b0754b8e75bfba8a92b662c835922e085a8f934e97716 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: antigravity, gemini-4, gemini-carbon, interactions-api, managed-agents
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
      "antigravity",
      "gemini-4",
      "gemini-carbon",
      "interactions-api",
      "managed-agents"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:24a3723b92880f61d36b0754b8e75bfba8a92b662c835922e085a8f934e97716",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:28ea60348eb0efbac5e9fc4710c5892ee29c573c5c4cb81c5f0e7f8ea0466086",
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
    "structural_revision": "sha256:5a335878792566deb9a5eb3ef25d81a1a7c3a6953cd9d592fb4bbd312b39b373",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Where should the new Gemini 4 client live and what should it be named to avoid colliding with `GoogleClient = GoogleGenAIClient`? — *Owner: Jesus Lara*: Inside `packages/ai-parrot-client-google/src/parrot/clients/google/` alongside `GoogleGenAIClient`, named `GeminiClient` to avoid collision.
- [x] Should `gemini-4-argon` be included in the new Gemini 4 client? — *Owner: Jesus Lara*: No — Argon is being deprecated in under 10 days; exclude it safely from `Gemini4Model` and `GeminiClient`.
- [x] Does `google-genai` support async/await for `client.interactions.create`? — *Owner: Jesus Lara*: Verified live on installed `google-genai==3.6.1` — `client.aio.interactions.create` (plus `get`, `cancel`, `delete`, `connect` and `client.aio.environments.*`) are native `async def` methods returning `Interaction` or `AsyncStream[InteractionSSEEvent]`.
- [x] Confirm `_default_model` on `GeminiClient`: spec proposes `gemini-4-neon` (fast frontier interactive default) with `gemini-4-hydrogen` as `_lightweight_model`/`_fallback_model` and `gemini-4-carbon` explicitly selectable via `model=Gemini4Model.GEMINI_4_CARBON` or `"gemini:gemini-4-carbon"`; switch `_default_model` to `gemini-4-carbon` if Carbon should be the zero-arg default — *Owner: Jesus Lara*: yes, default fallback to `gemini-4-neon`

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Status: skipped (no accepted exploration doc or completed intake run)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/clients/gemini4-client.md` — create: guide covering `GeminiClient` setup (`LLMFactory.create("gemini:gemini-4-carbon")`), `Gemini4Model` (Neon/Hydrogen/Carbon), `thinking_level` matrix, multimodal document/media inputs, long decodes (`automatic_continuation` vs `background=True`), and Antigravity managed agents + remote sandbox environment workflows.
- **API modules**:
  - `parrot.clients.google.gemini4`
  - `parrot.clients.google.gemini4_io`
  - `parrot.clients.google.models`

---

## Worktree Strategy

- **Isolation**: `per-spec` — ONE feature worktree for `FEAT-937`; `sdd-coder` gives each task its own sub-worktree inside it.
- **Module dependency graph**:
  - `M2 → M1`: `gemini4_io.py` imports `Gemini4Model` and `ManagedAgent` from `models.py`.
  - `M3 → M1, M2`: `gemini4.py` imports `Gemini4Model`, `ManagedAgent` from `models.py` and models/builders from `gemini4_io.py`.
  - `M4 → M1, M2, M3`: `__init__.py` exports `GeminiClient`, `Gemini4Model`, `ManagedAgent`, and Pydantic models from M1–M3; `pyproject.toml` points `gemini` entry point to `GeminiClient`.
- **Shared files**: None across concurrent modules (`models.py` owned by M1, `gemini4_io.py` by M2, `gemini4.py` by M3, `__init__.py`/`pyproject.toml`/`credentials.py` by M4).
- **Exclusive resources**: `M4` edits `packages/ai-parrot-client-google/pyproject.toml` (entry points); its task should run with `parallel: false` if editable metadata refresh is required.
- **Cross-feature dependencies**: None (`google-genai>=3.6.1` is already installed and declared on `dev`).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara | Initial draft for FEAT-937 (`GeminiClient` Gemini 4 native client) |
