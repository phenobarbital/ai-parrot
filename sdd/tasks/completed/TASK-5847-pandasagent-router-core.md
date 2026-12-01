# TASK-5847: PandasAgent — router models, deferred data tools and the two-tier classifier

**Feature**: FEAT-931 — PandasAgent Latency Reduction & Optional DatasetManager Router
**Spec**: `sdd/specs/pandas-agent-latency-and-dataset-router.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec G3 and Module 3; decision `pandas-agent-opt-in-dataset-router`. This task builds the router's parts
inside `PandasAgent` without wiring them into `ask()` yet: the data models, the opt-in configuration, the
deferred data-tool bundle (kept out of the persistent `ToolManager`), the session-scoped REPL accessor used
later by AgentTalk, and `_route_data_tools()` (Tier 0 regex + Tier 1 lightweight LLM call, fail-open).
TASK-5848 wires it into `ask()`, TASK-5849 into `ask_stream()`.

---

## Scope

- Add `DataToolRoute` and `DataRouteDecision`.
- Add class attributes and constructor kwargs `dataset_router`, `dataset_router_model`, `dataset_router_timeout`.
- Expand `_GREETING_PATTERNS` to cover self-introductions and "is this OK / I'm testing" greetings that carry
  no analytical term.
- `_get_default_tools()`: when the router is enabled, hold `PythonPandasTool`, `ProphetForecastTool` and
  `ToJsonTool` in `self._deferred_data_tools` and do NOT return them or the DatasetManager tools.
- `_collect_deferred_data_tools()`, `session_data_tool_scope()`, and deferred-aware
  `_get_python_pandas_tool()` / `_get_prophet_tool()`.
- `_route_data_tools()`.
- Create `test_pandasagent_dataset_router.py`.

**NOT in scope**: calling the router from `ask()`/`ask_stream()`, supported-client validation, caller
`use_tools=False` precedence (TASK-5848/5849); `_client_uses_split_structured_with_tools` (TASK-5849);
`handlers/agent.py` (TASK-5850). With `dataset_router=False` nothing observable changes except the wider greeting regex.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Models, config, deferred tools, classifier |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` | CREATE | Router-core tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.data import PandasAgent, PandasAgentResponse  # verified: packages/ai-parrot/src/parrot/bots/data.py:460,134
# already imported in data.py:
#   line 7:  from typing import Any, ClassVar, List, Dict, Tuple, Union, Optional
#   line 9:  import asyncio          line 12: import re          line 14: import contextlib
#   line 18: from pydantic import BaseModel, Field, ConfigDict, field_validator
#   line 23: from ..tools import AbstractTool
#   line 24: from ..tools.dataset_manager import DatasetManager
#   line 25: from ..tools.pythonpandas import PythonPandasTool
#   line 26: from ..tools.json_tool import ToJsonTool
#   line 36: from ..models.outputs import OutputMode, StructuredOutputConfig, StructuredChartConfig
#   line 65: from parrot_tools.prophetforecast import ProphetForecastTool
# NOT imported yet: `from enum import Enum`, `from contextvars import ContextVar`, `Iterator`, `Sequence`
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgentResponse(BaseModel): ...  # line 134
class PandasAgent(IntentRouterMixin, BasicAgent):  # line 460
    DEFAULT_MAX_ITERATIONS = 10  # line 480
    def __init__(self, name="Pandas Agent", enable_scenarios=False, tools=None, system_prompt=None, df=None,
                 query=None, capabilities=None, generate_eda=True, cache_expiration=24, temperature=0.0,
                 max_iterations=None, output_routing=False, output_routing_config=None,
                 python_repl_execution_mode=None, python_repl_executor_max_workers: Optional[int] = None,
                 **kwargs): ...  # line 487; first body statement (line 549): self._output_routing_enabled = output_routing
        # super().__init__(...) at line 584 triggers _get_default_tools() (bots/agent.py:118)
    def attach_dm(self, dm: DatasetManager) -> None: ...  # line 595
    def _sync_dataframes_from_dm(self) -> None: ...  # line 612 — uses self._get_python_pandas_tool() and self._sync_prophet_tool()
    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]: ...  # line 662
        # line 705: tools.extend([pandas_tool, prophet_tool, ToJsonTool()])
        # lines 708-710: if self._dataset_manager: dm_tools = self._dataset_manager.get_tools(); tools.extend(dm_tools)
    _CONVERSATIONAL_PATTERNS = re.compile(...)  # line 1361
    _GREETING_PATTERNS = re.compile(
        r"^\s*(?:hi|hello|hey|hola|buenas|buenos\s+d[ií]as|good\s+morning|" r"help|ayuda|ping|test)\b[\s!.?]*$",
        re.IGNORECASE,
    )  # line 1380
    def _is_conversational_query(self, question: str) -> bool: ...  # line 1385
    def _get_python_pandas_tool(self) -> Optional[PythonPandasTool]: ...  # line 2641 — scans self.tool_manager.get_tools()
    def _get_prophet_tool(self) -> Optional[ProphetForecastTool]: ...  # line 3175 — scans self.tool_manager.get_tools()

# packages/ai-parrot/src/parrot/clients/base.py
_lightweight_model: Optional[str] = None  # line 355
async def invoke(self, prompt: str, *, output_type: Optional[type] = None, structured_output=None,
                 model: Optional[str] = None, system_prompt: Optional[str] = None,
                 max_tokens: Optional[int] = None, temperature: float = 0.0, use_tools: bool = False,
                 tools: Optional[list] = None) -> InvokeResult: ...  # line 2040 — InvokeResult.output holds the parsed model

# packages/ai-parrot/src/parrot/models/outputs.py — OutputMode members (verified): DEFAULT:26, TABLE:43,
#   STRUCTURED_CHART:52, STRUCTURED_TABLE:53, STRUCTURED_MAP:54, A2UI:55
```

### Does NOT Exist
- ~~`PandasAgent._define_tools()`~~ — the real method is `_get_default_tools()`.
- ~~`parrot.bots.data.DataToolRoute`~~ / ~~`DataRouteDecision`~~ / ~~`_route_data_tools`~~ / ~~`_deferred_data_tools`~~ / ~~`_collect_deferred_data_tools`~~ / ~~`session_data_tool_scope`~~ — created by this task.
- ~~`invoke(history=...)`~~ — `invoke()` takes no history; put turn snippets in the prompt text.
- ~~`self._llm.ask()` for classification~~ — the router uses `invoke()` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_default_tools",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._is_conversational_query",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_python_pandas_tool",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_prophet_tool",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.invoke"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Set `self._dataset_router_enabled` (and model/timeout) as the FIRST statements of `__init__`: the base
  constructor calls `_get_default_tools()`, which reads the flag.
- Class attribute OR constructor kwarg enables the router, so a subclass can declare `dataset_router = True`.
- Deferred tools never enter `self.tool_manager`. `_sync_dataframes_from_dm()` and `attach_dm()` must keep
  working through the deferred-aware getters.
- `_route_data_tools` takes one parameter beyond the spec skeleton: keyword-only `client: Any = None`
  (the effective client; falls back to `self._llm`). It is additive and required because a per-call `llm=`
  override returns a new client and never replaces `self._llm` (`interfaces/tools.py:518`). Record it under
  "Deviations from spec" in the Completion Note.
- Fail open to `DATA_ANALYSIS` on timeout, invalid/missing decision or any ordinary exception;
  `asyncio.CancelledError` propagates.
- Tier 0 must stay strict: a greeting that also contains an analytical term ("hi, show me sales by month")
  must NOT match.

---

## Implementation Blueprint

### Steps (in order)
1. Add imports and the two models above `class PandasAgent` — *why*: `_route_data_tools` returns them.
2. Add class attributes, kwargs and the early flag assignment — *why*: `_get_default_tools()` runs inside `super().__init__`.
3. Defer the data tools in `_get_default_tools()` — *why*: route isolation needs them out of the persistent registry.
4. Add the collector, the session scope and make the two getters deferred-aware — *why*: sync and AgentTalk must still find the REPL.
5. Widen the greeting regex, add `_route_data_tools()`.
6. Write the tests.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -F 'from pydantic import BaseModel, Field, ConfigDict, field_validator' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE — insert above `from pydantic import BaseModel, Field, ConfigDict, field_validator` (verified: data.py:18)
from contextvars import ContextVar
from enum import Enum
# and extend the typing import at data.py:7 with `Iterator, Sequence`.
```
```python
# occurrences: 1 (verified: grep -c -F 'class PandasAgent(IntentRouterMixin, BasicAgent):' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE — insert above `class PandasAgent(IntentRouterMixin, BasicAgent):` (verified: data.py:460)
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
```python
# occurrences: 1 (verified: grep -c -F 'DEFAULT_MAX_ITERATIONS = 10' packages/ai-parrot/src/parrot/bots/data.py)
# AFTER — insert below `DEFAULT_MAX_ITERATIONS = 10` (verified: data.py:480)
    # FEAT-931: opt-in pre-LLM router. Subclasses may set these declaratively; constructor kwargs also work.
    dataset_router: bool = False
    dataset_router_model: Optional[str] = None
    dataset_router_timeout: float = 3.0
    # Output modes that always need the data tools (no classifier call).
    _ROUTER_DATA_MODES: ClassVar[frozenset] = frozenset(
        {
            OutputMode.STRUCTURED_CHART,
            OutputMode.STRUCTURED_TABLE,
            OutputMode.STRUCTURED_MAP,
            OutputMode.TABLE,
            OutputMode.A2UI,
        }
    )

# occurrences: 1 (verified: grep -c -F 'python_repl_executor_max_workers: Optional[int] = None,' packages/ai-parrot/src/parrot/bots/data.py)
# AFTER — insert below `python_repl_executor_max_workers: Optional[int] = None,` in __init__ (verified: data.py:505)
        dataset_router: bool = False,
        dataset_router_model: Optional[str] = None,
        dataset_router_timeout: float = 3.0,

# occurrences: 1 (verified: grep -c -F 'self._output_routing_enabled = output_routing' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE — insert above `self._output_routing_enabled = output_routing` (verified: data.py:549)
        # FEAT-931: resolved before anything else — super().__init__() calls _get_default_tools().
        cls = type(self)
        self._dataset_router_enabled: bool = bool(dataset_router or cls.dataset_router)
        self._dataset_router_model: Optional[str] = dataset_router_model or cls.dataset_router_model
        self._dataset_router_timeout: float = (
            dataset_router_timeout if dataset_router_timeout != 3.0 else cls.dataset_router_timeout
        )
        self._deferred_data_tools: List[AbstractTool] = []
        self._session_pandas_tool_var: ContextVar[Optional[PythonPandasTool]] = ContextVar(
            f"pandas_agent_session_repl_{id(self)}", default=None
        )
```
```python
# occurrences: 1 (verified: grep -c -F 'tools.extend([pandas_tool, prophet_tool, ToJsonTool()])' packages/ai-parrot/src/parrot/bots/data.py)
# REPLACE from `# Add core tools` through the final `return tools` of _get_default_tools (verified: data.py:704-712) with:
        core_tools: List[AbstractTool] = [pandas_tool, prophet_tool, ToJsonTool()]
        if self._dataset_router_enabled:
            # FEAT-931: held out of the persistent ToolManager; injected per request on DATA_ANALYSIS only.
            self._deferred_data_tools = core_tools
            return tools

        # Add core tools
        tools.extend(core_tools)

        # Add DatasetManager tools (replaces MetadataTool)
        if self._dataset_manager:
            dm_tools = self._dataset_manager.get_tools()
            tools.extend(dm_tools)

        return tools
```
```python
# occurrences: 1 (verified: grep -c -F 'def _get_python_pandas_tool(self) -> Optional[PythonPandasTool]:' packages/ai-parrot/src/parrot/bots/data.py)
# REPLACE the body of `_get_python_pandas_tool` (verified: data.py:2641-2646) with:
        """Return the active PythonPandasTool: session override, then registered, then deferred."""
        if (session_tool := self._session_pandas_tool_var.get()) is not None:
            return session_tool
        registered = next(
            (tool for tool in self.tool_manager.get_tools() if isinstance(tool, PythonPandasTool)),
            None,
        )
        if registered is not None:
            return registered
        return next((tool for tool in self._deferred_data_tools if isinstance(tool, PythonPandasTool)), None)

# BEFORE — insert above `def _get_python_pandas_tool(self) -> Optional[PythonPandasTool]:`
    def _collect_deferred_data_tools(self) -> List[AbstractTool]:
        """Return the per-request data tool bundle (REPL, Prophet, ToJson, live DatasetManager tools)."""
        bundle: List[AbstractTool] = []
        session_tool = self._session_pandas_tool_var.get()
        for tool in self._deferred_data_tools:
            if session_tool is not None and isinstance(tool, PythonPandasTool):
                bundle.append(session_tool)
            else:
                bundle.append(tool)
        if self._dataset_manager:
            bundle.extend(self._dataset_manager.get_tools())
        return bundle

    @contextlib.contextmanager
    def session_data_tool_scope(self, pandas_tool: Optional[PythonPandasTool]) -> Iterator[None]:
        """Use ``pandas_tool`` as this request's REPL without registering it anywhere (router-enabled agents)."""
        token = self._session_pandas_tool_var.set(pandas_tool)
        try:
            yield
        finally:
            self._session_pandas_tool_var.reset(token)

# occurrences: 1 (verified: grep -c -F 'def _get_prophet_tool(self) -> Optional[ProphetForecastTool]:' packages/ai-parrot/src/parrot/bots/data.py)
# In `_get_prophet_tool` (verified: data.py:3175): FILL IN — same fallback: registered first, then
# self._deferred_data_tools — bounded by "keep Python/Prophet lookup, dataframe synchronization working".
```
**Why this shape**: DatasetManager tools are read live in `_collect_deferred_data_tools()` so an `attach_dm()`
swap is always reflected; only the three stateful tool instances are held. The ContextVar is per agent instance,
so concurrent AgentTalk requests never see each other's session REPL.

```python
# occurrences: 1 (verified: grep -c -F '_GREETING_PATTERNS = re.compile(' packages/ai-parrot/src/parrot/bots/data.py)
# At `_GREETING_PATTERNS = re.compile(` (verified: data.py:1380): keep the existing pattern and
# FILL IN: add `_INTRODUCTION_PATTERNS` + `_ANALYTICAL_TERMS` and extend `_is_conversational_query` so that
# "Hi, my name is Jesus Lara, I'm a developer on TROC and I'm testing this bot, is OK?" and
# "Hello, I'm testing this bot" are True, while "hi, show me sales by month" and "and by month?" are False —
# bounded by spec §7 "Tier 0 regex strictly for greetings/introductions/meta phrases that contain no analytical terms".

# occurrences: 1 (verified: grep -c -F 'def _is_conversational_query(self, question: str) -> bool:' packages/ai-parrot/src/parrot/bots/data.py)
# BEFORE — insert above `def _is_conversational_query(self, question: str) -> bool:` (verified: data.py:1385)
    async def _route_data_tools(
        self,
        question: str,
        *,
        rendered_history: Optional[Sequence[Any]] = None,
        output_mode: Any = None,
        structured_output: Optional[Any] = None,
        client: Any = None,
    ) -> DataRouteDecision:
        """Classify whether this turn requires DatasetManager/REPL tools, non-data tools, or no tools."""
        if structured_output is not None:
            return DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="explicit structured_output")
        if output_mode in self._ROUTER_DATA_MODES:
            return DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="visual/tabular output mode")
        if self._is_conversational_query(question):
            return DataRouteDecision(route=DataToolRoute.CONVERSATIONAL, reason="tier0 pattern")
        llm = client or self._llm
        try:
            result = await asyncio.wait_for(
                llm.invoke(
                    self._build_router_prompt(question, rendered_history),
                    output_type=DataRouteDecision,
                    model=self._dataset_router_model or getattr(llm, "_lightweight_model", None),
                    max_tokens=64,
                    temperature=0.0,
                    use_tools=False,
                ),
                timeout=self._dataset_router_timeout,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — fail open: a data question must never be blocked
            self.logger.warning("dataset router failed open to data_analysis: %s", exc)
            return DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="router error (fail-open)")
        decision = getattr(result, "output", None)
        if not isinstance(decision, DataRouteDecision):
            return DataRouteDecision(route=DataToolRoute.DATA_ANALYSIS, reason="invalid decision (fail-open)")
        self.logger.info("dataset router: route=%s reason=%s", decision.route.value, decision.reason)
        return decision

    def _build_router_prompt(self, question: str, rendered_history: Optional[Sequence[Any]]) -> str:
        """Build the Tier 1 classifier prompt: route definitions, the last 1-2 turn snippets, the question."""
        # FILL IN: short instruction naming the three routes (reuse DataRouteDecision.route's description),
        # then at most the last two rendered turns truncated to ~200 chars each, then the question. State that
        # a short follow-up to an analytical turn ("and by month?") is data_analysis and that any doubt is
        # data_analysis — bounded by spec §7 "Router false negatives".
```
**Why**: the short-circuit order (explicit schema → visual mode → Tier 0 → Tier 1) and the `invoke()` arguments
are fixed by spec Module 3. `asyncio.TimeoutError` is an `Exception`, so the timeout fails open through the same branch.

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py` (CREATE)
```python
"""PandasAgent dataset router — core behaviour (FEAT-931). Provider calls are mocked."""
from __future__ import annotations

import asyncio

import pandas as pd
import pytest

from parrot.bots.data import DataRouteDecision, DataToolRoute, PandasAgent


@pytest.fixture
def sample_sales_df() -> pd.DataFrame:
    return pd.DataFrame({"period": ["2026-11", "2026-12"], "amount": [125000.0, 142500.0]})

# FILL IN: `_agent(df, **kwargs)` helper building a PandasAgent with a fake `_llm` whose `invoke` is an
# AsyncMock — pattern: packages/ai-parrot/tests/bots/test_pandasagent_structured_table.py.


def test_pandas_agent_router_disabled_by_default(sample_sales_df) -> None:
    """Default PandasAgent registers python_repl_pandas + dataset_* tools in tool_manager and holds no deferred tools."""
    # FILL IN


def test_router_enabled_defers_data_tools(sample_sales_df) -> None:
    """dataset_router=True (kwarg and class attribute): tool_manager has no REPL/Prophet/ToJson/dataset_* tools;
    _collect_deferred_data_tools() returns them; _get_python_pandas_tool() and _get_prophet_tool() still resolve;
    attach_dm() and _sync_dataframes_from_dm() still register dataframes on the held REPL."""
    # FILL IN


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question",
    ["Hi, my name is Jesus Lara, I'm testing this bot, is OK?", "what can you do?"],
)
async def test_pandas_agent_router_tier0_is_conversational_without_llm(sample_sales_df, question: str) -> None:
    """Tier 0 returns CONVERSATIONAL with zero invoke() calls."""
    # FILL IN


@pytest.mark.asyncio
async def test_tier0_does_not_capture_analytical_greeting(sample_sales_df) -> None:
    """'hi, show me sales by month' and 'and by month?' reach Tier 1."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_short_circuits_for_schema_and_visual_modes(sample_sales_df) -> None:
    """Explicit structured_output or STRUCTURED_CHART/TABLE/MAP/A2UI → DATA_ANALYSIS with zero invoke() calls."""
    # FILL IN


@pytest.mark.asyncio
async def test_pandas_agent_router_fail_open_on_timeout_and_error(sample_sales_df) -> None:
    """Timeout, an ordinary exception, and an invalid decision all yield DATA_ANALYSIS; CancelledError propagates."""
    # FILL IN


@pytest.mark.asyncio
async def test_router_tier1_arguments_and_history_snippets(sample_sales_df) -> None:
    """Tier 1 calls invoke(output_type=DataRouteDecision, max_tokens=64, temperature=0.0, use_tools=False) on the
    effective client with dataset_router_model (fallback _lightweight_model); the prompt carries the last turns;
    no `history` kwarg is passed."""
    # FILL IN


def test_session_data_tool_scope_overrides_and_restores(sample_sales_df) -> None:
    """Inside session_data_tool_scope(clone) the getter and the collected bundle use the clone; afterwards the
    deferred default is back, on normal exit and on exception; tool_manager is never touched."""
    # FILL IN
```

### FILL IN checklist
- [ ] Typing import extension (`Iterator`, `Sequence`)
- [ ] `_INTRODUCTION_PATTERNS` / `_ANALYTICAL_TERMS` and the `_is_conversational_query` extension
- [ ] `_get_prophet_tool` deferred fallback
- [ ] `_build_router_prompt` body
- [ ] Docstring `Args:` entries for the three new constructor kwargs
- [ ] Test helper and eight test bodies

---

## Acceptance Criteria

- [ ] `from parrot.bots.data import DataToolRoute, DataRouteDecision` works
- [ ] Default `PandasAgent()` registers the same tools as before and makes zero router calls
- [ ] With the router enabled, REPL/Prophet/ToJson/DatasetManager tools are absent from `tool_manager` and available through `_collect_deferred_data_tools()`
- [ ] Tier 0 classifies the spec's self-introduction and "what can you do?" as `CONVERSATIONAL` with no LLM call
- [ ] Timeout / error / invalid decision fail open to `DATA_ANALYSIS`; cancellation propagates
- [ ] `ruff check packages/ai-parrot/src/parrot/bots/data.py` is clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py -q`

---

## Test Specification

See the CREATE block. No provider calls.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`.
2. Verify the Codebase Contract, mark the task `in-progress`, commit only the index.
3. Implement, complete every `FILL IN`, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`.
4. Commit only this task's files; close with `parrot sdd task close TASK-5847 pandas-agent-latency-and-dataset-router verified`.

---

## Completion Note


- Task: TASK-5847
- Feature: pandas-agent-latency-and-dataset-router
- Implementation SHA: 889a1f141a37da8b6743f7df991aaf23cfea599c
- Closed at (UTC): 2026-12-01T21:48:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
