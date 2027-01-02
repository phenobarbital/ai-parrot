"""
PandasAgent.
A specialized agent for data analysis using pandas DataFrames.
"""

from __future__ import annotations
from typing import TYPE_CHECKING, Any, AsyncIterator, ClassVar, Dict, Iterator, List, Literal
from typing import Optional, Sequence, Tuple, Union
import ast
import asyncio
from contextlib import nullcontext
import copy
import functools
import inspect
import json
import re
import time
import uuid
import contextlib
from pathlib import Path
from datetime import datetime, timezone
from string import Template
from contextvars import Context, ContextVar
from dataclasses import dataclass
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict, field_validator
import pandas as pd
from aiohttp import web
from datamodel.parsers.json import json_decoder  # pylint: disable=E0611 # noqa
from navconfig.logging import logging
from ..tools import AbstractTool
from ..tools.dataset_manager import DatasetManager
from ..tools.dataset_manager.tool import _RefreshSnapshotHolder, _refresh_snapshot_holder
from ..tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache, DatasetCachePolicy
from ..datacatalog.catalog import DataCatalog
from ..tools.pythonpandas import PythonPandasTool, ReplTurn
from ..tools.pythonrepl import default_worker_config, resolve_execution_mode
from ..tools.json_tool import ToJsonTool
from ..human.ingress import current_hitl_message, hitl_message_scope
from .agent import BasicAgent
from .base import BaseBot, RequestToolPreparation, with_call_identity
from .mixins.intent_router import IntentRouterMixin
from .abstract import _OUTPUT_BLOCKED_TEXT, measured_turn
from .guardrails.base import GuardrailContext, GuardrailStage
from .internal_call import in_internal_llm_call
from ..registry.capabilities.models import IntentRouterConfig
from ..registry.routing.route_bank import resolve_route_banks
from ..registry.routing.route_labels import OutputShape, get_component_hint, is_inline_component, set_output_shape
from ..models.responses import AIMessage, AgentResponse
from ..models.outputs import OutputMode, StructuredOutputConfig, StructuredChartConfig
from ..outputs.a2ui.emission import finalize_a2ui_response  # FEAT-273
from ..outputs.a2ui.artifacts import attach_structured_artifact
from ..outputs.a2ui.catalog._model import component_model
from ..outputs.a2ui.inline.emitter import emit_inline_component
from ..outputs.a2ui.inline.prompt import build_component_prompt
from ..observability.context import (
    current_memory_key_id,
    current_session_id,
    current_user_id,
)
from ..memory.agent_memory.runtime import (
    bind_memory_exposure,
    bind_memory_scope,
    current_memory_exposure,
    reset_memory_exposure,
    reset_memory_scope,
)
from ..conf import AGENTS_DIR, STATIC_DIR
from ..utils.paths import secure_path
from ..bots.prompts import OUTPUT_SYSTEM_PROMPT
from ..bots.prompts.builder import PromptBuilder
from ..bots.prompts.domain_layers import (
    DATA_INSTRUCTIONS_LAYER,
    DATAFRAME_CONTEXT_LAYER,
    STRICT_GROUNDING_LAYER,
    TOOLLESS_DATA_GROUNDING_LAYER,
)
from parrot_tools.whatif_toolkit import integrate_whatif_toolkit
from parrot_tools.prophetforecast import ProphetForecastTool
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope

# FEAT-197: InfographicRenderResult is imported lazily inside the method
# to avoid circular imports at module load time.
_InfographicRenderResult: Optional[type] = None


def _get_infographic_result_class() -> Optional[type]:
    """Lazy import of InfographicRenderResult (avoids circular deps).

    Does NOT cache the class to avoid stale class-identity issues in test
    environments where sys.modules may be patched between test files.
    """
    try:
        from ..tools.infographic_toolkit import InfographicRenderResult as _cls

        return _cls
    except ImportError:
        return None


# PandasTable/Scalar live in parrot.models.tables (dependency-free) and are
# re-exported here for backward compatibility.
from ..models.tables import PandasTable, Scalar  # noqa: F401, E402

if TYPE_CHECKING:
    from ..tools.repl_worker.protocol import WorkerConfig

logger = logging.getLogger(__name__)


@dataclass
class _AgentRefreshOperation:
    """Private bookkeeping of one PandasAgent ask that consumes refresh snapshots (FEAT-1027).

    The object is shared by reference with child tasks through :data:`_agent_refresh_operation`, so a refresh
    triggered in a child task reaches the owning operation.
    """

    agent: Any
    standalone: bool
    adopting: bool = True
    closed: bool = False
    dirty: bool = False
    staged: Optional[Dict[str, pd.DataFrame]] = None
    last_synced: Optional[Dict[str, pd.DataFrame]] = None


# One ContextVar value per ask; the owner resets it with its token in a ``finally`` block.
_agent_refresh_operation: ContextVar[Optional[_AgentRefreshOperation]] = ContextVar(
    "pandas_agent_refresh_operation", default=None
)


class DatasetResult(BaseModel):
    """A single named dataset in a multi-dataset response.

    Used when a query involves multiple datasources and ``PandasAgentResponse``
    needs to return more than one result table.
    """

    name: str = Field(description="Dataset name or alias")
    variable: str = Field(description="Python variable name holding this DataFrame")
    data: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Records (list of row dicts)",
    )
    shape: Tuple[int, int] = Field(description="(rows, columns)")
    columns: List[str] = Field(default_factory=list, description="Column names")


class SummaryStat(BaseModel):
    """Single summary statistic for a DataFrame column."""

    metric: str = Field(description="Name of the metric, e.g. 'mean', 'max', 'min', 'std'")
    value: float = Field(description="Numeric value of this metric")


class PandasMetadata(BaseModel):
    """Metadata information for PandasAgent responses."""

    model_config = ConfigDict(
        extra="allow",
    )
    shape: Optional[List[int]] = Field(default=None, description="(rows, columns) of the DataFrame")
    columns: Optional[List[str]] = Field(default=None, description="List of DataFrame column names")
    summary_stats: Optional[List[SummaryStat]] = Field(
        default=None,
        description=(
            "Summary statistics as a list of metric/value pairs. " "Example: [{'metric': 'mean', 'value': 12.3}, ...]"
        ),
    )


class PandasAgentResponse(BaseModel):
    """Structured response for PandasAgent operations."""

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "example": {
                "explanation": (
                    "Analysis of sales data shows 3 products exceeding "
                    "the $100 threshold. Product C leads with $150 in sales."
                    " Product A and D also perform well."
                ),
                "data": {"columns": ["store_id", "revenue"], "rows": [["TCTX", 801467.93], ["OMNE", 587654.26]]},
                "metadata": {
                    "shape": [2, 2],
                    "columns": ["id", "value"],
                    "summary_stats": [
                        {"metric": "mean", "value": 550000},
                        {"metric": "max", "value": 1000000},
                        {"metric": "min", "value": 100000},
                    ],
                },
                "data_variable": None,
                "data_variables": None,
            }
        },
    )
    explanation: str = Field(
        description=(
            "Clear, text-based explanation of the analysis performed. "
            "Include insights, findings, and interpretation of the data. "
            "Do NOT embed the full result table here — the table is delivered "
            "separately via 'data'/'data_variable'. A short highlight of a few "
            "rows is acceptable when it aids the narrative."
        )
    )
    data: Optional[PandasTable] = Field(
        default=None,
        description=(
            "Set to null. ALWAYS use `data_variable` instead — the system "
            "retrieves ALL rows automatically. Only populate this field when "
            "the result is a tiny inline table (≤5 rows) not backed by a "
            "variable.\n"
            "Format when used: {'columns': [...], 'rows': [[...], [...], ...]}.\n"
            "CRITICAL: All numeric values in rows MUST be raw numbers. "
            "NEVER include currency symbols ($, €, £), percent signs (%), "
            "thousands separators (commas), or any other formatting. "
            "Return 764539.74 NOT '$764,539.74'. Return 85.3 NOT '85.3%'."
        ),
    )
    data_variable: Optional[str] = Field(
        default=None,
        description=(
            "PREFERRED way to return tabular results: the exact variable name "
            "your executed Python code assigned the result DataFrame to "
            "(e.g. 'result_df'). ALWAYS set this when your code produced a "
            "result DataFrame this turn, regardless of its size — the system "
            "retrieves the full DataFrame from memory automatically. Only "
            "declare variables your executed code actually created. "
            "Use JSON null (not the string 'None' or 'null') when no variable applies."
        ),
    )
    data_variables: Optional[List[str]] = Field(
        default=None,
        description=(
            "List of variable names holding result DataFrames when the response "
            "involves multiple datasets. Each variable is resolved and included "
            "as a separate entry in the response data. Use this instead of "
            "'data_variable' when 2 or more datasets are involved. "
            "Use JSON null when no variables apply; omit null entries from the list."
        ),
    )
    code: Optional[Union[str, Dict[str, Any]]] = Field(
        default=None,
        description="The Python code used for analysis OR the Code generated under request (e.g. JSON definition for a Altair/Vega Chart).",
    )

    @field_validator("data_variable", mode="before")
    @classmethod
    def normalize_data_variable(cls, value: Any) -> Any:
        """Normalize textual nulls without changing actual variable references.

        Args:
            value: Raw variable reference from the structured response.

        Returns:
            None for empty or textual null values, otherwise the original value.
        """
        if isinstance(value, str) and value.strip().lower() in {"", "none", "null"}:
            return None
        return value

    @field_validator("data_variables", mode="before")
    @classmethod
    def normalize_data_variables(cls, value: Any) -> Any:
        """Remove null references while preserving order and type validation.

        Args:
            value: Raw variable list from the structured response.

        Returns:
            References without null entries, or None when none remain.
            Unsupported input types pass through to Pydantic validation.
        """
        value = cls.normalize_data_variable(value)
        if isinstance(value, (list, tuple)):
            normalized = [cls.normalize_data_variable(item) for item in value]
            return [item for item in normalized if item is not None] or None
        return value

    @field_validator("data", mode="before")
    @classmethod
    def parse_data(cls, v):
        """Handle cases where LLM returns stringified JSON for data."""
        if isinstance(v, str):
            with contextlib.suppress(Exception):
                v = json_decoder(v)
        if isinstance(v, pd.DataFrame):
            return PandasTable(columns=[str(c) for c in v.columns.tolist()], rows=v.values.tolist())
        return v

    def to_dataframe(self) -> Optional[pd.DataFrame]:
        if not self.data:
            return pd.DataFrame()
        return pd.DataFrame(self.data.rows, columns=self.data.columns)


# backward-compat alias — canonical definition lives in domain_layers.py
PANDAS_INSTRUCTIONS_LAYER = DATA_INSTRUCTIONS_LAYER


def _build_pandas_prompt_builder() -> PromptBuilder:
    """Create a PromptBuilder for PandasAgent with domain layers."""
    builder = PromptBuilder.default()
    builder.add(DATAFRAME_CONTEXT_LAYER)
    builder.add(STRICT_GROUNDING_LAYER)
    builder.add(DATA_INSTRUCTIONS_LAYER)
    return builder


# --- Map intent detection -------------------------------------------------
# Phrase-based regex tuned to avoid false positives on "mapping", "id map",
# "column map", etc. The `\bmap\b` boundary excludes "mapping". The verb-
# prefix pattern uses a bounded-distance match (up to 40 non-sentence chars)
# so it survives intervening adjectives ("create a really cool map") without
# crossing sentence boundaries.
_MAP_PHRASES: Tuple[re.Pattern, ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(create|show|draw|plot|render|visualize|display|generate|build|make)" r"\b[^.?!]{0,40}\bmap\b",
        r"\b(on|in)\s+(a\s+|an\s+|the\s+)?map\b",
    )
)

# Direct columns guarantee point-marker maps work without inference.
_DIRECT_GEO_COLS: frozenset[str] = frozenset(
    {
        "lat",
        "latitude",
        "lon",
        "lng",
        "long",
        "longitude",
        "geometry",
        "geom",
    }
)

# Indirect columns require >=2 hits to disambiguate from generic IDs.
_INDIRECT_GEO_COLS: frozenset[str] = frozenset(
    {
        "country",
        "state",
        "region",
        "province",
        "county",
        "city",
        "town",
        "address",
        "street",
        "zip",
        "zipcode",
        "postal_code",
        "postcode",
    }
)


def _detect_map_intent(question: str, df: Optional[pd.DataFrame]) -> bool:
    """Return True when the question phrases a map request AND the result
    DataFrame carries enough geographic signal to render one.

    Phrase match alone is not enough — we also require either a direct
    coordinate column (lat/lon) or at least two indirect geo columns
    (e.g. ``city`` + ``country``) to reduce false positives from columns
    named after generic IDs.
    """
    if not isinstance(df, pd.DataFrame) or df.empty:
        return False
    if not any(p.search(question) for p in _MAP_PHRASES):
        return False
    cols = {str(c).lower().strip() for c in df.columns}
    if cols & _DIRECT_GEO_COLS:
        return True
    return len(cols & _INDIRECT_GEO_COLS) >= 2


# --- Output-mode routing (FEAT-224) ---------------------------------------
# Default bilingual (EN/ES) phrase bank for PandasAgent's optional pre-LLM
# output-mode router. Maps user phrasing to the framework-agnostic STRUCTURED_*
# modes the agent already renders (chart: FEAT-215, table: FEAT-218,
# map: FEAT-221). The map route here supersedes the post-execution
# ``_detect_map_intent`` heuristic whenever the router is active.
DEFAULT_OUTPUT_MODE_ROUTES: Dict[str, List[str]] = {
    OutputMode.STRUCTURED_CHART.value: [
        "create a chart",
        "make a bar chart",
        "draw a line chart",
        "plot a pie chart",
        "show this as a graph",
        "visualize the trend",
        "haz una gráfica",
        "crea un gráfico de barras",
        "dibuja una gráfica de líneas",
        "muéstrame un gráfico de pastel",
        "grafica la tendencia",
    ],
    OutputMode.STRUCTURED_TABLE.value: [
        "show as a table",
        "display this in a table",
        "give me a table",
        "list the rows in a table",
        "tabular view",
        "muéstrame una tabla",
        "ponlo en una tabla",
        "dame una tabla",
        "lista los datos en una tabla",
        "vista tabular",
    ],
    OutputMode.STRUCTURED_MAP.value: [
        "show on a map",
        "plot these locations on a map",
        "map the results",
        "render a map",
        "display geographically",
        "muéstralo en un mapa",
        "ubica estos puntos en un mapa",
        "dibuja un mapa",
        "renderiza un mapa",
        "muéstralo geográficamente",
    ],
    "a2ui:KPICard": [
        "show me total worked hours this month",
        "what is the total revenue",
        "give me the KPI for customer retention",
        "how many visits did we get this week",
        "show the average order value",
        "what is our conversion rate",
        "display the monthly sales target progress",
        "give me the key performance indicator for churn",
        "dame las horas trabajadas este mes",
        "cuál es el total de ventas",
        "muéstrame el KPI de retención de clientes",
        "cuántas visitas tuvimos esta semana",
        "dame el valor medio de los pedidos",
        "cuál es nuestra tasa de conversión",
        "muestra el progreso de la meta mensual de ventas",
        "dame el indicador clave de abandono",
    ],
    "a2ui:InfoCard": [
        "tell me about this customer",
        "show a summary of the project",
        "give me the profile for account 42",
        "what details do we have for this employee",
        "summarize the product information",
        "show the key facts about this order",
        "give me an overview of the supplier",
        "display the details for this record",
        "háblame de este cliente",
        "muéstrame un resumen del proyecto",
        "dame el perfil de la cuenta 42",
        "qué detalles tenemos de este empleado",
        "resume la información del producto",
        "muestra los datos clave de este pedido",
        "dame una visión general del proveedor",
        "muestra los detalles de este registro",
    ],
    "a2ui:Timeline": [
        "show the timeline of releases this quarter",
        "when did these events happen",
        "display the project milestones in order",
        "show the history of status changes",
        "give me a chronological view of customer activity",
        "map out the deployment sequence",
        "show the schedule from start to finish",
        "list the product launches over time",
        "muestra la línea de tiempo de lanzamientos de este trimestre",
        "cuándo ocurrieron estos eventos",
        "muestra los hitos del proyecto en orden",
        "muestra el historial de cambios de estado",
        "dame una vista cronológica de la actividad del cliente",
        "detalla la secuencia de despliegue",
        "muestra el calendario de principio a fin",
        "lista los lanzamientos de productos a lo largo del tiempo",
    ],
    "a2ui:Graph": [
        "diagram the approval flow",
        "show the dependencies between services",
        "draw the organization relationships",
        "map the workflow connections",
        "visualize how these systems are linked",
        "show the network of related accounts",
        "create a graph of task dependencies",
        "display the process flow",
        "diagrama el flujo de aprobación",
        "muestra las dependencias entre servicios",
        "dibuja las relaciones de la organización",
        "mapea las conexiones del flujo de trabajo",
        "visualiza cómo están conectados estos sistemas",
        "muestra la red de cuentas relacionadas",
        "crea un grafo de dependencias de tareas",
        "muestra el flujo del proceso",
    ],
}


class DataToolRoute(str, Enum):
    """Per-turn tool-injection route decided by the PandasAgent dataset router."""

    CONVERSATIONAL = "conversational"
    NON_DATA_TOOLS = "non_data_tools"
    DATA_ANALYSIS = "data_analysis"


# Routes answered in prose: ask() drops a requested structured result on these.
_PROSE_ROUTES = frozenset({DataToolRoute.CONVERSATIONAL, DataToolRoute.NON_DATA_TOOLS})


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


class _EndReplSessionArgs(BaseModel):
    """No arguments: the tool acts only on this request's REPL session."""

    model_config = ConfigDict(extra="forbid")


class EndReplSessionTool(AbstractTool):
    """End this REPL session after pending results are read. Temporary variables will be lost."""

    name: str = "end_repl_session"
    description: str = "End this REPL session after pending results are read. Temporary variables will be lost."
    args_schema = _EndReplSessionArgs

    def __init__(self, clone_var: ContextVar[Optional[PythonPandasTool]], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._clone_var = clone_var

    async def _execute(self, **kwargs: Any) -> dict[str, str]:
        """Reject caller arguments and unauthorized contexts. Schedule only the live clone's worker."""
        if kwargs:
            raise ValueError("REPL session is unavailable")
        clone = self._clone_var.get()
        if clone is None or getattr(clone, "_repl_closed", False) or clone.execution_mode != "worker":
            raise ValueError("REPL session is unavailable")
        status = await clone.end_session()
        if status == "no_worker":
            return {"status": "no_worker"}
        return {"status": "scheduled"}


class PandasAgent(IntentRouterMixin, BasicAgent):
    """
    A specialized agent for data analysis using pandas DataFrames.

    Features:
    - Multi-dataframe support
    - Redis caching for data persistence
    - Automatic EDA (Exploratory Data Analysis)
    - DataFrame metadata generation
    - Query source integration
    - File loading (CSV, Excel)
    """

    METADATA_SAMPLE_ROWS = 3
    MAX_RESPONSE_ROWS = 100
    # Tighter tool-calling budget than the Google client's default (15).
    # PandasAgent benefits from failing fast when the LLM gets stuck
    # re-invoking the same fetch/query tool — see Task 2 in the
    # "Completed N tool calls" investigation.
    DEFAULT_MAX_ITERATIONS = 10
    # FEAT-931: opt-in pre-LLM router. Subclasses may set these declaratively; constructor kwargs also work.
    dataset_router: bool = False
    dataset_router_model: Optional[str] = None
    dataset_router_timeout: float = 3.0
    # FEAT-1046: REPL pool settings; kwargs override these, which override parrot.conf (by presence).
    repl_pool_scope: Optional[Literal["turn", "agent"]] = None
    repl_max_workers: Optional[int] = None
    repl_idle_ttl_seconds: Optional[int] = None
    repl_prewarm_workers: Optional[int] = None
    enable_repl_retirement_tool: bool = False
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
    queries: Union[List[str], dict] = None
    # NOTE: _prompt_builder is created per-instance in __init__ (not as a
    # class attribute) because configure() bakes instance identity ($name,
    # $role, $goal) into the builder.  A shared class-level object would
    # only configure for the first instance; every later one silently
    # inherits that identity.

    @classmethod
    def _resolve_repl_settings(cls, kwargs: Dict[str, Any]) -> Tuple[str, "WorkerConfig", Dict[str, str], bool]:
        """Pop and resolve REPL settings from kwargs, class attributes, and global configuration.

        Args:
            kwargs: Mutable constructor keyword arguments. REPL-specific keys are removed in place.

        Returns:
            The pool scope, effective worker configuration, per-setting provenance, and retirement-tool flag.

        Raises:
            ValueError: The scope, worker counts, or idle TTL are invalid.
        """
        from parrot import conf  # noqa: PLC0415

        values: Dict[str, Any] = {}
        sources: Dict[str, str] = {}
        global_values = {
            "repl_pool_scope": conf.PYTHON_REPL_POOL_SCOPE,
            "repl_max_workers": conf.PYTHON_REPL_MAX_WORKERS,
            "repl_idle_ttl_seconds": conf.PYTHON_REPL_IDLE_TTL_SECONDS,
            "repl_prewarm_workers": conf.PYTHON_REPL_PREWARM_WORKERS,
        }
        for setting_name, global_value in global_values.items():
            kwarg_value = kwargs.pop(setting_name, None)
            class_value = getattr(cls, setting_name)
            if kwarg_value is not None:
                values[setting_name] = kwarg_value
                sources[setting_name] = "kwarg"
            elif class_value is not None:
                values[setting_name] = class_value
                sources[setting_name] = "class"
            else:
                values[setting_name] = global_value
                sources[setting_name] = "global"

        scope = values["repl_pool_scope"]
        if scope not in {"turn", "agent"}:
            raise ValueError("repl_pool_scope must be 'turn' or 'agent'")
        for setting_name in ("repl_max_workers", "repl_prewarm_workers"):
            if values[setting_name] < 0:
                raise ValueError(f"{setting_name} must be 0 or greater")
        if values["repl_idle_ttl_seconds"] <= 0:
            raise ValueError("repl_idle_ttl_seconds must be positive")

        worker_updates = {}
        worker_fields = {
            "repl_max_workers": "max_workers",
            "repl_idle_ttl_seconds": "idle_ttl_seconds",
            "repl_prewarm_workers": "prewarm_pool_size",
        }
        for setting_name, worker_field in worker_fields.items():
            if sources[setting_name] != "global":
                worker_updates[worker_field] = values[setting_name]
        worker_config = default_worker_config().model_copy(update=worker_updates)

        retirement_kwarg = kwargs.pop("enable_repl_retirement_tool", None)
        if retirement_kwarg is not None:
            retirement_enabled = bool(retirement_kwarg)
            sources["enable_repl_retirement_tool"] = "kwarg"
        else:
            retirement_enabled = bool(cls.enable_repl_retirement_tool)
            sources["enable_repl_retirement_tool"] = "class"

        return scope, worker_config, sources, retirement_enabled

    def __init__(
        self,
        name: str = "Pandas Agent",
        enable_scenarios: bool = False,
        tools: List[AbstractTool] = None,
        system_prompt: str = None,
        df: Union[
            List[pd.DataFrame], Dict[str, Union[pd.DataFrame, pd.Series, Dict[str, Any]]], pd.DataFrame, pd.Series
        ] = None,
        query: Union[List[str], dict] = None,
        capabilities: str = None,
        generate_eda: bool = True,
        cache_expiration: int = 24,
        temperature: float = 0.0,
        max_iterations: Optional[int] = None,
        output_routing: bool = False,
        output_routing_config: Optional[IntentRouterConfig] = None,
        python_repl_execution_mode: Optional[str] = None,
        python_repl_executor_max_workers: Optional[int] = None,
        dataset_router: bool = False,
        dataset_router_model: Optional[str] = None,
        dataset_router_timeout: Optional[float] = None,
        **kwargs,
    ):
        """
        Initialize PandasAgent.

        Args:
            name: Agent name
            tools: Additional tools beyond default
            system_prompt: Custom system prompt
            df: DataFrame(s) to analyze
            query: QuerySource queries to execute
            capabilities: Agent capabilities description
            generate_eda: Generate exploratory data analysis
            cache_expiration: Cache expiration in hours
            output_routing: When True, activate the pre-LLM embedding-based
                output-mode router (FEAT-224) so the agent auto-selects
                STRUCTURED_CHART/TABLE/MAP from the user's phrasing. Opt-in
                because it lazy-loads a SentenceTransformer (``embeddings``
                extra) and encodes a phrase bank at ``configure()`` time.
            output_routing_config: Optional :class:`IntentRouterConfig` to
                override the default bilingual phrase bank / thresholds. When
                provided, it takes precedence over the ``output_routing`` flag's
                default config (and must set ``enable_output_mode_routing=True``
                to activate).
            python_repl_execution_mode: Forwarded to the internal
                ``PythonPandasTool`` as its ``execution_mode`` — ``"worker"``
                (default, persistent sandboxed worker process) or
                ``"inprocess"`` (escape hatch: generated code runs inside the
                host process, no process isolation/rlimits/SIGKILL deadline;
                see ``PythonREPLTool.__init__``). ``None`` (the default) falls
                through to that tool's own resolution, which reads the
                ``PYTHON_REPL_EXECUTION_MODE`` environment variable
                (fallback ``"worker"``) — so a subclass or caller can pin a
                mode per-agent, per-instance, without touching the deployment
                environment.
            python_repl_executor_max_workers: Forwarded to the internal
                ``PythonPandasTool`` as ``executor_max_workers``. ``None`` (the
                default) auto-sizes the REPL thread pool to the ``WorkerPool``
                capacity (max workers + prewarm), avoiding the "shared executor
                undersized" warning.
            dataset_router: When True (or when the class attribute
                ``dataset_router`` is True), hold the REPL/Prophet/ToJson and
                DatasetManager tools out of the persistent tool registry and
                inject them per request only when the router classifies the
                turn as data analysis (FEAT-931).
            dataset_router_model: Model used by the Tier 1 router call. ``None``
                falls back to the client's lightweight model.
            dataset_router_timeout: Seconds before the Tier 1 router call fails
                open to ``data_analysis``. ``None`` uses the class attribute
                ``dataset_router_timeout`` (3.0 by default); any explicit value,
                3.0 included, overrides it.
            **kwargs: Additional configuration
        """
        # FEAT-931: resolved before anything else — super().__init__() calls _get_default_tools().
        cls = type(self)
        self._dataset_router_enabled: bool = bool(dataset_router or cls.dataset_router)
        self._dataset_router_model: Optional[str] = dataset_router_model or cls.dataset_router_model
        self._dataset_router_timeout: float = (
            dataset_router_timeout if dataset_router_timeout is not None else cls.dataset_router_timeout
        )
        self._deferred_data_tools: List[AbstractTool] = []
        self._session_pandas_tool_var: ContextVar[Optional[PythonPandasTool]] = ContextVar(
            f"pandas_agent_session_repl_{id(self)}", default=None
        )
        # A request's session DatasetManager (see session_dataset_manager_scope), never stored on the shared agent.
        self._session_dataset_manager_var: ContextVar[Optional[DatasetManager]] = ContextVar(
            f"pandas_agent_session_dm_{id(self)}", default=None
        )
        self._output_routing_enabled = output_routing
        self._output_routing_config = output_routing_config
        self._python_repl_execution_mode = python_repl_execution_mode
        self._python_repl_executor_max_workers = python_repl_executor_max_workers
        (
            self._repl_pool_scope,
            self._repl_worker_config,
            self._repl_settings_source,
            self._enable_repl_retirement_tool,
        ) = type(self)._resolve_repl_settings(kwargs)
        self._queries = query or self.queries
        self._capabilities = capabilities
        self._generate_eda = generate_eda
        self._cache_expiration = cache_expiration
        self._enable_scenarios = enable_scenarios
        self._max_iterations = max_iterations if max_iterations is not None else self.DEFAULT_MAX_ITERATIONS

        # Initialize DatasetManager (always create one)
        self._dataset_manager = DatasetManager()
        self._dataset_manager.set_on_change(self._sync_dataframes_from_dm)
        self._dataset_manager.set_repl_locals_getter(self._get_repl_locals)

        # Populate DatasetManager from df= parameter
        if df is not None:
            normalized_dfs, normalized_meta = self._define_dataframe(df)
            for df_name, dataframe in normalized_dfs.items():
                self._dataset_manager.add_dataframe(
                    df_name, dataframe, metadata=normalized_meta.get(df_name), is_active=True  # Active by default
                )

        # Set references for backward compatibility
        self.dataframes = self._dataset_manager.get_active_dataframes()
        self.df_metadata = {
            name: self._build_metadata_entry(name, dataframe) for name, dataframe in self.dataframes.items()
        }

        self.logger = logging.getLogger(__name__)
        self.logger.info("PandasAgent initialized with DataFrames: %s", list(self.dataframes.keys()))
        self.logger.info(
            "PandasAgent REPL settings: scope=%s (%s), max_workers=%s (%s), idle_ttl_seconds=%s (%s), "
            "prewarm_workers=%s (%s), retirement_tool=%s (%s)",
            self._repl_pool_scope,
            self._repl_settings_source["repl_pool_scope"],
            self._repl_worker_config.max_workers,
            self._repl_settings_source["repl_max_workers"],
            self._repl_worker_config.idle_ttl_seconds,
            self._repl_settings_source["repl_idle_ttl_seconds"],
            self._repl_worker_config.prewarm_pool_size,
            self._repl_settings_source["repl_prewarm_workers"],
            self._enable_repl_retirement_tool,
            self._repl_settings_source["enable_repl_retirement_tool"],
        )
        # Initialize base agent (AbstractBot will set chatbot_id).
        # prompt_builder is created per-instance to avoid the mutable
        # class-attribute pitfall (see note above).
        if "prompt_builder" not in kwargs:
            kwargs["prompt_builder"] = _build_pandas_prompt_builder()
        super().__init__(
            name=name,
            system_prompt=system_prompt,
            tools=tools,
            temperature=temperature,
            dataframes=self.dataframes,
            **kwargs,
        )
        if self._enable_scenarios:
            integrate_whatif_toolkit(self)
        self._sync_analysis_tools()
        self.description = "A specialized agent for data analysis using pandas DataFrames"

    def _bound_session_dataset_manager(self) -> Optional[DatasetManager]:
        """Return the session DatasetManager bound to the current request, or ``None``."""
        session_var = self.__dict__.get("_session_dataset_manager_var")
        return session_var.get() if session_var is not None else None

    @property
    def _dataset_manager(self) -> Optional[DatasetManager]:
        """The DatasetManager the current call reads.

        Inside :meth:`session_dataset_manager_scope` this is the request's session DatasetManager; everywhere
        else it is the agent's own. The session value lives in a ContextVar, so concurrent requests on one
        shared agent never read each other's catalog.
        """
        session_dm = self._bound_session_dataset_manager()
        if session_dm is not None:
            return session_dm
        return self.__dict__.get("_agent_dataset_manager")

    @_dataset_manager.setter
    def _dataset_manager(self, dm: Optional[DatasetManager]) -> None:
        """Replace the agent's own DatasetManager; a bound session DatasetManager still wins in its request."""
        self.__dict__["_agent_dataset_manager"] = dm

    #: FEAT-1034 — declarative default for the public catalog snapshot policy. A policy set explicitly on the
    #: agent's DatasetManager (including an explicit disable) wins over this default.
    dataset_cache_policy: DatasetCachePolicy | None = None

    # ── FEAT-1034: shared public catalog snapshots ─────────────────────────

    @property
    def catalog_snapshot_cache(self) -> Optional[CatalogSnapshotCache]:
        """The worker-local snapshot cache this agent owns or borrows, or None (hand it to the polling adapter)."""
        return self.__dict__.get("_catalog_snapshot_cache")

    def _effective_cache_policy(self) -> Optional[DatasetCachePolicy]:
        """Resolve the enabled snapshot policy: the manager's explicit policy first, then the agent default."""
        manager = self.__dict__.get("_agent_dataset_manager")
        explicit = getattr(manager, "dataset_cache_policy", None)
        policy = explicit if explicit is not None else self.dataset_cache_policy
        return policy if isinstance(policy, DatasetCachePolicy) and policy.enabled else None

    def _own_data_catalog(self) -> Optional[DataCatalog]:
        """Return the agent's own manager catalog when it is a real DataCatalog (never a sentinel)."""
        catalog = getattr(self.__dict__.get("_agent_dataset_manager"), "data_catalog", None)
        return catalog if isinstance(catalog, DataCatalog) else None

    def _track_snapshot_job(self, task: "asyncio.Task[Any]") -> None:
        """Keep a strong reference to a background snapshot job until it finishes."""
        jobs = self.__dict__.setdefault("_catalog_snapshot_jobs", set())
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    def borrow_catalog_snapshots(self, owner: PandasAgent) -> bool:
        """Borrow only a compatible owner. Reject a mismatched grant without broadening the caller view.

        Compatibility is the single exact check of :meth:`DataCatalog.is_compatible_with` (same store, TTL and
        grant) plus an equal enabled policy. The borrower keeps its own tools, grants and REPLs: it only reads
        the owner's cache at turn entry and never schedules or drains it.

        Args:
            owner: The startup agent that owns the worker's cache.

        Returns:
            True when the cache was borrowed; False leaves this agent untouched.
        """
        if owner is self or not isinstance(owner, PandasAgent):
            return False
        cache = owner.__dict__.get("_catalog_snapshot_cache")
        if cache is None or owner.__dict__.get("_catalog_snapshot_owner") is not owner:
            return False
        policy = self._effective_cache_policy()
        if policy is None or policy != owner._effective_cache_policy():
            return False
        mine, theirs = self._own_data_catalog(), owner._own_data_catalog()
        if mine is None or theirs is None or not mine.is_compatible_with(theirs):
            return False
        mine.share_metadata_from(theirs)
        previous = self.__dict__.get("_catalog_snapshot_cache")
        if previous is not None and previous is not cache and self.__dict__.get("_catalog_snapshot_owner") is self:
            self._retire_catalog_snapshots(previous)  # a preconfigured instance built its own cache first
        self.__dict__["_catalog_snapshot_cache"] = cache
        self.__dict__["_catalog_snapshot_owner"] = owner
        self._pin_policy_on_manager(policy)
        return True

    def _pin_policy_on_manager(self, policy: DatasetCachePolicy) -> None:
        """Pin the trusted policy on the agent's own manager so every identity uses the same revisions."""
        manager = self.__dict__.get("_agent_dataset_manager")
        if isinstance(manager, DatasetManager):
            manager.dataset_cache_policy = policy

    def _retire_catalog_snapshots(self, cache: CatalogSnapshotCache) -> None:
        """Drain an orphaned owned cache from synchronous code (no-op without a running loop)."""
        for key in ("_catalog_snapshot_loading", "_catalog_snapshot_due"):
            task = self.__dict__.pop(key, None)
            if task is not None and not task.done():
                task.cancel()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._track_snapshot_job(loop.create_task(cache.close()))

    async def _start_catalog_snapshots(self) -> None:
        """Become the startup owner of one cache when the policy is enabled; preload once when configured."""
        if self.__dict__.get("_catalog_snapshot_cache") is not None:
            return  # repeated configuration, or a borrower that already holds the owner's cache
        policy = self._effective_cache_policy()
        if policy is None or self._own_data_catalog() is None:
            return
        self._pin_policy_on_manager(policy)
        self.__dict__["_catalog_snapshot_cache"] = CatalogSnapshotCache(policy)
        self.__dict__["_catalog_snapshot_owner"] = self
        if policy.preload:
            await self._publish_catalog_snapshots()

    async def _owner_load(self, cache: CatalogSnapshotCache) -> None:
        """Publish public versions with the owner's own manager. Runs in a clean context, never a request's.

        The whole shared cold load is bounded by the policy's positive ``load_timeout_seconds``.
        The owner is marked primed when the load returns, whether or not any waiter is still
        there. A timeout, raised error or cancellation leaves it unprimed so the next adoption
        retries. The cache handles resolution and per-entry fetch errors itself, so those do not
        raise here. Errors are logged here by type only, because no waiter may be left to
        retrieve them.
        """
        manager = self.__dict__.get("_agent_dataset_manager")
        if manager is None:
            return  # a missing owner manager leaves the cache unprimed and retryable

        async def load() -> None:
            """Resolve the public view, then finish the loads it started."""
            await cache.refresh(manager)
            await cache.run_due()

        try:
            await asyncio.wait_for(load(), cache.policy.load_timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - a failed or timed-out load leaves the lazy path intact
            self.logger.warning("Catalog snapshot load failed: %s", type(exc).__name__)
        else:
            self.__dict__["_catalog_snapshot_primed"] = True

    async def _publish_catalog_snapshots(self) -> None:
        """Run (or join) the owner's single load in a context free of request credentials.

        Waiters are shielded: cancelling one waiter never cancels the shared owner task.
        A cancelled, failed or timed-out owner load is logged and leaves waiters on the lazy path.
        Only joining an existing live owner task records ``snapshot_wait_ms`` on the active turn
        recorder, as monotonic elapsed milliseconds; starting the load records nothing.
        """
        owner = self.__dict__.get("_catalog_snapshot_owner")
        cache = self.__dict__.get("_catalog_snapshot_cache")
        if owner is None or cache is None:
            return  # a missing owner leaves the lazy fallback intact
        loading = owner.__dict__.get("_catalog_snapshot_loading")
        joined = loading is not None and not loading.done()
        if not joined:
            loading = asyncio.get_running_loop().create_task(owner._owner_load(cache), context=Context())
            owner.__dict__["_catalog_snapshot_loading"] = loading
            owner._track_snapshot_job(loading)
        wait_started_ns: Optional[int] = None
        recorder = None
        if joined:
            from parrot.observability.turn import current_turn_recorder

            recorder = current_turn_recorder()
            if recorder is not None:
                wait_started_ns = time.perf_counter_ns()
        try:
            await asyncio.shield(loading)
        except asyncio.CancelledError:
            if not loading.cancelled() or asyncio.current_task().cancelling():
                raise  # this waiter was cancelled, whatever happened to the owner task
            self.logger.warning("Catalog snapshot load was cancelled; sessions stay lazy until the next retry")
        finally:
            if wait_started_ns is not None and recorder is not None:
                # Record only when this call actually suspended on the live owner task.
                recorder.add("snapshot_wait_ms", (time.perf_counter_ns() - wait_started_ns) / 1_000_000)

    def _kick_catalog_due_check(self, policy: DatasetCachePolicy) -> None:
        """Start at most one owner ``run_due`` in a clean context when no scheduler polls. Zero disables it."""
        owner = self.__dict__.get("_catalog_snapshot_owner")
        cache = self.__dict__.get("_catalog_snapshot_cache")
        if owner is None or cache is None or policy.refresh_interval == 0:
            return
        running = owner.__dict__.get("_catalog_snapshot_due")
        if running is not None and not running.done():
            return
        task = asyncio.get_running_loop().create_task(cache.run_due(), context=Context())
        owner.__dict__["_catalog_snapshot_due"] = task
        owner._track_snapshot_job(task)

    async def _close_catalog_snapshots(self) -> None:
        """Drain the cache and its jobs when this agent owns them; a borrower only drops its reference."""
        cache = self.__dict__.pop("_catalog_snapshot_cache", None)
        owner = self.__dict__.pop("_catalog_snapshot_owner", None)
        if cache is None or owner is not self:
            return
        jobs = [task for task in list(self.__dict__.get("_catalog_snapshot_jobs", ())) if not task.done()]
        for task in jobs:
            task.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        self.__dict__.pop("_catalog_snapshot_loading", None)
        self.__dict__.pop("_catalog_snapshot_due", None)
        await cache.close()

    async def cleanup(self) -> None:
        """Drain an owned snapshot cache, then run the inherited cleanup. A borrower never terminates refresh."""
        try:
            await self._close_catalog_snapshots()
        finally:
            try:
                # Close each root pandas tool once (router agents hold theirs in _deferred_data_tools).
                # Session clones belong to their turn; a failed close must not skip the inherited cleanup.
                root_tools = set()
                for tool in self.tool_manager.get_tools():
                    if isinstance(tool, PythonPandasTool):
                        root_tools.add(tool)
                for tool in self._deferred_data_tools:
                    if isinstance(tool, PythonPandasTool):
                        root_tools.add(tool)
                for tool in root_tools:
                    try:
                        await tool.aclose()
                    except Exception as exc:
                        self.logger.warning(
                            "Failed to close root PythonPandasTool '%s' during cleanup: %s",
                            tool.name,
                            exc,
                            exc_info=True,
                        )
            finally:
                await super().cleanup()

    async def _adopt_catalog_snapshots(self, manager: DatasetManager) -> None:
        """Adopt exact public versions into a private manager, then synchronize its REPL.

        Runs after the caller's view, descriptor sync and PBAC, inside the bound scope. The cold load is awaited
        here (async entry) without request credentials; the synchronous scope entry does no I/O.
        """
        cache = self.__dict__.get("_catalog_snapshot_cache")
        policy = self._effective_cache_policy()
        if cache is None or policy is None or not isinstance(manager, DatasetManager):
            return
        if manager.dataset_cache_policy is None:
            manager.dataset_cache_policy = policy
        owner = self.__dict__.get("_catalog_snapshot_owner")
        if owner is None:
            return  # a missing owner leaves the manager lazy; nothing can be published
        if not owner.__dict__.get("_catalog_snapshot_primed"):
            await self._publish_catalog_snapshots()
        self._kick_catalog_due_check(policy)
        before = {name: id(entry._df) for name, entry in manager._datasets.items()}
        await manager.seed_public_snapshot(cache)
        if before != {name: id(entry._df) for name, entry in manager._datasets.items()}:
            manager._notify_change()

    @staticmethod
    def _pin_snapshots(manager: Optional[DatasetManager]) -> None:
        """Count one operation holding the manager's adopted versions."""
        if manager is not None:
            manager.__dict__["_snapshot_pins"] = int(manager.__dict__.get("_snapshot_pins", 0)) + 1

    @staticmethod
    def _release_snapshots(manager: Optional[DatasetManager]) -> None:
        """Release one pin; the last one drops unchanged seeds so the next turn sees a refresh or a revocation."""
        if manager is None:
            return
        remaining = max(0, int(manager.__dict__.get("_snapshot_pins", 0)) - 1)
        manager.__dict__["_snapshot_pins"] = remaining
        if remaining == 0:
            manager.release_public_snapshots()

    async def _build_direct_mirror(self, own: DatasetManager) -> DatasetManager:
        """Build a private per-call manager for a direct (sessionless) call with fresh authorization."""
        mirror = DatasetManager(
            df_prefix=getattr(own, "df_prefix", "df"),
            generate_guide=getattr(own, "generate_guide", False),
            include_summary_stats=getattr(own, "include_summary_stats", False),
            auto_detect_types=getattr(own, "auto_detect_types", True),
            policy_guard=getattr(own, "_policy_guard", None),
            dataplane_guard=getattr(own, "_dataplane_guard", None),
            usage_rules=getattr(own, "_usage_rules", None),
            expose_admin_tools=getattr(own, "expose_admin_tools", False),
            data_catalog=own.data_catalog,
        )
        mirror.dataset_cache_policy = own.dataset_cache_policy
        query_loader = getattr(own, "_query_loader", None)
        if query_loader is not None:
            mirror.set_query_loader(query_loader)
        mirror._redis_owner = own
        for name, entry in own._datasets.items():
            if name in own._semantic_bindings:
                continue  # bound (private) entries are never shared with another caller
            if not (entry.metadata or {}).get("catalog_entry_id"):
                mirror._datasets[name] = entry  # agent-level datasets stay visible to direct calls
        if own._semantic_toolkit is not None:
            mirror.set_semantic_toolkit(own._semantic_toolkit, connections=own._semantic_connections)
        for alias, requirement in own._semantic_requirements.items():
            mirror._semantic_requirements[alias] = own._semantic_requirement_copy(requirement)
        mirror._semantic_aliases.update(own._semantic_aliases)
        await mirror.load_catalog()
        return mirror

    @contextlib.asynccontextmanager
    async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:
        """Scope one call before the snapshot-policy check; pin adopted versions only when snapshots are enabled.

        A bound session manager (scoped chat) is used in place. A direct call gets a private mirror manager
        and REPL clone when the agent declares a catalog and either uses snapshot caching or declares semantic
        requirements, so concurrent direct calls never share rows, bound frames or REPL state. Other catalog
        agents keep using their own manager, so fetched and runtime-added datasets persist between calls. Redirects, scope and pins unwind in
        ``finally`` on every exit path, including cancellation.
        """
        policy = self._effective_cache_policy()
        own = self.__dict__.get("_agent_dataset_manager")
        cache = self.__dict__.get("_catalog_snapshot_cache")
        snapshots = cache is not None and policy is not None
        session_dm = self._bound_session_dataset_manager()
        async with contextlib.AsyncExitStack() as scope:
            if session_dm is not None:
                manager = session_dm  # borrowed outer binding: no clone created or closed here
            else:
                if (
                    not isinstance(own, DatasetManager)
                    or self._own_data_catalog() is None
                    or not (snapshots or own._semantic_requirements)
                ):
                    yield
                    return
                manager = await self._build_direct_mirror(own)
                scope.enter_context(self.session_dataset_manager_scope(manager))
                shared_tool = self._get_python_pandas_tool()
                if shared_tool is not None:
                    turn = ReplTurn(shared_tool, manager)
                    clone = await scope.enter_async_context(turn)
                    scope.enter_context(self.session_data_tool_scope(clone))
                    if not self._dataset_router_enabled:
                        scope.enter_context(shared_tool.redirect_to(clone))
                    turn._install_hooks(self._sync_dataframes_from_dm)
            if not snapshots:
                yield
                return
            self._pin_snapshots(manager)
            try:
                await self._adopt_catalog_snapshots(manager)
                yield
            finally:
                self._release_snapshots(manager)

    @contextlib.contextmanager
    def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:
        """Use ``dm`` as this request's DatasetManager without attaching it to the shared agent.

        Every read of ``self._dataset_manager``, ``self.dataframes`` and ``self.df_metadata`` in the current
        context (the per-request data tool bundle, the prompt catalog, Prophet, drained artifacts) reads ``dm``
        until the block exits; other requests keep their own. The ``dataset_*`` tools already registered from
        the agent's own DatasetManager are served by ``dm`` too. The caller wires ``dm``'s change callbacks.
        Nothing on the shared agent is written while ``dm`` is bound, so exit only unbinds it, unless
        :meth:`attach_dm` replaced the agent's own DatasetManager meanwhile: then the agent-level state is
        synced from the new one.

        Args:
            dm: The session-scoped DatasetManager for this request.

        Yields:
            ``dm``.
        """
        own_dm = self.__dict__.get("_agent_dataset_manager")
        token = self._session_dataset_manager_var.set(dm)
        redirect = (
            own_dm._redirect_tools(dm)
            if isinstance(own_dm, DatasetManager) and own_dm is not dm
            else contextlib.nullcontext()
        )
        try:
            with redirect:
                yield dm
        finally:
            self._session_dataset_manager_var.reset(token)
            if self.__dict__.get("_agent_dataset_manager") is not own_dm:
                try:
                    self._sync_dataframes_from_dm()
                except Exception:  # the sync must never mask the request's own outcome
                    self.logger.warning(
                        "Could not sync agent '%s' from its replaced DatasetManager.", self.name, exc_info=True
                    )

    @property
    def dataframes(self) -> Dict[str, pd.DataFrame]:
        """The active DataFrames the current call sees.

        Inside :meth:`session_dataset_manager_scope` these are the bound session DatasetManager's active frames;
        elsewhere the agent's own mirror, rebuilt by :meth:`_sync_dataframes_from_dm`. Concurrent requests on one
        shared agent never read each other's frames.
        """
        session_dm = self._bound_session_dataset_manager()
        if session_dm is not None:
            return session_dm.get_active_dataframes()
        return self.__dict__.setdefault("_agent_dataframes", {})

    @dataframes.setter
    def dataframes(self, value: Optional[Dict[str, pd.DataFrame]]) -> None:
        """Replace the agent's own mirror; a bound session DatasetManager still wins in its request."""
        self.__dict__["_agent_dataframes"] = value if value is not None else {}

    @property
    def df_metadata(self) -> Dict[str, Dict[str, Any]]:
        """Metadata for :attr:`dataframes`: built per read inside a session scope, else the agent's own mirror."""
        session_dm = self._bound_session_dataset_manager()
        if session_dm is not None:
            return {
                name: self._build_metadata_entry(name, dataframe)
                for name, dataframe in session_dm.get_active_dataframes().items()
            }
        return self.__dict__.setdefault("_agent_df_metadata", {})

    @df_metadata.setter
    def df_metadata(self, value: Optional[Dict[str, Dict[str, Any]]]) -> None:
        """Replace the agent's own metadata mirror."""
        self.__dict__["_agent_df_metadata"] = value if value is not None else {}

    def attach_dm(self, dm: DatasetManager) -> None:
        """
        Attach a DatasetManager to this agent.

        The DatasetManager provides the data catalog. Active datasets
        will be registered to PythonPandasTool when the agent is configured.
        This replaces the agent's own DatasetManager for every caller; to
        give one request a session DatasetManager on a shared agent, use
        :meth:`session_dataset_manager_scope` instead. Called inside such a
        scope, the sync is deferred to the scope's exit.

        Args:
            dm: DatasetManager instance
        """
        self._dataset_manager = dm
        # Auto-sync when DatasetManager mutates (fetch, activate, deactivate)
        dm.set_on_change(self._sync_dataframes_from_dm)
        dm.set_repl_locals_getter(self._get_repl_locals)
        # Sync current state (a bound session DatasetManager would be read instead; the scope syncs on exit)
        if self._bound_session_dataset_manager() is None:
            self._sync_dataframes_from_dm()

    def _sync_dataframes_from_dm(self) -> None:
        """Sync active datasets from DatasetManager to PythonPandasTool and internal state.

        With a session DatasetManager bound (:meth:`session_dataset_manager_scope`) only the request's own REPL
        is written: ``dataframes``, ``df_metadata``, Prophet and the prompt catalog read the bound DatasetManager
        per call, and the shared tools and mirrors belong to every other request.
        """
        if not self._dataset_manager:
            return

        refresh_op = self._current_refresh_operation()
        if refresh_op is not None and refresh_op.staged is None:
            # FEAT-1027: inside a refresh operation the change callback is routed through the operation policy.
            self._on_refresh_change(refresh_op)
            return
        active_dfs = refresh_op.staged if refresh_op is not None else self._dataset_manager.get_active_dataframes()

        # Diagnostic: surface exactly what is being synced into the REPL so an
        # empty/wrong-grain loaded frame (e.g. df10 with 0 rows) is visible in
        # the logs instead of silently misleading the LLM.
        if self.logger.isEnabledFor(logging.DEBUG):
            _alias = self._dataset_manager._get_alias_map()
            _summary = (
                ", ".join(f"{name}(alias={_alias.get(name, '?')}, shape={df.shape})" for name, df in active_dfs.items())
                or "<none loaded>"
            )
            self.logger.debug("Syncing %d active DataFrame(s) to REPL: %s", len(active_dfs), _summary)
            # Warn on loaded-but-empty frames — the prime suspect for the LLM
            # running pandas that returns nothing.
            for name, df in active_dfs.items():
                if df.empty:
                    self.logger.warning(
                        "Loaded dataset '%s' (alias=%s) is EMPTY (shape=%s) — "
                        "the LLM will get no data from it via the pandas tool.",
                        name,
                        _alias.get(name, "?"),
                        df.shape,
                    )

        # Get stable alias map from DatasetManager so REPL aliases
        # match what list_datasets advertises (based on registration
        # order of ALL datasets, not just loaded ones).
        alias_map = self._dataset_manager._get_alias_map()

        if self._bound_session_dataset_manager() is not None:
            # Session scope: only a request-local REPL, never the shared one (no session REPL = nothing to write).
            if (session_tool := self._session_pandas_tool_var.get()) is not None:
                session_tool.register_dataframes(active_dfs, alias_map=alias_map)
            return

        # Update agent's dataframes reference
        self.dataframes = active_dfs

        # Rebuild metadata for active datasets
        self.df_metadata = {name: self._build_metadata_entry(name, df) for name, df in active_dfs.items()}

        # Register to PythonPandasTool
        if pandas_tool := self._get_python_pandas_tool():
            pandas_tool.register_dataframes(active_dfs, alias_map=alias_map)

        # Sync ProphetForecastTool
        self._sync_prophet_tool()

        # Regenerate system prompt with updated DataFrame info
        self._define_prompt()

    # ── FEAT-1027: refresh-snapshot adoption for non-streaming ask ─────────

    def _refresh_active_count(self) -> int:
        """Return how many standalone (no session manager) refresh operations are active on this agent."""
        return int(self.__dict__.get("_refresh_active_ops", 0))

    def _current_refresh_operation(self) -> Optional[_AgentRefreshOperation]:
        """Return this agent's live refresh operation in the current context, or None."""
        operation = _agent_refresh_operation.get()
        if operation is None or operation.agent is not self or operation.closed:
            return None
        return operation

    def _plan_refresh_frames(
        self, operation: _AgentRefreshOperation
    ) -> Optional[Tuple[Dict[str, pd.DataFrame], List[str]]]:
        """Decide which frames the REPL and mirror receive for the operation's pinned versions.

        Standalone overlapping operations share one REPL, so while another operation holds rows only a
        first version (or a changed set of names) is published; existing datasets keep the version the
        REPL already serves until the agent is idle again.

        Args:
            operation: The operation whose pinned frames are read.

        Returns:
            ``(frames, names_to_copy)``, or None when synchronization is deferred (the pending flag is set).
        """
        manager = self._dataset_manager
        live = manager.get_active_dataframes()
        bound = {name for name, _entry, _binding in manager.iter_bound_entries()}
        # shortcut: overlapping standalone operations retain the versions the REPL already serves
        # until the agent is idle again; revisit if per-operation REPL isolation becomes affordable.
        if not (operation.standalone and self._refresh_active_count() > 1):
            return dict(live), [name for name in live if name in bound]
        mirror = self.__dict__.get("_agent_dataframes") or {}
        fresh = [name for name in live if name not in mirror]
        removed = [name for name in mirror if name not in live]
        if not fresh and not removed:
            self.__dict__["_refresh_sync_pending"] = True
            return None
        frames = {name: (mirror[name] if name in mirror else live[name]) for name in live}
        return frames, [name for name in fresh if name in bound]

    def _copy_frames(self, frames: Dict[str, pd.DataFrame], names: Sequence[str]) -> Dict[str, pd.DataFrame]:
        """Return ``frames`` with ``names`` deep-copied when the REPL shares this process.

        Worker mode already receives an Arrow copy, so nothing is copied for it. The shared service frame is
        never mutated by REPL code because the in-process REPL only ever sees the copy.
        """
        staged = dict(frames)
        if names and resolve_execution_mode(self._python_repl_execution_mode) == "inprocess":
            for name in names:
                staged[name] = copy.deepcopy(frames[name])
        return staged

    def _register_refresh_frames(self, operation: _AgentRefreshOperation, staged: Dict[str, pd.DataFrame]) -> None:
        """Run one synchronization that consumes ``staged`` instead of the live frames."""
        operation.staged = staged
        try:
            self._sync_dataframes_from_dm()
        finally:
            operation.staged = None
        operation.last_synced = dict(self._dataset_manager.get_active_dataframes())
        if operation.standalone:
            # Rows held by another operation keep the REPL behind the newest version until idle.
            self.__dict__["_refresh_sync_pending"] = self._refresh_active_count() > 1

    def _on_refresh_change(self, operation: _AgentRefreshOperation) -> None:
        """Handle the DatasetManager change callback inside a refresh operation.

        During adoption only a flag is recorded: the deep copy runs asynchronously once the scope is entered
        (:meth:`_adopt_refresh_into_repl`). An explicit refresh in the running operation performs one
        synchronization right away; its copy is made inline because the callback is synchronous.
        """
        if not operation.adopting:
            live = self._dataset_manager.get_active_dataframes()
            last = operation.last_synced
            if last is not None and last.keys() == live.keys() and all(last[name] is live[name] for name in live):
                return  # the same pinned frames were already synchronized: one refresh, one sync
        if operation.standalone:
            self.__dict__["_refresh_sync_pending"] = True
        if operation.adopting:
            operation.dirty = True
            return
        plan = self._plan_refresh_frames(operation)
        if plan is None:
            return
        frames, names = plan
        self._register_refresh_frames(operation, self._copy_frames(frames, names))

    async def _adopt_refresh_into_repl(self, operation: _AgentRefreshOperation) -> None:
        """Synchronize the consumer after the operation pinned its snapshots.

        The first idle operation adopts (it finds the pending flag or its own adoption flag set); overlapping
        operations reuse what the REPL already serves and never wait. A failure leaves the pending flag set so
        the next operation retries, and propagates to the caller.
        """
        operation.adopting = False
        pending = operation.standalone and bool(self.__dict__.get("_refresh_sync_pending", False))
        if not (operation.dirty or pending):
            return
        plan = self._plan_refresh_frames(operation)
        if plan is None:
            return
        frames, names = plan
        copies = await asyncio.to_thread(self._copy_frames, frames, names) if names else dict(frames)
        # Other operations may have started during the copy: plan again against the current state.
        replanned = self._plan_refresh_frames(operation)
        if replanned is None:
            return
        frames2, names2 = replanned
        reusable = [name for name in names2 if name in names and frames.get(name) is frames2[name]]
        staged = dict(frames2)
        for name in reusable:
            staged[name] = copies[name]
        redo = [name for name in names2 if name not in reusable]
        if redo:
            staged.update(self._copy_frames({name: frames2[name] for name in redo}, redo))
        self._register_refresh_frames(operation, staged)
        operation.dirty = False

    def _start_refresh_operation(self) -> Optional[_AgentRefreshOperation]:
        """Create and count a new refresh operation, or return None when none is needed.

        None means a live operation of this agent already covers the current context (nested ask) or the
        DatasetManager has no managed datasets. Standalone operations (no session manager bound) are counted
        privately on the agent; :meth:`_finish_refresh_operation` always releases the count.
        """
        manager = self._dataset_manager
        if (
            self._current_refresh_operation() is not None
            or not isinstance(manager, DatasetManager)
            or not any(manager.iter_bound_entries())
        ):
            return None
        operation = _AgentRefreshOperation(agent=self, standalone=self._bound_session_dataset_manager() is None)
        if operation.standalone:
            self.__dict__["_refresh_active_ops"] = self._refresh_active_count() + 1
        return operation

    def _finish_refresh_operation(self, operation: _AgentRefreshOperation) -> None:
        """Close ``operation`` and release its standalone count (idempotent)."""
        if operation.closed:
            return
        operation.closed = True
        if operation.standalone:
            self.__dict__["_refresh_active_ops"] = max(0, self._refresh_active_count() - 1)

    @contextlib.asynccontextmanager
    async def _refresh_operation(self) -> AsyncIterator[None]:
        """Cover one ask with a refresh-snapshot operation when its DatasetManager has managed datasets.

        Nested asks of the same agent (for example the HITL recursion) reuse the outer operation. The count and
        the ContextVar are always released, whatever way the block exits.
        """
        operation = self._start_refresh_operation()
        if operation is None:
            yield
            return
        token = _agent_refresh_operation.set(operation)
        try:
            async with self._dataset_manager.refresh_snapshot_scope():
                await self._adopt_refresh_into_repl(operation)
                yield
        finally:
            self._finish_refresh_operation(operation)
            _agent_refresh_operation.reset(token)

    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:
        """Return Agent-specific tools."""
        # ``agent_id`` can arrive straight from an HTTP payload, so it is
        # validated and checked for containment under STATIC_DIR *before* it
        # touches the filesystem (see parrot.utils.paths.secure_path).
        report_dir = secure_path(STATIC_DIR, self.agent_id, "documents", name="agent_id")
        report_dir.mkdir(parents=True, exist_ok=True)
        if not tools:
            tools = []

        # PythonPandasTool (dataframes will be registered via register_dataframes)
        pandas_tool = PythonPandasTool(
            dataframes=None,
            generate_guide=True,
            include_summary_stats=False,
            include_sample_data=False,
            sample_rows=2,
            report_dir=report_dir,
            # None here is a no-op — PythonREPLTool.resolve_execution_mode()
            # falls back to PYTHON_REPL_EXECUTION_MODE / "worker" exactly as
            # before. Only a caller passing `python_repl_execution_mode=` to
            # PandasAgent.__init__ changes behaviour.
            execution_mode=self._python_repl_execution_mode,
            executor_max_workers=self._python_repl_executor_max_workers,
            worker_config=self._repl_worker_config,
        )

        # Prophet forecasting tool: one shared instance that resolves each call's frames through _prophet_context.
        prophet_tool = ProphetForecastTool(
            dataframes=self.dataframes,
            alias_map=self._get_dataframe_alias_map(),
            context_provider=self._prophet_context,
        )
        prophet_tool.description = (
            "Forecast future values for a time series using Facebook Prophet. "
            "Specify the dataframe, date column, value column, forecast horizon, and frequency."
        )
        core_tools: List[AbstractTool] = [pandas_tool, prophet_tool, ToJsonTool()]
        if getattr(self, "_enable_repl_retirement_tool", False) and pandas_tool.execution_mode == "worker":
            core_tools.append(EndReplSessionTool(clone_var=self._session_pandas_tool_var))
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

    def _define_dataframe(
        self,
        df: Union[
            List[pd.DataFrame], Dict[str, Union[pd.DataFrame, pd.Series, Dict[str, Any]]], pd.DataFrame, pd.Series
        ],
    ) -> tuple[Dict[str, pd.DataFrame], Dict[str, Dict[str, Any]]]:
        """
        Normalize dataframe input to dictionary format and build metadata.

        Returns:
            Tuple containing:
                - Dictionary mapping names to DataFrames
                - Dictionary mapping names to metadata dictionaries
        """
        dataframes: Dict[str, pd.DataFrame] = {}
        metadata: Dict[str, Dict[str, Any]] = {}

        if isinstance(df, pd.DataFrame):
            dataframes["df1"] = df
            metadata["df1"] = self._build_metadata_entry("df1", df)
        elif isinstance(df, pd.Series):
            dataframe = pd.DataFrame(df)
            dataframes["df1"] = dataframe
            metadata["df1"] = self._build_metadata_entry("df1", dataframe)
        elif isinstance(df, list):
            for i, dataframe in enumerate(df):
                dataframe = self._ensure_dataframe(dataframe)
                df_name = f"df{i + 1}"
                dataframes[df_name] = dataframe.copy()
                metadata[df_name] = self._build_metadata_entry(df_name, dataframe)
        elif isinstance(df, dict):
            for df_name, payload in df.items():
                dataframe, df_metadata = self._extract_dataframe_payload(payload)
                dataframes[df_name] = dataframe
                metadata[df_name] = self._build_metadata_entry(df_name, dataframe, df_metadata)
        else:
            raise ValueError(f"Expected pandas DataFrame or compatible structure, got {type(df)}")

        return dataframes, metadata

    def _extract_dataframe_payload(
        self, payload: Union[pd.DataFrame, pd.Series, Dict[str, Any]]
    ) -> tuple[pd.DataFrame, Optional[Dict[str, Any]]]:
        """Extract dataframe and optional metadata from payload."""
        metadata = None

        if isinstance(payload, dict) and "data" in payload:
            dataframe = self._ensure_dataframe(payload["data"])
            metadata = payload.get("metadata")
        else:
            dataframe = self._ensure_dataframe(payload)

        return dataframe.copy(), metadata

    def _ensure_dataframe(self, value: Any) -> pd.DataFrame:
        """Ensure the provided value is converted to a pandas DataFrame."""
        if isinstance(value, pd.DataFrame):
            return value
        if isinstance(value, pd.Series):
            return value.to_frame()
        raise ValueError(f"Expected pandas DataFrame or Series, got {type(value)}")

    def _build_metadata_entry(
        self, name: str, df: pd.DataFrame, metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Build normalized metadata entry for a dataframe.

        KEY CHANGE: No longer generates EDA summary here.
        EDA is generated dynamically by MetadataTool when requested.
        """
        row_count, column_count = df.shape

        # Basic metadata structure - EDA removed
        entry: Dict[str, Any] = {
            "name": name,
            "description": "",
            "shape": {"rows": int(row_count), "columns": int(column_count)},
            "row_count": int(row_count),
            "column_count": int(column_count),
            "memory_usage_mb": float(df.memory_usage(deep=True).sum() / 1024 / 1024),
            "columns": {},
            "sample_data": self._build_sample_rows(df),
        }

        # Extract user-provided metadata
        provided_description = None
        provided_sample_data = None
        column_metadata: Dict[str, Any] = {}

        if isinstance(metadata, dict):
            provided_description = metadata.get("description")
            if isinstance(metadata.get("sample_data"), list):
                provided_sample_data = metadata["sample_data"]

            if isinstance(metadata.get("columns"), dict):
                column_metadata = metadata["columns"]
            else:
                column_metadata = {key: value for key, value in metadata.items() if key in df.columns}

        # Build column metadata
        for column in df.columns:
            column_info = column_metadata.get(column)
            entry["columns"][column] = self._build_column_metadata(column, df[column], column_info)

        # Set description and samples
        entry["description"] = provided_description or f"Columns available in '{name}'"
        if provided_sample_data is not None:
            entry["sample_data"] = provided_sample_data

        return entry

    @staticmethod
    def _build_column_metadata(
        column_name: str, series: pd.Series, metadata: Optional[Union[str, Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Normalize metadata for a single column."""
        if isinstance(metadata, str):
            column_meta: Dict[str, Any] = {"description": metadata}
        elif isinstance(metadata, dict):
            column_meta = metadata.copy()
        else:
            column_meta = {}

        column_meta.setdefault("description", column_name.replace("_", " ").title())
        column_meta.setdefault("dtype", str(series.dtype))

        return column_meta

    def _build_sample_rows(self, df: pd.DataFrame) -> List[Dict[str, Any]]:
        """Return sample rows for metadata responses."""
        try:
            return df.head(self.METADATA_SAMPLE_ROWS).to_dict(orient="records")
        except Exception:
            return []

    def _build_dataframe_info(self) -> str:
        """Build compact DataFrame catalog for the system prompt.

        Lists loaded and unloaded datasets with shape and column names
        only — no unique values, no verbose descriptions, no code
        examples. The LLM can call ``get_metadata`` for details.
        """
        alias_map = self._get_dataframe_alias_map()
        df_info_parts: list[str] = []

        if self._dataset_manager:
            rules = self._dataset_manager.get_usage_rules()
            if rules and rules.strip():
                df_info_parts.extend([rules.strip(), ""])

        # The request's own frames (``dataframes`` reads a bound session DatasetManager).
        frames = self.dataframes
        loaded_nonempty = {n: df for n, df in frames.items() if not df.empty}
        loaded_empty = {n: df for n, df in frames.items() if df.empty}

        # ── Loaded DataFrames (compact: name, shape, column names) ────
        if loaded_nonempty:
            df_info_parts.append(f"**Loaded DataFrames ({len(loaded_nonempty)}):**")
            for df_name, df in loaded_nonempty.items():
                alias = alias_map.get(df_name, "")
                alias_tag = f" (alias: `{alias}`)" if alias else ""
                desc = ""
                entry = None
                if self._dataset_manager and df_name in self._dataset_manager._datasets:
                    entry = self._dataset_manager._datasets[df_name]
                    if entry.description:
                        desc = f" — {entry.description}"
                col_names = ", ".join(df.columns)
                df_info_parts.append(f"- `{df_name}`{alias_tag} ({df.shape[0]:,}×{df.shape[1]}){desc}: {col_names}")

        # ── Unloaded datasets (compact: name, row estimate, columns) ──
        if self._dataset_manager:
            # An associated dataset (FEAT-1082) is never named here: the prompt is built without a fresh
            # authorization, and list_datasets enumerates it under one.
            unloaded = [
                (name, entry)
                for name, entry in self._dataset_manager._datasets.items()
                if not entry.loaded and not entry._association_guarded()
            ]
            if unloaded:
                df_info_parts.append(f"**Unloaded ({len(unloaded)}) — call `fetch_dataset` to load:**")
                for name, entry in unloaded:
                    desc = f" — {entry.description}" if entry.description else ""
                    row_est = getattr(entry.source, "_row_count_estimate", None)
                    size_hint = f"~{row_est:,} rows" if row_est else "?"
                    cols = entry.columns
                    schema = getattr(entry.source, "_schema", {})
                    col_names = (
                        ", ".join(schema.keys())
                        if schema
                        else (", ".join(cols[:10]) + (", ..." if len(cols) > 10 else "")) if cols else ""
                    )
                    col_part = f": {col_names}" if col_names else ""
                    df_info_parts.append(f"- `{name}` ({size_hint}){desc}{col_part}")

        # ── Loaded-but-empty datasets ─────────────────────────────────
        if loaded_empty:
            df_info_parts.append("**Empty (0 rows — call `fetch_dataset` to reload):**")
            for df_name, df in loaded_empty.items():
                alias = alias_map.get(df_name, "")
                alias_tag = f" (alias: `{alias}`)" if alias else ""
                df_info_parts.append(f"- `{df_name}`{alias_tag}: 0×{df.shape[1]}")

        if not frames and not (
            self._dataset_manager
            and any(not e.loaded and not e._association_guarded() for e in self._dataset_manager._datasets.values())
        ):
            return "No DataFrames loaded. Use `add_dataframe` to register data."

        df_info_parts.append("Call `get_metadata(name)` for column types, unique values, and EDA details.")

        return "\n".join(df_info_parts)

    # Without tools the dataframe catalog and the tool-driven data rules are
    # replaced by TOOLLESS_DATA_GROUNDING_LAYER (see _toolless_prompt_builder).
    _TOOL_DEPENDENT_PROMPT_LAYERS: ClassVar[Tuple[str, ...]] = BasicAgent._TOOL_DEPENDENT_PROMPT_LAYERS + (
        "dataframe_context",
        "strict_grounding",
        "data_instructions",
    )

    def _toolless_prompt_builder(self) -> PromptBuilder:
        """Swap the tool-driven data layers for a tool-less grounding policy.

        Returns:
            A per-call clone without the tool-dependent layers, plus
            ``TOOLLESS_DATA_GROUNDING_LAYER``.
        """
        return super()._toolless_prompt_builder().add(TOOLLESS_DATA_GROUNDING_LAYER)

    async def create_system_prompt(self, **kwargs):
        """Override to inject dataframe_schemas for the layer path."""
        if self._prompt_builder and "dataframe_schemas" not in kwargs and kwargs.get("tools_enabled", True):
            kwargs["dataframe_schemas"] = self._build_dataframe_info()
        result = await super().create_system_prompt(**kwargs)
        if self._prompt_builder and self.logger.isEnabledFor(logging.DEBUG):
            total = len(result) if isinstance(result, str) else sum(len(s.text) for s in result)
            sorted_layers = sorted(
                self._prompt_builder._layers.values(),
                key=lambda layer: layer.priority,
            )
            breakdown = ", ".join(
                f"{layer.name}={len(r)}" for layer in sorted_layers if (r := (layer.render(kwargs) or "").strip())
            )
            self.logger.debug("System prompt: %d chars | %s", total, breakdown)
        return result

    def _define_prompt(self, prompt: str = None, **kwargs):
        """
        Define the system prompt with DataFrame context.

        KEY CHANGE: System prompt no longer includes EDA summaries.
        """
        # Build simplified DataFrame information
        df_info = self._build_dataframe_info()
        # Store for the PromptBuilder layer path
        self._dataframe_schemas = df_info

        # Default capabilities if not provided
        capabilities = self._capabilities or """
** Your Capabilities:**
- Perform complex data analysis and transformations
- Return structured data for visualization (the system renders charts automatically via A2UI)
- Generate statistical summaries
- Export results to various formats
- Execute pandas operations efficiently
"""

        # Get backstory
        backstory = self.backstory or self.default_backstory()

        # Build prompt using string.Template
        tmpl = Template(self.system_prompt_template)
        pre_context = ""
        if self.pre_instructions:
            pre_context = "## IMPORTANT PRE-INSTRUCTIONS: \n" + "\n".join(f"- {a}." for a in self.pre_instructions)
        self.system_prompt_template = tmpl.safe_substitute(
            name=self.name,
            description=self.description,
            df_info=df_info,
            capabilities=capabilities.strip(),
            today_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            backstory=backstory,
            pre_context=pre_context,
            **kwargs,
        )

    async def configure(
        self,
        app: web.Application = None,
        queries: Union[List[str], dict] = None,
    ) -> None:
        """
        Configure the PandasAgent.

        Args:
            app: Optional aiohttp Application
            queries: Optional query slugs to load data from
        """
        if queries is not None:
            # if queries provided, override existing
            self._queries = queries

        # Load from queries if specified and no dataframes loaded yet
        if self._queries and not self.dataframes:
            # Delegate loading to DatasetManager (handles caching + resilience)
            # dataframes are automatically added to DM by load_data
            await self._dataset_manager.load_data(
                query=self._queries, agent_name=self.chatbot_id, cache_expiration=self._cache_expiration
            )

        # Sync datasets from DatasetManager to tools
        self._sync_dataframes_from_dm()

        # Call parent configure (handles LLM, tools, memory, etc.)
        await super().configure(app=app)
        self._sync_analysis_tools()
        # FEAT-1034: bind the startup owner (idempotent; a borrower already holds the owner's cache).
        await self._start_catalog_snapshots()

        # FEAT-224: optionally activate the pre-LLM output-mode router so the
        # agent auto-selects STRUCTURED_CHART/TABLE/MAP from the user's phrasing
        # (e.g. "create a pie chart of Q1 sales"). Opt-in: loading the encoder
        # and encoding the phrase bank is CPU-bound, so it runs off the event
        # loop and only when explicitly enabled.
        if self._output_routing_enabled or self._output_routing_config is not None:
            router_cfg = self._output_routing_config
            if router_cfg is None:
                banks = await asyncio.to_thread(
                    resolve_route_banks,
                    AGENTS_DIR.joinpath(self.agent_id),
                    defaults=DEFAULT_OUTPUT_MODE_ROUTES,
                    tenant_based=getattr(self, "tenant_based", False),
                )
                router_cfg = IntentRouterConfig(
                    enable_output_mode_routing=True,
                    output_mode_routes=banks.routes,
                    tenant_output_mode_routes=banks.tenant_routes,
                    output_mode_threshold=banks.threshold if banks.threshold is not None else 0.85,
                    discrepancy_margin=banks.margin if banks.margin is not None else 0.05,
                )
            await asyncio.to_thread(self.configure_output_router, router_cfg)

        # Cache data after configuration

        # Regenerate system prompt with updated DataFrame info
        self._define_prompt()

        self.logger.info(f"PandasAgent '{self.name}' configured with {len(self.dataframes)} DataFrame(s)")

    async def invoke(self, question: str, response_model: type[BaseModel] | None = None, **kwargs) -> AgentResponse:
        """
        Ask the agent a question about the data.

        Args:
            question: Question to ask
            response_model: Pydantic model for structured output; forwarded to
                ``ask()`` as ``structured_output`` (an explicit
                ``structured_output=`` keyword wins).
            **kwargs: Additional parameters

        Returns:
            AgentResponse with answer and metadata. An internal LLM call
            (:mod:`parrot.bots.internal_call`) returns the raw ``AIMessage``.
        """
        if in_internal_llm_call():
            return await BaseBot.invoke(self, question, response_model=response_model, **kwargs)
        if response_model is not None:
            kwargs.setdefault("structured_output", response_model)
        response = await self.ask(question=question, **kwargs)
        if isinstance(response, AgentResponse):
            return response

        # Convert to AgentResponse if needed
        if isinstance(response, AIMessage):
            return self._agent_response(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="success",
                response=response,  # original AIMessage
                question=question,
                data=response.content,
                output=response.output,
                metadata=response.metadata,
                turn_id=response.turn_id,
            )

        return response

    def _extract_last_infographic_result(
        self,
        tool_calls: Optional[List[Any]],
    ) -> Optional[Any]:
        """Return the last ``InfographicRenderResult`` from the tool calls list.

        When multiple ``infographic_render`` calls occurred in the same turn,
        only the LAST one is returned (spec §7 documents this design).

        Args:
            tool_calls: List of ``ToolCall`` objects from the AIMessage.

        Returns:
            The last ``InfographicRenderResult`` instance, or ``None`` when no
            infographic render was performed.
        """
        if not tool_calls:
            return None
        cls = _get_infographic_result_class()
        if cls is None:
            return None
        for tc in reversed(tool_calls):
            result = getattr(tc, "result", None)
            if isinstance(result, cls):
                return result
        return None

    def _finalize_infographic_response(
        self,
        response: Any,
        envelope: Any,
    ) -> Optional[str]:
        """Apply an ``InfographicRenderResult`` to the agent response in place.

        Splits the turn into two channels for the frontend (FEAT-197):

        - ``response.response`` keeps the LLM's natural-language explanation,
          used as the chat-bubble reply (preferred by ``AIMessage.to_text``).
        - ``response.output`` carries the infographic HTML (inline when small,
          otherwise the signed URL), opened separately in a canvas.

        The explanation MUST be captured before ``response.output`` is
        overwritten: ``AIMessage.content`` is a property alias for ``output``,
        and the client factory writes the LLM text into BOTH ``output`` and
        ``response``, so assigning the HTML to ``output`` would otherwise be the
        only remaining copy. The explanation is also mirrored into
        ``response.metadata['explanation']`` as an explicit, documented field.

        Args:
            response: The ``AIMessage`` to mutate in place.
            envelope: The ``InfographicRenderResult`` from the render tool.

        Returns:
            The captured explanation text (may be ``None`` when the LLM emitted
            no natural-language text alongside the render call).
        """
        explanation = getattr(response, "response", None)
        if not explanation and isinstance(response.output, str):
            explanation = response.output

        response.output = envelope.html_inline or envelope.html_url
        response.output_mode = OutputMode.INFOGRAPHIC
        response.artifact_id = envelope.artifact_id
        if explanation:
            response.response = explanation

        meta = dict(getattr(response, "metadata", None) or {})
        meta.update(
            {
                "html_url": envelope.html_url,
                "html_inline_omitted": envelope.html_inline is None,
                "enhanced": envelope.enhanced,
                "template_name": envelope.template_name,
                "theme": envelope.theme,
                "explanation": explanation,
            }
        )
        if hasattr(response, "metadata"):
            response.metadata = meta

        return explanation

    def _spatial_result_from_dataframe(
        self,
        df: pd.DataFrame,
    ) -> Optional[Any]:
        """Convert a result DataFrame into a ``SpatialResult`` for STRUCTURED_MAP.

        FEAT-224: replaces the deprecated Folium re-render path. The backend no
        longer generates map HTML — it builds the GeoJSON wire contract the
        ``StructuredMapRenderer`` consumes (via
        :meth:`SpatialResult.from_dataframe`), so the frontend renders the map.

        Args:
            df: The result DataFrame produced for the current question.

        Returns:
            A ``SpatialResult`` when the rows yield at least one feature, or
            ``None`` when no coordinates/geometry can be resolved (caller then
            falls through to the default output instead of an empty map).
        """
        try:
            from ..tools.dataset_manager.spatial.contracts import SpatialResult
        except ImportError:
            self.logger.debug("SpatialResult unavailable; skipping STRUCTURED_MAP conversion.")
            return None
        try:
            result = SpatialResult.from_dataframe(df)
        except ValueError:
            # No geometry column and no lat/lon pair — not mappable.
            return None
        if not any(layer.features for layer in result.layers.values()):
            return None
        return result

    def _spatial_result_from_datasets(
        self,
        datasets: List[Dict[str, Any]],
    ) -> Optional[Any]:
        """Build a MULTI-layer ``SpatialResult`` from a multi-dataset payload.

        FEAT-221: :meth:`_spatial_result_from_dataframe` converts a single result
        DataFrame for the STRUCTURED_MAP fallback, but when the agent produces
        SEVERAL DataFrames in one turn (e.g. one layer per category so each can
        be colored differently), ``_inject_multi_data_from_variables`` sets
        ``response.data`` to a list of ``DatasetResult`` dicts. The map renderer
        then rejects the list (``response.data must be a SpatialResult``).

        This converts each dataset entry into its own layer and merges them into
        one multi-layer ``SpatialResult`` so the map renders. Entries with no
        resolvable geometry/lat-lon are skipped (not every layer in a multi-
        dataset turn need be mappable). As a fallback, a flat list of row dicts
        (not wrapped in ``DatasetResult``) is treated as a single layer.

        Args:
            datasets: ``response.data`` as a list — either ``DatasetResult``
                dicts (each with a ``data`` list of record dicts and a
                ``name``/``variable``) or a flat list of row dicts.

        Returns:
            A multi-layer ``SpatialResult`` with at least one feature, or
            ``None`` when no entry yields a mappable layer.
        """
        try:
            from ..tools.dataset_manager.spatial.contracts import SpatialResult
        except ImportError:
            self.logger.debug("SpatialResult unavailable; skipping multi-dataset STRUCTURED_MAP " "conversion.")
            return None

        if not datasets:
            return None

        # Dataset-shaped entries carry a nested ``data`` list; a flat list of row
        # dicts does not. Treat the latter as a single anonymous layer.
        dataset_shaped = [e for e in datasets if isinstance(e, dict) and isinstance(e.get("data"), list)]
        if not dataset_shaped:
            if all(isinstance(e, dict) for e in datasets):
                return self._spatial_result_from_dataframe(pd.DataFrame(datasets))
            return None

        merged_layers: Dict[str, Any] = {}
        for entry in dataset_shaped:
            rows = entry.get("data")
            if not rows:
                continue
            name = str(entry.get("name") or entry.get("variable") or f"layer_{len(merged_layers)}")
            try:
                df = pd.DataFrame(rows)
            except Exception:  # noqa: BLE001
                continue
            if df.empty:
                continue
            try:
                layer_result = SpatialResult.from_dataframe(
                    df,
                    dataset=name,
                    layer=name,
                )
            except ValueError:
                # This dataset has no geometry/lat-lon pair — skip its layer.
                self.logger.debug(
                    "Multi-dataset STRUCTURED_MAP: dataset '%s' has no resolvable "
                    "coordinates/geometry — skipping layer.",
                    name,
                )
                continue
            for layer_key, layer_val in layer_result.layers.items():
                # Guard against key collisions across datasets.
                key = layer_key if layer_key not in merged_layers else f"{layer_key}_{len(merged_layers)}"
                merged_layers[key] = layer_val

        if not merged_layers:
            return None
        if not any(layer.features for layer in merged_layers.values()):
            return None
        return SpatialResult(version=2, layers=merged_layers)

    @staticmethod
    def _client_uses_split_structured_with_tools(client: Any, model: Optional[str] = None) -> bool:
        """Return whether the resolved Google model splits tools and structured output.

        Why: Gemini refuses to combine ``tools`` with ``response_schema``
        in a single ``generateContent`` call, so the Google client falls
        back to a two-phase flow — first the tool loop, then a reformat
        call to coerce the answer into the schema. The second call adds
        ~10s of latency. Detecting this lets PandasAgent ask the LLM to
        embed the structured JSON inline in the first answer, triggering
        the client's fast-path parser and skipping the reformat call.

        Other providers (OpenAI, Anthropic, Groq) do not benefit from the
        in-band JSON hint. Google models in the configured combined-call
        prefix list also avoid the split path.
        """
        if client.__class__.__name__ != "GoogleGenAIClient":
            return False
        supports = getattr(client, "_supports_combined_tools_and_schema", None)
        if supports is None:
            return True
        resolved_model = model or getattr(client, "model", None)
        prefixes = getattr(client, "_combined_call_prefixes", ())
        return not supports(resolved_model, prefixes)

    @staticmethod
    def _build_fast_path_json_addendum(output_type: type) -> Optional[str]:
        """Build a prompt addendum telling the LLM to append a
        ```json``` block matching ``output_type`` to the end of its
        response. Returns ``None`` if no usable skeleton can be built.

        The Google client's fast-path parser (``client.py:2334``) treats
        any response containing ``\\`\\`\\`json`` as a structured-output
        candidate and skips the second reformat LLM call when parsing
        succeeds. This addendum is best-effort: if the LLM ignores it,
        the existing two-call fallback still produces valid output.
        """
        skeleton: Optional[Dict[str, Any]] = None

        cfg = getattr(output_type, "model_config", None)
        if isinstance(cfg, dict):
            example = (cfg.get("json_schema_extra") or {}).get("example")
            if isinstance(example, dict):
                skeleton = example

        if skeleton is None:
            fields = getattr(output_type, "model_fields", None)
            if not fields:
                return None
            skeleton = dict.fromkeys(fields)

        try:
            skeleton_str = json.dumps(skeleton, indent=2, default=str)
        except (TypeError, ValueError):
            return None

        return (
            "\n\n"
            "## FINAL RESPONSE FORMAT — APPEND JSON BLOCK (CRITICAL):\n"
            "After your natural-language markdown explanation (including "
            "any markdown tables), append exactly ONE fenced ```json``` "
            "block at the very END of your response, matching this "
            "schema:\n\n"
            f"```json\n{skeleton_str}\n```\n\n"
            "RULES (STRICT):\n"
            "- The JSON block MUST be the LAST thing in your response.\n"
            "- The `explanation` field MUST contain the COMPLETE "
            "markdown explanation from above, verbatim — duplication "
            "is intentional; do NOT summarize or truncate.\n"
            "- For results with > 10 rows, set `data_variable` to the "
            "Python variable name holding the DataFrame and leave "
            "`data` as null. NEVER inline large tables.\n"
            "- For results with ≤ 10 rows, populate `data` with "
            '`{"columns": [...], "rows": [[...], ...]}` and leave '
            "`data_variable` null.\n"
            "- Numeric values in `rows` MUST be raw numbers — no "
            "currency symbols, no percent signs, no thousands "
            "separators.\n"
            "- Including this JSON block avoids a costly second LLM "
            "reformat call (~10s latency saved per query).\n"
        )

    # Meta / capability / descriptive questions that should be answered
    # directly in prose, WITHOUT forcing the PandasAgentResponse data schema
    # or a data-analysis tool loop. Kept deliberately specific (multi-word
    # phrases) so genuine analytical queries do not match.
    _CONVERSATIONAL_PATTERNS = re.compile(
        r"""(?:^|\b)(?:
            what\s+(?:can|are)\s+you\s+(?:do|able\s+to\s+do)        |
            what\s+do\s+you\s+do                                     |
            what\s+are\s+your\s+(?:capabilities|abilities|skills)    |
            what\s+can\s+you\s+help\s+(?:me\s+)?with                 |
            how\s+(?:can|do)\s+you\s+help                            |
            who\s+are\s+you                                          |
            what\s+(?:tools|datasets|data)\s+(?:do\s+you\s+have|are\s+available) |
            qu[eé]\s+(?:puedes|sabes)\s+hacer                        |
            qu[eé]\s+eres                                            |
            qui[eé]n\s+eres                                          |
            cu[aá]les\s+son\s+tus\s+(?:capacidades|habilidades)      |
            en\s+qu[eé]\s+(?:me\s+)?puedes\s+ayudar                  |
            para\s+qu[eé]\s+sirves                                   |
            qu[eé]\s+(?:herramientas|datasets|datos)\s+tienes
        )(?:\b|$)""",
        re.IGNORECASE | re.VERBOSE,
    )
    _GREETING_PATTERNS = re.compile(
        r"^\s*(?:hi|hello|hey|hola|buenas|buenos\s+d[ií]as|good\s+morning|" r"help|ayuda|ping|test)\b[\s!.?]*$",
        re.IGNORECASE,
    )
    # FEAT-931: self-introductions and "I'm testing this bot" greetings. Only honoured when the text
    # carries no analytical term (see _ANALYTICAL_TERMS), so "hi, show me sales by month" never matches.
    _INTRODUCTION_PATTERNS = re.compile(
        r"""\b(?:
            my\s+name\s+is | i['’]?m\s+(?:a|an|the)\s+\w+ | i\s+am\s+(?:a|an|the)\s+\w+ |
            i['’]?m\s+testing | i\s+am\s+testing | testing\s+(?:this|the)\s+(?:bot|agent|assistant) |
            just\s+testing | me\s+llamo | mi\s+nombre\s+es | soy\s+(?:un|una)\s+\w+ |
            estoy\s+probando | probando\s+(?:este|el)\s+(?:bot|agente|asistente)
        )\b""",
        re.IGNORECASE | re.VERBOSE,
    )
    _ANALYTICAL_TERMS = re.compile(
        r"""\b(?:
            show | display | list | plot | chart | graph | table | forecast | predict | trend | compare |
            sales | revenue | total | sum | average | avg | mean | median | count | top | rank | group |
            by | per | month | year | week | quarter | daily | monthly | yearly | rows? | columns? |
            dataset | datasets | dataframe | dataframes | query | filter | sort | calculate | compute |
            how\s+many | how\s+much | muestra | muestrame | mu[eé]strame | ventas | ingresos | promedio |
            gr[aá]fico | tabla | pron[oó]stico | cu[aá]ntos | cu[aá]ntas | mes | a[nñ]o
        )\b""",
        re.IGNORECASE | re.VERBOSE,
    )
    _INTRODUCTION_MAX_CHARS = 300
    # A request clause after an introduction ("I am a customer, what is my balance...") means a real question.
    _REQUEST_PHRASES = re.compile(
        r"\b(can you|could you|would you|please|what(?:'s| is| are)?|which|how (?:many|much)|show|give|list|check|"
        r"find|tell me|dame|dime|muestra|cu[aá]l(?:es)?|cu[aá]nt[oa]s?|qu[eé]|lista|revisa|busca)\b",
        re.IGNORECASE,
    )

    async def _prepare_routed_request(
        self,
        question: str,
        *,
        client: Any,
        rendered_history: Optional[Sequence[Any]],
        output_mode: Any,
        use_tools: bool,
        structured_output: Optional[Any],
    ) -> RequestToolPreparation:
        """Apply the dataset-router precedence rules and return this request's options.

        ``route`` carries the :class:`DataToolRoute` (``None`` when the router did not run); ``ask()`` drops a
        structured result on :data:`_PROSE_ROUTES`. ``ask_stream()`` uses the same object unchanged.
        """
        if not self._dataset_router_enabled:
            return RequestToolPreparation(use_tools=use_tools, structured_output=structured_output)
        if not getattr(client, "supports_enforced_request_tools", False):
            raise ValueError(
                f"{type(self).__name__}: dataset_router=True requires an LLM client with enforced request tools; "
                f"{type(client).__name__} does not support them. Use a Google client or set dataset_router=False."
            )
        if not use_tools:
            return RequestToolPreparation(use_tools=False, structured_output=structured_output)

        # Collected before the classifier await. The session DatasetManager and REPL are request-local
        # (session_dataset_manager_scope / session_data_tool_scope), so this is this request's own bundle.
        deferred_tools = self._collect_deferred_data_tools()
        decision = await self._route_data_tools(
            question,
            rendered_history=rendered_history,
            output_mode=output_mode,
            structured_output=structured_output,
            client=client,
        )
        if decision.route == DataToolRoute.CONVERSATIONAL:
            return RequestToolPreparation(
                route=decision.route,
                use_tools=False,
                structured_output=structured_output,
                prompt_addition=self._dataset_catalog_summary(),
            )
        if decision.route == DataToolRoute.NON_DATA_TOOLS:
            return RequestToolPreparation(
                route=decision.route,
                use_tools=True,
                structured_output=structured_output,
            )
        return RequestToolPreparation(
            route=DataToolRoute.DATA_ANALYSIS,
            use_tools=True,
            structured_output=structured_output,
            request_tools=deferred_tools,
        )

    def _dataset_catalog_summary(self) -> Optional[str]:
        """Return a bounded one-line dataset inventory for tool-less turns."""
        if not self._dataset_manager:
            return None
        dataframes = self._dataset_manager.list_dataframes()
        if not dataframes:
            return None

        max_items = 6
        catalog_items: List[str] = []
        for name in list(dataframes)[:max_items]:
            entry = self._dataset_manager.get_dataset_entry(name)
            description = " ".join((getattr(entry, "description", "") or "").split())
            if description:
                catalog_items.append(f"{name} ({description[:80]})")
            else:
                catalog_items.append(name)
        remaining = len(dataframes) - len(catalog_items)
        if remaining > 0:
            catalog_items.append(f"+{remaining} more")
        return f"Available datasets: {'; '.join(catalog_items)}."

    async def _prepare_stream_request(
        self,
        question: str,
        *,
        llm: Any,
        rendered_history: Any,
        output_mode: Any,
        use_tools: bool,
        structured_output: Any,
        ctx: Optional[Any] = None,
    ) -> RequestToolPreparation:
        """Apply the dataset router to an inherited ``ask_stream()`` call (same rules as ``ask()``)."""
        # FEAT-1027: the stream wrapper bound this stream's operation; adopt it after the inherited permission and
        # session binding and before routing or prompt construction, so both read the pinned frames.
        # FEAT-1034: a bound session manager adopts its exact public versions first (pinned by ask_stream).
        session_dm = self._bound_session_dataset_manager()
        if session_dm is not None and session_dm.__dict__.get("_snapshot_pins"):
            await self._adopt_catalog_snapshots(session_dm)
        operation = self._current_refresh_operation()
        manager = self._dataset_manager
        if operation is not None and operation.adopting and isinstance(manager, DatasetManager):
            async with manager.refresh_snapshot_scope():
                await self._adopt_refresh_into_repl(operation)
        return await self._prepare_routed_request(
            question,
            client=llm,
            rendered_history=rendered_history,
            output_mode=output_mode,
            use_tools=use_tools,
            structured_output=structured_output,
        )

    @functools.wraps(BasicAgent.ask_stream)
    @measured_turn(streaming=True)
    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """Pin the session's adopted public versions for the whole stream, releasing them in ``finally``.

        The pin is taken when the stream starts and released on completion, cancellation or error, even when the
        stream is closed from another task, so the next turn observes a refresh or a revocation.

        Sessionless streaming fallback: a direct (sessionless) stream has no bound session manager, so
        ``pinned`` is None here and nothing is pinned or adopted on this path; the stream reads the agent's
        own manager and the next bound turn observes a refresh or a revocation.
        """
        pinned: Optional[DatasetManager] = None
        if self.__dict__.get("_catalog_snapshot_cache") is not None:
            pinned = self._bound_session_dataset_manager()
            self._pin_snapshots(pinned)
        inner = self._ask_stream_with_refresh(*args, **kwargs)
        try:
            async for item in inner:
                yield item
        finally:
            try:
                await inner.aclose()
            finally:
                self._release_snapshots(pinned)

    async def _ask_stream_with_refresh(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """Forward inherited events within a step-scoped refresh operation lifetime.

        The refresh operation and its snapshot pin are bound to the ContextVars only while one step of the
        inherited stream runs, never across a ``yield``: the consumer keeps its own context, and each token
        is reset in the task that set it, so the stream can be resumed or closed from another task.
        """
        stream = super().ask_stream(*args, **kwargs)
        operation = self._start_refresh_operation()
        if operation is None:
            try:
                async for item in stream:
                    yield item
            finally:
                await stream.aclose()
            return
        holder = _refresh_snapshot_holder.get() or _RefreshSnapshotHolder(snapshots={}, managers=set())
        try:
            while True:
                operation_token = _agent_refresh_operation.set(operation)
                holder_token = _refresh_snapshot_holder.set(holder)
                try:
                    item = await stream.__anext__()
                except StopAsyncIteration:
                    return
                finally:
                    holder = _refresh_snapshot_holder.get() or holder
                    operation = _agent_refresh_operation.get() or operation
                    _refresh_snapshot_holder.reset(holder_token)
                    _agent_refresh_operation.reset(operation_token)
                yield item
        finally:
            try:
                operation_token = _agent_refresh_operation.set(operation)
                holder_token = _refresh_snapshot_holder.set(holder)
                try:
                    await stream.aclose()
                finally:
                    _refresh_snapshot_holder.reset(holder_token)
                    _agent_refresh_operation.reset(operation_token)
            finally:
                self._finish_refresh_operation(operation)

    async def _route_data_tools(
        self,
        question: str,
        *,
        rendered_history: Optional[Sequence[Any]] = None,
        output_mode: Any = None,
        structured_output: Optional[Any] = None,
        client: Any = None,
    ) -> DataRouteDecision:
        """Classify whether this turn requires DatasetManager/REPL tools, non-data tools, or no tools.

        Short-circuit order: explicit schema, visual/tabular output mode, Tier 0 regex, Tier 1
        lightweight LLM call. Anything unexpected fails open to ``DATA_ANALYSIS``.

        Args:
            question: The raw user question.
            rendered_history: Rendered conversation history (last turns are used as context).
            output_mode: The requested output mode, if any.
            structured_output: An explicit structured-output request, if any.
            client: The effective LLM client; falls back to ``self._llm``.

        Returns:
            The routing decision.
        """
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
        """Build the Tier 1 classifier prompt: route definitions, the last turn snippets, the question."""
        lines: List[str] = [
            "Classify the user's latest message into exactly one route.",
            "Routes:",
            "- conversational: greetings, introductions, thanks, or general capability/meta questions "
            "answerable without tools.",
            "- non_data_tools: glossary, skill, or memory operations that do not touch datasets.",
            "- data_analysis: any question requiring dataset inspection, querying, calculations, "
            "forecasting, or charts.",
            "A short follow-up to an analytical turn (e.g. 'and by month?') is data_analysis. "
            "When in any doubt, answer data_analysis.",
        ]
        snippets: List[str] = []
        for message in list(rendered_history or [])[-2:]:
            if isinstance(message, dict):
                role = message.get("role", "")
                content = message.get("content", "")
            else:
                role = getattr(message, "role", "")
                content = getattr(message, "content", message)
            text = " ".join(str(content).split())
            if len(text) > 200:
                text = text[:200] + "..."
            snippets.append(f"{role}: {text}".strip(": "))
        if snippets:
            lines.append("Recent conversation:")
            lines.extend(snippets)
        lines.append(f"Latest user message: {question}")
        return "\n".join(lines)

    def _is_conversational_query(self, question: str) -> bool:
        """Detect meta / capability / greeting questions answerable in prose.

        These should NOT be coerced into the ``PandasAgentResponse`` data
        schema or a data-analysis tool loop — doing so makes the model treat
        them as analysis tasks (dumping data or spiralling in tool calls).

        Args:
            question: The raw user question.

        Returns:
            ``True`` when the question is conversational / descriptive and
            should be answered directly without forced structured output.
        """
        if not question or not question.strip():
            return False
        q = question.strip()
        if self._GREETING_PATTERNS.match(q):
            return True
        if (
            len(q) <= self._INTRODUCTION_MAX_CHARS
            and not any(ch.isdigit() for ch in q)
            and not self._REQUEST_PHRASES.search(q)
            and self._INTRODUCTION_PATTERNS.search(q)
            and not self._ANALYTICAL_TERMS.search(q)
        ):
            return True
        return bool(self._CONVERSATIONAL_PATTERNS.search(q))

    async def _guard_answer(
        self,
        response: AIMessage,
        data_response: Optional[PandasAgentResponse] = None,
        method: str = "ask",
    ) -> AIMessage:
        """Give the answer ``ask()`` returns an OUTPUT guardrail verdict (FEAT-893).

        ``PandasAgent.ask`` is a full override that never reaches ``BaseBot.ask``, so it runs the OUTPUT
        stage itself, on every return path, before the answer is remembered or persisted:

        1. A plain-text ``output`` gets an OUTPUT verdict (TRANSFORM, BLOCK and FLAG).
        2. Every other copy of the answer text reuses that verdict or gets its own:
           ``response.response`` (the explanation beside a structured ``PandasAgentResponse``, chart config,
           HTML or A2UI ``output``, or a wrapper left alone because ``output`` passed), the ``explanation`` of
           each structured ``PandasAgentResponse`` (``data_response`` / ``structured_output``) and the
           ``metadata["explanation"]`` an infographic or interactive artifact records. No unjudged copy of the
           answer survives in the returned message.

        One local cache covers every slot, including original and transformed text. Each distinct text is
        judged at most once per call. A BLOCK on any of them replaces every
        answer text with the canned notice ``BaseBot`` uses and sets ``metadata["error"] = "security_block"``;
        data, code and artifacts stay in place, as in ``_run_output_pipeline``. Without OUTPUT guardrails
        nothing runs.

        Args:
            response: The message ``ask()`` is about to return.
            data_response: The LLM's structured ``PandasAgentResponse`` for this turn, if any.
            method: The entry-point name carried on the guardrail context.

        Returns:
            The same ``response`` instance, mutated in place.
        """
        pipeline = self._guardrail_pipelines[GuardrailStage.OUTPUT]
        if not pipeline.has_guardrails:
            return response

        # Every place the answer text lives, as (container, field): attributes, or a key of the metadata dict.
        slots: List[Tuple[Any, str]] = [(response, "response")]
        if isinstance(response.output, str):
            slots.insert(0, (response, "output"))
        models: List[PandasAgentResponse] = []
        for model in (data_response, response.structured_output):
            if isinstance(model, PandasAgentResponse) and not any(model is seen for seen in models):
                models.append(model)
                slots.append((model, "explanation"))
        if isinstance(response.metadata, dict):
            slots.append((response.metadata, "explanation"))

        def _get(container: Any, field: str) -> Any:
            return container.get(field) if isinstance(container, dict) else getattr(container, field, None)

        def _set(container: Any, field: str, value: str) -> None:
            if isinstance(container, dict):
                container[field] = value
            else:
                setattr(container, field, value)

        def _block(reason: Optional[str]) -> AIMessage:
            if isinstance(response.output, str):
                response.output = _OUTPUT_BLOCKED_TEXT
            for container, field in slots:
                if container is response or isinstance(_get(container, field), str):
                    _set(container, field, _OUTPUT_BLOCKED_TEXT)
            response.metadata["error"] = "security_block"
            if reason:
                response.metadata["block_reason"] = reason
            return response

        if response.metadata.get("error") == "security_block":
            return _block(response.metadata.get("block_reason"))

        # Keep actual verdicts in one loop so wrappers retain BLOCK and FLAG outcomes as well as transforms.
        judged: Dict[str, str] = {}
        ctx: Optional[GuardrailContext] = None
        for container, field in slots:
            text = _get(container, field)
            if not isinstance(text, str) or not text:
                continue
            if text not in judged:
                if ctx is None:
                    ctx = GuardrailContext(
                        stage=GuardrailStage.OUTPUT,
                        agent_name=self.name,
                        user_id=str(response.user_id) if response.user_id is not None else None,
                        session_id=response.session_id,
                        method=method,
                        extras=self._output_extras(response, pipeline),
                    )
                outcome = await pipeline.run(text, ctx)
                self._merge_guardrail_reports(response, outcome.flag_reports)
                if outcome.blocked:
                    return _block(outcome.reason)
                judged[text] = outcome.content if outcome.content is not None else text
                judged[judged[text]] = judged[text]
            _set(container, field, judged[text])
        return response

    async def _finalize_answered_turn(
        self,
        response: AIMessage,
        data_response: Optional[PandasAgentResponse],
        *,
        question: str,
        user_id: Optional[str],
        session_id: Optional[str],
        turn_id: str,
        use_history: bool,
        compaction_result: Any,
        rendered_history: Any,
        system_prompt: Any,
        memory_scope: Any,
    ) -> AIMessage:
        """Guard, remember, persist and complete one answered ``ask()`` turn (FEAT-893, FEAT-886, issue:8c0bd89928bc).

        The single finalization of ``PandasAgent.ask``: the formatter path and every early return (infographic,
        interactive artifact, inline A2UI emit) call it, so no answered turn skips AnswerMemory, conversation memory,
        the turn bus or agent-memory completion. The answer gets ONE OUTPUT verdict (``_guard_answer``); the stored
        text is that judged ``response.response`` (the explanation or A2UI placeholder, never an HTML ``output``), so
        the OUTPUT guardrails do not run a second time on it. A failed save does not fail the request: it is logged at
        ERROR with ids only, as before FEAT-886.

        Args:
            response: The message ``ask()`` is about to return.
            data_response: The LLM's structured ``PandasAgentResponse`` for this turn, if any.
            question: The user question of this turn.
            user_id: Transport user id.
            session_id: Conversation session id.
            turn_id: The turn id ``ask()`` assigned (used when the response carries none).
            use_history: Whether conversation memory is in use for this call.
            compaction_result: The history compaction result of this call, or ``None``.
            rendered_history: The rendered history sent to the model (for the compaction commit estimate).
            system_prompt: The system prompt sent to the model (for the compaction commit estimate).
            memory_scope: The agent-memory request scope of this call.

        Returns:
            The guarded ``response`` (the same instance, mutated in place).
        """
        response = await self._guard_answer(response, data_response)
        # An empty transformed explanation is authoritative; never replace it with an unjudged payload.
        answer_text = response.response if response.response is not None else response.content

        await self.answer_memory.store_interaction(
            response.turn_id,
            question,
            answer_text,
        )

        # Persist the turn into conversation_memory so subsequent questions in the same session see prior context:
        # PandasAgent reads from conversation_memory, while ChatStorage writes to a separate Redis namespace.
        # The post-processed `answer_text` stays authoritative over `response.to_text` (which would dump a whole
        # DataFrame for an empty answer).
        _commit = None
        if compaction_result is not None:
            _commit = self.build_compaction_commit(
                compaction_result,
                self.estimate_prompt_tokens(rendered_history, system_prompt, question),
            )
        try:
            # _guard_answer already judged every answer slot; persistence must reuse that verdict.
            _stored_text = str(answer_text) if answer_text else None
            await self._persist_finalized_turn(
                response,
                question=question,
                user_id=user_id,
                session_id=session_id,
                turn_id=response.turn_id or turn_id,
                use_history=use_history,
                compaction=_commit,
                assistant_text=_stored_text or "",
            )
            await self._complete_agent_memory(
                scope=memory_scope,
                question=question,
                response_text=_stored_text,
            )
        except Exception as _save_exc:  # noqa: BLE001 - the answer is returned regardless
            self.logger.error(
                "persisting turn_id=%s failed (%s); the answer is still returned",
                response.turn_id or turn_id,
                type(_save_exc).__name__,
            )

        # Post-response: episodic / mixin-provided hook
        _post_q, _post_resp = question, response
        _post_uid, _post_sid = user_id, session_id

        async def _fire_post_ask() -> None:
            try:
                await self._on_post_ask(
                    _post_q,
                    _post_resp,
                    user_id=_post_uid,
                    session_id=_post_sid,
                )
            except Exception as _post_exc:
                self.logger.debug("_on_post_ask hook failed: %s", _post_exc)

        asyncio.create_task(_fire_post_ask())
        return response

    @with_call_identity
    @measured_turn(streaming=False)
    async def ask(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        use_conversation_history: bool = True,
        memory: Optional[Any] = None,
        ctx: Optional[Any] = None,
        structured_output: Optional[Any] = None,
        output_mode: Any = None,
        format_kwargs: dict = None,
        return_structured: bool = True,
        use_tools: bool = True,
        **kwargs,
    ) -> AIMessage:
        """
        Override ask() method to run the DataFrame analysis tool loop.

        This method is specialized for PandasAgent and differs from AbstractBot.ask():
        - Uses tools (specifically PythonPandasTool) unless ``use_tools=False``
        - Does NOT use vector search/knowledge base context
        - Returns AIMessage
        - Focuses on DataFrame analysis with the pre-loaded data

        Args:
            question: The user's question about the data
            session_id: Session identifier for conversation history
            user_id: User identifier
            use_conversation_history: Whether to use conversation history
            memory: Optional memory handler
            ctx: Request context
            structured_output: Structured output configuration or model
            return_structured: Whether to return a default structured output (PandasAgentResponse)
            output_mode: Output formatting mode
            format_kwargs: Additional kwargs for formatter
            use_tools: Whether to offer the agent's tools to the LLM. ``False``
                sends no function declarations at all (no ToolManager tools,
                no client-registered tools) — for prompts that already carry
                every figure and want prose/tables back.
            **kwargs: Additional arguments (temperature, max_tokens, etc.)

        Returns:
            AIMessage with the analysis result
        """
        journal = getattr(self, "_hitl_journal", None)
        scope = nullcontext()
        if journal is not None and current_hitl_message() is None:
            scope = hitl_message_scope(
                journal,
                question=question,
                source_agent=self.name,
                user_id=user_id,
                session_id=session_id,
            )
        async with scope:
            return await PandasAgent._pandas_ask(
                self,
                question,
                session_id=session_id,
                user_id=user_id,
                use_conversation_history=use_conversation_history,
                memory=memory,
                ctx=ctx,
                structured_output=structured_output,
                output_mode=output_mode,
                format_kwargs=format_kwargs,
                return_structured=return_structured,
                use_tools=use_tools,
                **kwargs,
            )

    async def _pandas_ask(
        self,
        question: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        use_conversation_history: bool = True,
        memory: Optional[Any] = None,
        ctx: Optional[Any] = None,
        structured_output: Optional[Any] = None,
        output_mode: Any = None,
        format_kwargs: dict = None,
        return_structured: bool = True,
        use_tools: bool = True,
        **kwargs,
    ) -> AIMessage:
        """Run one DataFrame turn inside the ingress scope opened by :meth:`ask`."""
        # Generate IDs if not provided
        _memory_user_id = user_id
        session_id = session_id or str(uuid.uuid4())
        user_id = user_id or "anonymous"
        turn_id = kwargs.pop("turn_id", None) or str(uuid.uuid4())

        # FEAT-525: bind AFTER defaulting (binding-order hazard, spec §7) so
        # read_omitted_content never observes a partially-scoped session.
        _user_token = current_user_id.set(user_id)
        _session_token = current_session_id.set(session_id)
        _memkey_token = current_memory_key_id.set(self.memory_key_id)
        _memory_scope = self._memory_request_scope(
            user_id=_memory_user_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        _memory_scope_token = bind_memory_scope(_memory_scope)
        _memory_exposure_token = bind_memory_exposure(None)
        _memory_context_exposure_token = None
        _tenant_token = None
        _skill_scope = enter_active_skill_scope()
        _refresh_stack = contextlib.AsyncExitStack()  # FEAT-1027: closed by ``finally`` on every exit path

        # Use default temperature of 0 if not specified
        if "temperature" not in kwargs:
            kwargs["temperature"] = 0.0

        try:
            # Bound inside the try: an invalid tenant id raises, and the
            # request ContextVars above must still be reset by ``finally``.
            _enter = getattr(self, "_enter_skill_tenant", None)
            if _enter is not None:
                _tenant_token = _enter(kwargs.get("tenant"), ctx)
            # FEAT-1027: after identity/session binding and before routing or prompt construction, cover the
            # whole ask with one refresh operation (adoption + release on every return, error and cancel).
            await _refresh_stack.enter_async_context(self._catalog_snapshot_operation())
            await _refresh_stack.enter_async_context(self._refresh_operation())
            a2ui_component = kwargs.pop("a2ui_component", None)

            # Get conversation history (no vector search for PandasAgent)
            conversation_history = None
            rendered_history = []
            compaction_result = None
            memory = memory or self.conversation_memory

            if not (use_conversation_history and memory):
                await self._guard_session(user_id, session_id)
            if use_conversation_history and memory:
                # deletion guard + hydration, same as BaseBot (FEAT-886)
                conversation_history = await self._load_or_hydrate_history(memory, user_id, session_id)
                # FEAT-524: history goes to the provider as alternating messages.
                # FEAT-525: budgeted when a context_budget is active; byte
                # identical to the FEAT-524 plain render otherwise.
                rendered_history, compaction_result = await self.render_context_history(conversation_history)

            # Determine output mode
            if output_mode is None:
                output_mode = OutputMode.DEFAULT

            # FEAT-224: pre-LLM output-mode routing for data/viz queries (the
            # primary use case, e.g. "create a pie chart of Q1 sales"). Runs
            # after the None->DEFAULT normalization above and only when the
            # caller did not specify a mode (precedence: explicit > router >
            # default). No-op unless a routing mixin (IntentRouterMixin) is present.
            if ctx is not None:
                # ask() owns ctx.a2ui_component: a reused context must not leak a previous turn's hint.
                ctx.a2ui_component = None
            if a2ui_component and not (isinstance(a2ui_component, str) and is_inline_component(a2ui_component)):
                # G3: an unknown / action-bearing component must never reach the
                # prompt/model builders (they raise KeyError); degrade to the
                # normal flow instead.
                self.logger.warning(
                    "a2ui_component=%r is not an inline-capable component; ignoring the hint", a2ui_component
                )
                a2ui_component = None
            if a2ui_component and output_mode in (OutputMode.DEFAULT, OutputMode.A2UI):
                # A hint implies A2UI when the mode is unspecified, and agrees with an explicit A2UI mode.
                output_mode = set_output_shape(ctx, OutputShape(OutputMode.A2UI, a2ui_component))
            elif a2ui_component:
                # G2: an explicit non-A2UI output_mode is never overridden by the hint.
                self.logger.info(
                    "a2ui_component=%r ignored: explicit output_mode=%s takes precedence", a2ui_component, output_mode
                )
                a2ui_component = None
            elif output_mode == OutputMode.DEFAULT and not in_internal_llm_call():
                _resolved_mode = await self._resolve_output_mode(question, ctx)
                if _resolved_mode is not None:
                    output_mode = _resolved_mode
                    if ctx is not None:
                        ctx.output_mode = _resolved_mode

            component_hint = get_component_hint(ctx) or a2ui_component
            # After output-mode routing: its internal LLM call must not take the /trigger skill.
            _skill_question, _routed_skill_context = await self._skill_turn_for(question)
            _direct_skill_reply = self._consume_direct_skill_response()
            if _direct_skill_reply is not None:
                return self._build_direct_skill_response(
                    question=question,
                    content=_direct_skill_reply,
                    user_id=user_id,
                    session_id=session_id,
                    turn_id=turn_id,
                )

            # Apply agent-level default (e.g. output_mode=TEXT in constructor)
            # when neither the caller nor the router resolved a specific mode.
            # An internal LLM call needs the raw text, so no default applies.
            if not in_internal_llm_call():
                output_mode = self._apply_default_output_mode(output_mode)

            # Build context from different sources (no vector context for PandasAgent)
            vector_metadata = {"activated_kbs": []}

            # Get vector context (method handles use_vectors check internally)
            vector_context, vector_meta = await self._build_vector_context(
                question,
                use_vectors=False,  # NO vector context for PandasAgent
            )
            if vector_meta:
                vector_metadata["vector"] = vector_meta

            # Get user-specific context
            user_context = await self._build_user_context(
                user_id=user_id,
                session_id=session_id,
            )

            # Get knowledge base context
            kb_context, kb_meta = await self._build_kb_context(
                question,
                user_id=user_id,
                session_id=session_id,
                ctx=ctx,
            )
            if kb_meta.get("activated_kbs"):
                vector_metadata["activated_kbs"] = kb_meta["activated_kbs"]

            memory_context, memory_exposure_id = await self._prepare_agent_memory(question, _memory_scope)
            if memory_exposure_id is not None:
                _memory_context_exposure_token = bind_memory_exposure(memory_exposure_id)
            if memory_context:
                user_context = f"{user_context}\n\n{memory_context}" if user_context else memory_context

            # Pre-LLM: episodic / mixin-provided context
            episodic_context = ""
            try:
                episodic_context = await self._on_pre_ask(
                    question,
                    user_id=user_id,
                    session_id=session_id,
                )
            except Exception as _pre_exc:
                self.logger.debug("_on_pre_ask hook failed: %s", _pre_exc)

            if episodic_context:
                user_context = f"{user_context}\n\n{episodic_context}" if user_context else episodic_context

            effective_llm = self._llm
            new_llm = kwargs.pop("llm", None)
            llm_config = kwargs.pop("llm_config", {})
            if new_llm:
                effective_llm = self.configure_llm(llm=new_llm, **llm_config)
            routed = await self._prepare_routed_request(
                question,
                client=effective_llm,
                rendered_history=rendered_history,
                output_mode=output_mode,
                use_tools=use_tools,
                structured_output=structured_output,
            )
            use_tools = routed.use_tools
            return_structured = return_structured and routed.route not in _PROSE_ROUTES
            structured_output = routed.structured_output

            # Build system prompt with DataFrame context (no vector context)
            # Create system prompt
            system_prompt = await self.create_system_prompt(
                kb_context=kb_context,
                vector_context=vector_context,
                metadata=vector_metadata,
                user_context=user_context,
                memory_context=_routed_skill_context or None,
                tools_enabled=use_tools,
                **self._tool_efficiency_prompt_kwargs(use_tools, kwargs),
                **kwargs,
            )
            if routed.prompt_addition:
                system_prompt = self._with_prompt_addition(system_prompt, routed.prompt_addition)
            # Handle output mode in system prompt
            if output_mode != OutputMode.DEFAULT:
                _mode = output_mode if isinstance(output_mode, str) else getattr(output_mode, "value", "default")
                system_prompt = self._with_prompt_addition(
                    system_prompt, OUTPUT_SYSTEM_PROMPT.format(output_mode=_mode)
                )
                # Get the Output Mode Prompt
                # For TABLE output, do NOT append GridJS system prompt (it conflicts with structured output).
                if output_mode != OutputMode.TABLE:
                    if system_prompt_addon := self.formatter.get_system_prompt(output_mode):
                        system_prompt = self._with_prompt_addition(system_prompt, system_prompt_addon)

                if output_mode == OutputMode.A2UI and component_hint:
                    system_prompt = self._with_prompt_addition(system_prompt, build_component_prompt(component_hint))

                if output_mode == OutputMode.MSTEAMS:
                    system_prompt = self._with_prompt_addition(
                        system_prompt,
                        (
                            "\nIMPORTANT: For MS Teams output:\n"
                            "1. Do NOT include markdown tables in your textual explanation.\n"
                            "2. Provide only a clear textual summary and analysis.\n"
                            "3. The data table will be displayed separately."
                        ),
                    )
                elif output_mode == OutputMode.TEXT:
                    system_prompt = self._with_prompt_addition(
                        system_prompt,
                        (
                            "\nPLAIN TEXT RULES:\n"
                            "- Do NOT use markdown tables (| col | col |), headers (#), "
                            "bold (**text**), or any markdown formatting.\n"
                            "- Present tabular facts as 'Label: value' lines, one per line.\n"
                            "- Use short sentences and paragraphs.\n"
                        ),
                    )
                else:
                    system_prompt = self._with_prompt_addition(
                        system_prompt,
                        (
                            "\nMARKDOWN FORMATTING RULES:\n"
                            "- If you include a markdown table in your response, you MUST precede it with TWO blank lines (\\n\\n).\n"
                            "- Do not attach tables directly to the previous paragraph.\n"
                        ),
                    )

            system_prompt = self._with_tool_activity_guard(system_prompt, rendered_history)

            # print(' :::: System Prompt:\n')
            # print(system_prompt)
            # print('\n:::: End System Prompt\n')
            # Make the LLM call. The client shares this agent's ToolManager by
            # reference (sync_tools), so tools are switched off per call via the
            # explicit ``use_tools`` flag — never by clearing the shared
            # ToolManager, which would strip them from the agent itself and from
            # any concurrent ask() on the same client.
            async with effective_llm as client:
                if (
                    self._dataset_router_enabled
                    and client is not effective_llm
                    and not getattr(client, "supports_enforced_request_tools", False)
                ):
                    raise ValueError(
                        f"{type(self).__name__}: dataset_router=True requires an LLM client with enforced request "
                        f"tools; {type(client).__name__} does not support them. Use a Google client or set "
                        "dataset_router=False."
                    )
                llm_kwargs = {
                    "prompt": _skill_question,
                    "system_prompt": system_prompt,
                    "model": kwargs.get("model", self._llm_model),
                    "temperature": kwargs.get("temperature", 0.0),
                    "history": rendered_history,
                    "use_tools": use_tools,
                }

                # Forward max_iterations only when the active LLM client
                # advertises it (currently only the Google client). Other
                # backends (OpenAI, Groq, etc.) have no **kwargs on ask(),
                # so blindly forwarding would raise TypeError. Both only
                # steer the tool loop, so a tool-less call skips them.
                try:
                    ask_params = inspect.signature(client.ask).parameters
                except (TypeError, ValueError):
                    ask_params = {}
                if use_tools and "max_iterations" in ask_params:
                    llm_kwargs["max_iterations"] = kwargs.get("max_iterations", self._max_iterations)
                if use_tools and "stop_tools" in ask_params:
                    llm_kwargs["stop_tools"] = kwargs.get("stop_tools", {"to_json"})

                # Add max_tokens if specified
                max_tokens = kwargs.get("max_tokens", self._llm_kwargs.get("max_tokens"))
                if max_tokens is not None:
                    llm_kwargs["max_tokens"] = max_tokens

                # Conversational / meta questions (capabilities, greetings,
                # "what can you do") are answered directly in prose. Forcing
                # the PandasAgentResponse data schema on them makes the model
                # treat them as analysis tasks — either dumping data or
                # spiralling in a tool loop. Skip forced structured output so
                # the model replies naturally; the grounding layer's
                # descriptive-question carve-out keeps it from inventing data.
                if return_structured and structured_output is None and self._is_conversational_query(question):
                    self.logger.info(
                        "Conversational/meta query detected — skipping forced " "structured output for: %r",
                        question[:80],
                    )
                    return_structured = False

                # Handle structured output
                if structured_output:
                    if isinstance(structured_output, type) and issubclass(structured_output, BaseModel):
                        llm_kwargs["structured_output"] = StructuredOutputConfig(output_type=structured_output)
                    elif isinstance(structured_output, StructuredOutputConfig):
                        llm_kwargs["structured_output"] = structured_output
                elif return_structured:
                    # FEAT-215: for STRUCTURED_CHART the structured output IS the
                    # chart config (mirrors the frontend AppChartConfig), not the
                    # generic PandasAgentResponse. Forcing PandasAgentResponse here
                    # made the model emit a prose-only {explanation} and omit the
                    # chart config; advertising StructuredChartConfig (incl. the
                    # fast-path JSON addendum below) makes it reliably emit the
                    # config + embedded data rows.
                    if output_mode == OutputMode.A2UI and component_hint:
                        _forced_output_type = component_model(component_hint, exclude=("interactions",))
                    elif output_mode == OutputMode.STRUCTURED_CHART:
                        _forced_output_type = StructuredChartConfig
                    else:
                        _forced_output_type = PandasAgentResponse
                    llm_kwargs["structured_output"] = StructuredOutputConfig(output_type=_forced_output_type)

                # Fast-path optimization for clients that split tools +
                # structured_output into two LLM calls (currently only
                # Google's GenAI client). Asking the LLM to embed the
                # structured JSON inline lets the client's fast-path
                # parser skip the second reformat call.
                # Without tools the client applies the schema natively in one
                # call, so the in-band JSON hint is unnecessary.
                structured_cfg = llm_kwargs.get("structured_output")
                if (
                    use_tools
                    and structured_cfg is not None
                    and self._client_uses_split_structured_with_tools(client, llm_kwargs.get("model"))
                ):
                    output_type = getattr(structured_cfg, "output_type", None)
                    if isinstance(output_type, type) and issubclass(output_type, BaseModel):
                        addendum = self._build_fast_path_json_addendum(output_type)
                        if addendum:
                            llm_kwargs["system_prompt"] = self._with_prompt_addition(
                                llm_kwargs["system_prompt"], addendum
                            )

                if routed.request_tools is not None:
                    llm_kwargs["tools"] = routed.request_tools

                # Call the LLM. FEAT-1036: PandasAgent bypasses BaseBot.ask, so the
                # request's tool-efficiency scope is bound here; the ceiling is the
                # minimum of the policy target and the forwarded max_iterations.
                _eff_guard = self._build_efficiency_guard(
                    client,
                    question,
                    use_tools=use_tools,
                    caller_max_rounds=llm_kwargs.get("max_iterations", self._max_iterations),
                )
                _eff_token = client.bind_tool_loop_guard(_eff_guard) if _eff_guard is not None else None
                try:
                    response: AIMessage = await client.ask(**llm_kwargs)
                finally:
                    self._reset_tool_efficiency(client, _eff_token)
                # FEAT-1036 (spec §2 para 4, resolved decision "Host serializes"): with the
                # policy on, a confirmed complete round and a structured-output request, the
                # host serializes a short, schema-valid payload locally instead of relying on
                # a `to_json` round. A failed parse keeps the existing repair path — a
                # successful answer is never fabricated.
                if (
                    _eff_guard is not None
                    and _eff_guard.has_efficiency
                    and llm_kwargs.get("structured_output") is not None
                    and isinstance(response.output, str)
                    and not any(getattr(tc, "name", None) == "to_json" for tc in (response.tool_calls or []))
                ):
                    _complete, _pending = _eff_guard.final_round_verdict()
                    if _complete and not _pending:
                        _output_type = getattr(llm_kwargs["structured_output"], "output_type", None)
                        if isinstance(_output_type, type) and issubclass(_output_type, BaseModel):
                            _candidate = response.output.strip()
                            if _candidate.startswith("```"):
                                _candidate = (
                                    _candidate.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
                                )
                            if len(_candidate) <= 32768 and _candidate.startswith("{"):
                                try:
                                    _parsed = _output_type.model_validate_json(_candidate)
                                except Exception as _parse_exc:
                                    self.logger.debug(
                                        "Tool-efficiency host serialization skipped; keeping the existing "
                                        "repair path: %s",
                                        _parse_exc,
                                    )
                                else:
                                    response.output = _parsed
                                    response.structured_output = _parsed
                                    self.logger.info(
                                        "Tool-efficiency: serialized a confirmed complete result on the host "
                                        "(skipped the to_json round)."
                                    )

                # Enhance response with conversation context metadata
                response.set_conversation_context_info(
                    used=bool(rendered_history),
                    context_length=len(rendered_history),
                )

                # Transfer artifacts accumulated by DatasetManager
                # (e.g. executed SQL queries) onto the AIMessage.
                if self._dataset_manager:
                    response.artifacts.extend(self._dataset_manager.drain_artifacts())

                response.session_id = session_id
                response.turn_id = getattr(response, "turn_id", None) or turn_id
                data_response: Optional[PandasAgentResponse] = (
                    response.output if isinstance(response.output, PandasAgentResponse) else None
                )

                async def _finalize(answered: AIMessage) -> AIMessage:
                    # issue:8c0bd89928bc — every return below (the formatter path AND the five early returns) goes
                    # through the same guard → AnswerMemory → persist → completion step, so no answered turn is lost.
                    return await self._finalize_answered_turn(
                        answered,
                        data_response,
                        question=question,
                        user_id=user_id,
                        session_id=session_id,
                        turn_id=turn_id,
                        use_history=bool(use_conversation_history and memory),
                        compaction_result=compaction_result,
                        rendered_history=rendered_history,
                        system_prompt=system_prompt,
                        memory_scope=_memory_scope,
                    )

                # FEAT-221: in STRUCTURED_MAP mode the agent calls the spatial_filter
                # tool which returns a SpatialResult. Route the SpatialResult to
                # response.data so StructuredMapRenderer (table-style ownership) can
                # read it deterministically. Unlike STRUCTURED_CHART, we do NOT force
                # a structured_output type — the LLM emits the SpatialFilterSpec and
                # calls the tool; the renderer builds the config.
                if output_mode == OutputMode.STRUCTURED_MAP:
                    # Look for a SpatialResult in tool call results
                    spatial_result = self._extract_spatial_result_from_tools(response.tool_calls)
                    if spatial_result is not None:
                        response.data = spatial_result
                        self.logger.info(
                            "STRUCTURED_MAP: routed SpatialResult (%d layers) to response.data",
                            len(getattr(spatial_result, "layers", {})),
                        )
                    else:
                        self.logger.warning(
                            "STRUCTURED_MAP: no SpatialResult found in tool calls; "
                            "response.data may be empty for the renderer."
                        )
                    # Attach the originating SpatialFilterSpec so StructuredMapRenderer
                    # can build MapQuery.  This must be set BEFORE the renderer runs.
                    spec = self._extract_spatial_filter_spec_from_tools(response.tool_calls)
                    if spec is not None:
                        response.spatial_filter_spec = spec

                # FEAT-215: in STRUCTURED_CHART mode the structured output IS the
                # chart config (StructuredChartConfig), not a PandasAgentResponse, so
                # the branch below is skipped.
                # FEAT-224 (G3): response.code is NO LONGER populated with the config
                # here — the StructuredChartRenderer now reads its input config from
                # response.output / response.structured_output (TASK-1460). Only the
                # data_variable injection is kept so rows still land in response.data.
                if output_mode == OutputMode.STRUCTURED_CHART and data_response is None:
                    _cfg_out = response.output
                    _chart_data_var: Optional[str] = None
                    if isinstance(_cfg_out, StructuredChartConfig):
                        # response.code no longer set here (FEAT-224 G3)
                        _chart_data_var = _cfg_out.data_variable
                    elif isinstance(_cfg_out, dict):
                        # response.code no longer set here (FEAT-224 G3)
                        _chart_data_var = _cfg_out.get("data_variable") or _cfg_out.get("dataVariable")
                    # The chart config may name the DataFrame variable to chart.
                    # Inject it explicitly: this disambiguates turns that produced
                    # multiple DataFrames, where blind inference refuses to guess
                    # (see _infer_data_variable_from_tools).
                    if _chart_data_var:
                        await self._inject_data_from_variable(response, _chart_data_var)

                missing_data_variables: List[str] = []
                if data_response:
                    # Extract the dataframe
                    response.data = data_response.to_dataframe()
                    # Extract the textual explanation
                    response.response = data_response.explanation
                    # requested code:
                    response.code = data_response.code if hasattr(data_response, "code") else None
                    # declared as "is_structured" response
                    response.is_structured = True
                    # Anti-stale guard (cross-turn contamination): the REPL
                    # namespace persists across turns, so a DataFrame computed
                    # in a PRIOR turn is still resolvable. Conversation history
                    # can nudge the model to re-declare such a stale variable
                    # (e.g. a previous turn's map DataFrame), which would leak
                    # the old data into this response. Accept only variables
                    # produced this turn or naming a registered base dataset.
                    allowed_multi, stale_multi = self._filter_declared_variables(
                        data_response.data_variables, response.tool_calls
                    )
                    if stale_multi:
                        self.logger.warning(
                            "Ignoring stale/cross-turn data_variables not produced " "this turn: %s (declared=%s)",
                            stale_multi,
                            data_response.data_variables,
                        )
                    allowed_single = data_response.data_variable
                    if allowed_single:
                        _ok_single, _stale_single = self._filter_declared_variables(
                            [allowed_single], response.tool_calls
                        )
                        if _stale_single:
                            self.logger.warning(
                                "Ignoring stale/cross-turn data_variable '%s' not " "produced this turn.",
                                allowed_single,
                            )
                        allowed_single = _ok_single[0] if _ok_single else None
                    # If data is large and stored as a variable, pull it from the Python tool context.
                    # Multi-dataset path: data_variables (plural) with 2+ entries takes priority.
                    if len(allowed_multi) >= 2:
                        missing_data_variables = await self._inject_multi_data_from_variables(
                            response,
                            allowed_multi,
                        )
                    elif len(allowed_multi) == 1:
                        # Single surviving entry — treat same as data_variable
                        if response.data is None or (isinstance(response.data, pd.DataFrame) and response.data.empty):
                            await self._inject_data_from_variable(
                                response,
                                allowed_multi[0],
                            )
                    elif allowed_single:
                        if response.data is None or (isinstance(response.data, pd.DataFrame) and response.data.empty):
                            await self._inject_data_from_variable(
                                response,
                                allowed_single,
                            )
                elif isinstance(response.output, dict) and response.output.get("data_variable"):
                    await self._inject_data_from_variable(response, response.output.get("data_variable"))
                # If we still don't have data, try to infer the variable
                # name from the current turn's tool calls.  Strict-mode
                # inference only populates data when the turn produced an
                # unambiguous single DataFrame candidate — it never
                # overrides an explicit choice the LLM made, and it never
                # falls back to unrelated DataFrames from previous turns.
                #
                # We also run inference even when ``response.data`` is
                # already populated, to guard against structured-output
                # reformatters (notably Google's two-phase Gemini path)
                # that may fabricate or truncate rows when extracting
                # tabular data from a markdown preview. When the current
                # turn produced exactly one live DataFrame candidate whose
                # shape disagrees with ``response.data``, we trust the
                # tool-local DataFrame and override.
                inferred_var = self._extract_saved_variable_from_tool_calls(response.tool_calls)
                if not inferred_var:
                    # FEAT-215: in STRUCTURED_CHART mode the prompt asks the
                    # agent to place the final chart rows in a conventionally
                    # named DataFrame (`chart_data`). Prefer it when present so a
                    # multi-DataFrame turn still resolves instead of refusing.
                    _prefer = ("chart_data", "chart_df") if output_mode == OutputMode.STRUCTURED_CHART else ()
                    self._current_response_data_columns = (
                        list(response.data.columns)
                        if isinstance(response.data, pd.DataFrame) and not response.data.empty
                        else None
                    )
                    inferred_var = await self._infer_data_variable_from_tools(
                        response.tool_calls,
                        prefer_names=_prefer,
                    )
                    self._current_response_data_columns = None

                response_data_is_empty = response.data is None or (
                    isinstance(response.data, pd.DataFrame) and response.data.empty
                )

                if inferred_var and response_data_is_empty:
                    self.logger.info(
                        "Injecting data from inferred variable '%s' " "(response.data was %s)",
                        inferred_var,
                        "None" if response.data is None else "empty",
                    )
                    await self._inject_data_from_variable(response, inferred_var)
                elif (
                    inferred_var
                    and isinstance(response.data, pd.DataFrame)
                    # FEAT-215: STRUCTURED_CHART routes data via cfg.data inside
                    # StructuredChartRenderer. Skipping the override guard here
                    # prevents the raw tool-local DataFrame (all columns, many
                    # rows) from replacing the aggregated DataFrame the LLM
                    # declared via data_variable. The renderer is responsible for
                    # setting response.data = cfg.data after validating the JSON.
                    # FEAT-218: STRUCTURED_TABLE has the same ownership contract —
                    # the StructuredTableRenderer sets response.data = cfg.data;
                    # the override guard must not clobber it with the raw DataFrame.
                    # FEAT-221: STRUCTURED_MAP has the same data-owned contract —
                    # the StructuredMapRenderer builds the config from response.data
                    # (SpatialResult); the override guard must not clobber it.
                    and output_mode != OutputMode.STRUCTURED_CHART
                    and output_mode != OutputMode.STRUCTURED_TABLE
                    and output_mode != OutputMode.STRUCTURED_MAP
                ):
                    # Override guard: when the reformatter populated
                    # ``response.data`` but the live tool-local DataFrame
                    # disagrees on shape or columns, prefer the tool's
                    # version. This catches reformatter hallucinations
                    # (fabricated rows) and truncations (missing rows
                    # from a ``head()`` preview) without clobbering
                    # legitimate small results.
                    pandas_tool = self._get_python_pandas_tool()
                    live_df = (
                        # FEAT-380 (TASK-1944): namespace API — the worker
                        # owns the live namespace now, not `.locals`.
                        await pandas_tool.get_var(inferred_var)
                        if pandas_tool and hasattr(pandas_tool, "get_var")
                        else None
                    )
                    if (
                        isinstance(live_df, pd.DataFrame)
                        and not live_df.empty
                        and (len(live_df) != len(response.data) or list(live_df.columns) != list(response.data.columns))
                    ):
                        self.logger.warning(
                            "Overriding response.data (%d rows, cols=%s) with "
                            "tool-local DataFrame '%s' (%d rows, cols=%s) — "
                            "likely reformatter hallucination or truncation.",
                            len(response.data),
                            list(response.data.columns),
                            inferred_var,
                            len(live_df),
                            list(live_df.columns),
                        )
                        await self._inject_data_from_variable(response, inferred_var)

                # Post-response validation: if the turn executed data
                # operations but the response has no ``data`` and no
                # resolvable ``data_variable``, log a prominent warning.
                # We deliberately do NOT silently inject an arbitrary
                # DataFrame here — the LLM is responsible for declaring
                # the result variable in its structured response.
                if (
                    response.data is None or (isinstance(response.data, pd.DataFrame) and response.data.empty)
                ) and self._turn_has_data_operations(response.tool_calls):
                    self.logger.warning(
                        "PandasAgent response has no `data` and no "
                        "resolvable `data_variable`, but the turn "
                        "executed data operations (%s). The LLM must "
                        "set `data_variable` in the structured response "
                        "to deliver the full DataFrame to the caller. "
                        "Hallucinated/missing data_variables: %s",
                        [getattr(tc, "name", "?") for tc in (response.tool_calls or [])],
                        missing_data_variables or "none",
                    )

                # Auto-switch to STRUCTURED_MAP when the caller did not
                # explicitly pick a mode but the question phrases a map request
                # AND the result DataFrame carries the geographic signal to back
                # it. Source DataFrames cannot be inspected for this — the
                # DatasetManager exposes dozens of datasets, many with lat/lon,
                # so the only honest signal is the result the LLM produced.
                #
                # FEAT-224: the backend no longer renders a Folium map (deprecated
                # — that made the backend produce a frontend artifact). It now
                # converts the result rows into a ``SpatialResult`` and emits a
                # framework-agnostic STRUCTURED_MAP config the frontend renders.
                # Complements the pre-LLM Intent Router (which routes clearly
                # phrased map requests to STRUCTURED_MAP up front); this is the
                # data-aware fallback. Skipped — falls through to the default
                # output — when the rows lack real coordinates/geometry (e.g.
                # city/country names only), since a map cannot be built without
                # geocoding.
                if (
                    output_mode == OutputMode.DEFAULT
                    and isinstance(response.data, pd.DataFrame)
                    and _detect_map_intent(question, response.data)
                ):
                    spatial_result = self._spatial_result_from_dataframe(response.data)
                    if spatial_result is not None:
                        feature_count = sum(len(lyr.features) for lyr in spatial_result.layers.values())
                        self.logger.info(
                            "Map intent detected — emitting STRUCTURED_MAP " "config (%d feature(s))",
                            feature_count,
                        )
                        output_mode = OutputMode.STRUCTURED_MAP
                        response.data = spatial_result
                    else:
                        self.logger.debug(
                            "Map intent matched but result rows lack "
                            "coordinates/geometry; skipping STRUCTURED_MAP "
                            "auto-switch."
                        )

                # FEAT-221 fallback: in explicit STRUCTURED_MAP mode the agent is
                # expected to call the spatial_filter tool, which returns a
                # SpatialResult routed to response.data above. When it instead
                # produces the result as a plain DataFrame via python_repl_pandas
                # (no SpatialResult in tool calls), response.data is still a
                # DataFrame and StructuredMapRenderer rejects it ("response.data
                # must be a SpatialResult"). Convert the result rows here — the
                # same df->SpatialResult path the DEFAULT auto-switch uses — so the
                # map renders instead of surfacing a renderer error to the user.
                if output_mode == OutputMode.STRUCTURED_MAP and isinstance(response.data, pd.DataFrame):
                    spatial_result = self._spatial_result_from_dataframe(response.data)
                    if spatial_result is not None:
                        feature_count = sum(len(lyr.features) for lyr in spatial_result.layers.values())
                        self.logger.info(
                            "STRUCTURED_MAP: converted result DataFrame to "
                            "SpatialResult (%d feature(s)) — agent returned rows "
                            "instead of calling the spatial_filter tool.",
                            feature_count,
                        )
                        response.data = spatial_result
                    else:
                        self.logger.warning(
                            "STRUCTURED_MAP: result DataFrame has no resolvable "
                            "coordinates/geometry; map cannot be rendered."
                        )
                # Multi-layer fallback: when the agent produced SEVERAL DataFrames
                # (e.g. one layer per category to color them separately),
                # response.data is the list of DatasetResult dicts assembled by
                # _inject_multi_data_from_variables. Merge them into one
                # multi-layer SpatialResult so the renderer accepts it instead of
                # rejecting the list ("response.data must be a SpatialResult").
                elif output_mode == OutputMode.STRUCTURED_MAP and isinstance(response.data, list) and response.data:
                    spatial_result = self._spatial_result_from_datasets(response.data)
                    if spatial_result is not None:
                        feature_count = sum(len(lyr.features) for lyr in spatial_result.layers.values())
                        self.logger.info(
                            "STRUCTURED_MAP: converted %d dataset(s) to a "
                            "multi-layer SpatialResult (%d layer(s), %d feature(s)) "
                            "— agent returned multiple DataFrames instead of "
                            "calling the spatial_filter tool.",
                            len(response.data),
                            len(spatial_result.layers),
                            feature_count,
                        )
                        response.data = spatial_result
                    else:
                        self.logger.warning(
                            "STRUCTURED_MAP: multi-dataset result has no resolvable "
                            "coordinates/geometry; map cannot be rendered."
                        )

                # FEAT-197: Post-loop branch for InfographicRenderResult.
                # isinstance check on the last tool result → mutate response in
                # place → return early, bypassing the formatter and
                # structured-output reformat.
                infographic_envelope = self._extract_last_infographic_result(response.tool_calls)
                if infographic_envelope is not None:
                    await self._inject_multi_data_from_variables(
                        response,
                        infographic_envelope.data_variables,
                    )
                    # FEAT-527: dual-emit routing. Every render now carries an
                    # A2UI envelope by default (emit_a2ui=True), so the
                    # requested output_mode decides the PRIMARY shape and the
                    # other emission rides along additively — neither lane is
                    # dropped on the floor.
                    a2ui_envelope = getattr(infographic_envelope, "a2ui_envelope", None)
                    if output_mode == OutputMode.A2UI:
                        if a2ui_envelope is not None:
                            explanation = getattr(response, "response", None)
                            if not explanation and isinstance(response.output, str):
                                explanation = response.output
                            response.a2ui_envelope = a2ui_envelope
                            response.artifact_id = infographic_envelope.artifact_id
                            finalize_a2ui_response(response)
                            meta = dict(getattr(response, "metadata", None) or {})
                            meta.update(
                                {
                                    "html_url": infographic_envelope.html_url,
                                    "artifact_id": infographic_envelope.artifact_id,
                                    "template_name": infographic_envelope.template_name,
                                    "theme": infographic_envelope.theme,
                                    "enhanced": infographic_envelope.enhanced,
                                }
                            )
                            response.metadata = meta
                            if explanation:
                                response.response = explanation
                            self.logger.info(
                                "InfographicRenderResult detected (A2UI) — bypassing formatter: " "artifact_id=%s",
                                infographic_envelope.artifact_id,
                            )
                            return await _finalize(response)
                        self.logger.warning(
                            "InfographicRenderResult requested output_mode=A2UI but no "
                            "A2UI envelope was produced; falling back to the HTML lane. "
                            "artifact_id=%s",
                            infographic_envelope.artifact_id,
                        )
                    # HTML-primary (default mode, or A2UI-requested-but-no-envelope
                    # fallback): keep the documented HTML envelope and additionally
                    # carry a2ui_envelope when one is available (G2/G6).
                    explanation = self._finalize_infographic_response(
                        response,
                        infographic_envelope,
                    )
                    if a2ui_envelope is not None:
                        response.a2ui_envelope = a2ui_envelope
                    self.logger.info(
                        "InfographicRenderResult detected — bypassing formatter: "
                        "artifact_id=%s enhanced=%s explanation_chars=%d",
                        infographic_envelope.artifact_id,
                        infographic_envelope.enhanced,
                        len(explanation or ""),
                    )
                    return await _finalize(response)  # skip formatter + reformat

                # Interactive artifact: same early-return pattern, no data_variables.
                interactive_envelope = self._extract_last_interactive_result(response.tool_calls)
                if interactive_envelope is not None:
                    if getattr(interactive_envelope, "a2ui_envelope", None) is not None:
                        response.a2ui_envelope = interactive_envelope.a2ui_envelope
                        response.artifact_id = interactive_envelope.artifact_id
                        finalize_a2ui_response(response)
                        self.logger.info(
                            "InteractiveRenderResult detected (A2UI) — bypassing formatter: " "artifact_id=%s",
                            interactive_envelope.artifact_id,
                        )
                        return await _finalize(response)
                    explanation = self._finalize_interactive_response(
                        response,
                        interactive_envelope,
                    )
                    self.logger.info(
                        "InteractiveRenderResult detected — bypassing formatter: "
                        "artifact_id=%s enhanced=%s explanation_chars=%d",
                        interactive_envelope.artifact_id,
                        interactive_envelope.enhanced,
                        len(explanation or ""),
                    )
                    return await _finalize(response)  # skip formatter + reformat

                if (
                    output_mode == OutputMode.A2UI
                    and component_hint
                    and getattr(response, "a2ui_envelope", None) is None
                ):
                    outcome = emit_inline_component(
                        response,
                        component_hint,
                        frame=response.data if isinstance(response.data, pd.DataFrame) else None,
                    )
                    if outcome.status == "degraded":
                        self.logger.info("Inline A2UI emit degraded (%s): %s", component_hint, outcome.reason)
                    else:
                        return await _finalize(response)

                # A2UI was requested but nothing rendered a surface this turn
                # (toolkit not registered, or the LLM answered in prose). There
                # is no A2UI renderer to dispatch to — the mode is a request-side
                # signal handled by the render tools — so degrade to DEFAULT
                # rather than let the formatter raise "No renderer registered".
                if output_mode == OutputMode.A2UI:
                    self.logger.warning(
                        "output_mode=a2ui requested but no A2UI surface was produced; "
                        "falling back to plain response."
                    )
                    output_mode = OutputMode.DEFAULT
                    response.output_mode = OutputMode.DEFAULT

                format_kwargs = format_kwargs or {}
                if output_mode != OutputMode.DEFAULT:
                    if pandas_tool := self._get_python_pandas_tool():
                        # Provide the tool for rendering if needed
                        format_kwargs["pandas_tool"] = pandas_tool
                    else:
                        self.logger.warning("PythonPandasTool not available for non-default output mode rendering")

                # Safe format handling
                content = None
                wrapped = None
                format_error: Optional[str] = None

                # Check for empty response/content before formatting
                if response and (response.content or response.output):
                    if output_mode in [OutputMode.TELEGRAM, OutputMode.MSTEAMS]:
                        # Skip formatting for specific modes
                        response.output_mode = output_mode
                    else:
                        try:
                            content, wrapped = await self.formatter.format(output_mode, response, **format_kwargs)
                        except Exception as e:
                            self.logger.error("Error extracting content on formatter: %s", e)
                            format_error = str(e)
                            content = f"Error extracting content: {e}"
                            wrapped = content
                else:
                    self.logger.warning("Agent response was empty or None - skipping formatting")
                    content = "No response generated"
                    wrapped = content

                # Structured renderers signal failure by returning
                # (None, error_message) instead of raising. Publishing that
                # message via response.response would surface an internal
                # renderer error as the user-visible reply — degrade to
                # DEFAULT instead, preserving the plain-text answer the LLM
                # already produced in response.response.
                _structured_modes = (
                    OutputMode.STRUCTURED_CHART,
                    OutputMode.STRUCTURED_MAP,
                    OutputMode.STRUCTURED_TABLE,
                )
                if output_mode in _structured_modes and (content is None or format_error is not None):
                    self.logger.warning(
                        "%s renderer failed (%s) — falling back to DEFAULT " "text response",
                        output_mode.value if hasattr(output_mode, "value") else output_mode,
                        format_error or wrapped,
                    )
                    output_mode = OutputMode.DEFAULT
                    response.output_mode = OutputMode.DEFAULT

                if output_mode != OutputMode.DEFAULT and output_mode not in [OutputMode.TELEGRAM, OutputMode.MSTEAMS]:
                    response.output = content
                    response.response = wrapped
                    response.output_mode = output_mode

                # TEXT mode: also strip markdown from the structured
                # output's explanation so consumers reading the
                # PandasAgentResponse directly get clean plain text.
                if output_mode == OutputMode.TEXT and data_response is not None:
                    if data_response.explanation:
                        from ..outputs.formats.text import markdown_to_plain

                        data_response.explanation = markdown_to_plain(data_response.explanation)

                # FEAT-224 (G1) / FEAT-473 (G5/G6): Build the canonical
                # artifacts[] envelope for the three structured output modes,
                # via the reusable core helper (also used by DatabaseAgent's
                # STRUCTURED_TABLE path). With response.a2ui_envelope present
                # (dual-emit, TASK-2563) mints a v2 entry
                # ({type, artifactId, surfaceId, schemaVersion: 2, definition});
                # without one, reproduces the exact FEAT-224 v1 shape
                # (camelCase config dict, data/datasets stripped). Either way,
                # response.output is kept as a deprecated mirror (G6) so
                # existing consumers keep working during the migration window.
                _art_id = attach_structured_artifact(response, output_mode)
                if _art_id:
                    self.logger.info(
                        "FEAT-224/FEAT-473: structured artifact envelope minted — mode=%s artifact_id=%s",
                        output_mode.value if hasattr(output_mode, "value") else output_mode,
                        _art_id,
                    )

                if output_mode == OutputMode.MSTEAMS:
                    # Suppress code output for MS Teams to avoid clutter in Adaptive Card
                    response.code = None

                # Return the final AIMessage response — serialize response.data for JSON output.
                if isinstance(response.data, pd.DataFrame):
                    total_rows = len(response.data)
                    if total_rows > self.MAX_RESPONSE_ROWS:
                        response.data = response.data.head(self.MAX_RESPONSE_ROWS)
                        self.logger.info(
                            "Capped response.data from %d to %d rows",
                            total_rows,
                            self.MAX_RESPONSE_ROWS,
                        )
                    response.data = response.data.to_dict(orient="records")
                elif isinstance(response.data, list):
                    # Already serialized — either:
                    # - Multi-dataset: list of DatasetResult dicts (from _inject_multi_data_from_variables)
                    # - Single dataset: list of record dicts (from a prior path)
                    # - STRUCTURED_MAP: list of per-layer payload dicts (post-renderer)
                    # Leave as-is in both cases — no double-serialization.
                    pass
                elif output_mode == OutputMode.STRUCTURED_MAP and response.data is not None:
                    # FEAT-221: STRUCTURED_MAP carries a SpatialResult in response.data
                    # before the renderer runs; after the renderer it's a list of payloads.
                    # Either way — leave as-is; the formatter/renderer handles conversion.
                    pass
                elif response.data is not None:
                    self.logger.warning(
                        "PandasAgent response.data unexpected type: %s",
                        type(response.data),
                    )
                answer_text = getattr(response, "response", None) or response.content

                # Ensures markdown table syntax: add double newline before tables if missing
                if answer_text:
                    answer_text = self._repair_markdown_table(str(answer_text))

                    if hasattr(response, "response"):
                        response.response = answer_text
                    if hasattr(response, "content"):
                        # Ensure content is also updated if it matches response
                        if response.content == getattr(response, "response", None) or not response.content:
                            response.content = answer_text

                return await _finalize(response)

        except Exception as e:
            self.logger.error(f"Error in PandasAgent.ask(): {e}")
            # Return error response
            raise
        finally:
            try:
                await _refresh_stack.aclose()
            finally:
                _exit = getattr(self, "_exit_skill_tenant", None)
                if _exit is not None and _tenant_token is not None:
                    _exit(_tenant_token)
                exit_active_skill_scope(_skill_scope)
                if _memory_context_exposure_token is not None:
                    # PandasAgent never binds a tool-event capture, so nothing else would release the exposure
                    # committed by _prepare_agent_memory; discard it so the manager registry does not grow per
                    # invocation.
                    _exposure_manager = getattr(self, "_memory_manager", None)
                    _discard_exposure = getattr(_exposure_manager, "discard_memory_exposure", None)
                    _exposure_id = current_memory_exposure()
                    if _exposure_id is not None and callable(_discard_exposure):
                        _discard_exposure(_exposure_id)
                    reset_memory_exposure(_memory_context_exposure_token)
                reset_memory_exposure(_memory_exposure_token)
                reset_memory_scope(_memory_scope_token)
                current_memory_key_id.reset(_memkey_token)
                current_session_id.reset(_session_token)
                current_user_id.reset(_user_token)

    def add_dataframe(
        self, name: str, df: pd.DataFrame, metadata: Optional[Dict[str, Any]] = None, regenerate_guide: bool = True
    ) -> str:
        """Add a new DataFrame to the agent's context via DatasetManager.

        Args:
            name: Name for the DataFrame
            df: The pandas DataFrame to add
            metadata: Optional column metadata dictionary
            regenerate_guide: Deprecated (handled by DatasetManager)

        Returns:
            Success message
        """
        if not isinstance(df, pd.DataFrame):
            raise ValueError("Object must be a pandas DataFrame")

        self._dataset_manager.add_dataframe(name, df, metadata=metadata, is_active=True)
        self._sync_dataframes_from_dm()
        return f"DataFrame '{name}' added successfully"

    async def add_query(self, query: str) -> Dict[str, pd.DataFrame]:
        """Register a new QuerySource slug and load its resulting DataFrame."""
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Query must be a non-empty string")

        query = query.strip()

        if self._queries is None:
            self._queries = [query]
        elif isinstance(self._queries, str):
            if self._queries == query:
                return {}
            self._queries = [self._queries, query]
        elif isinstance(self._queries, list):
            if query in self._queries:
                return {}
            self._queries.append(query)
        else:
            raise ValueError("add_query only supports simple query slugs configured as strings or lists")

        new_dataframes = await self._dataset_manager.load_data(query=[query], agent_name=self.chatbot_id, refresh=True)
        self._sync_dataframes_from_dm()
        return new_dataframes

    async def refresh_data(self, cache_expiration: int = None, **kwargs) -> Dict[str, pd.DataFrame]:
        """Re-run the configured queries and refresh metadata/tool state."""
        if not self._queries:
            raise ValueError("No queries configured to refresh data")

        cache_expiration = cache_expiration or self._cache_expiration
        await self._dataset_manager.load_data(
            query=self._queries,
            agent_name=self.chatbot_id,
            cache_expiration=cache_expiration,
            refresh=True,
        )
        self._sync_dataframes_from_dm()
        return self.dataframes

    def delete_dataframe(self, name: str, regenerate_guide: bool = True) -> str:
        """Remove a DataFrame from the agent's context via DatasetManager.

        Args:
            name: Name of the DataFrame to remove
            regenerate_guide: Deprecated (handled by DatasetManager)

        Returns:
            Success message
        """
        resolved = self._dataset_manager._resolve_name(name)
        self._dataset_manager.remove(resolved)
        self._sync_dataframes_from_dm()
        return f"DataFrame '{resolved}' removed successfully"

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

    def _get_python_pandas_tool(self) -> Optional[PythonPandasTool]:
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

    async def _get_repl_locals(self) -> Dict[str, Any]:
        """Return the REPL local variables from PythonPandasTool.

        Used by DatasetManager.store_dataframe() to look up computed
        DataFrames by variable name.

        FEAT-380 (TASK-1944): the namespace now lives in the tool's worker
        process — `.locals` on the host instance is a stale snapshot from
        construction time, never updated by executed code. This is async
        (a full `snapshot()` round-trip to the worker) instead of a plain
        dict read; every caller was audited and is itself already async.
        """
        if pandas_tool := self._get_python_pandas_tool():
            return await pandas_tool.snapshot()
        return {}

    def _turn_has_data_operations(self, tool_calls: Optional[List[Any]]) -> bool:
        """Return True if the turn invoked any data-producing tool.

        Used by post-response validation to decide whether to warn about
        missing ``data_variable``. Data operations are tool calls that
        load or compute DataFrames (``python_repl_pandas``,
        ``fetch_dataset``, ``database_query``).
        """
        if not tool_calls:
            return False
        data_tools = {
            "python_repl_pandas",
            "fetch_dataset",
            "database_query",
        }
        return any((getattr(tc, "name", "") or "") in data_tools for tc in tool_calls)

    def _extract_saved_variable_from_tool_calls(self, tool_calls: List[Any]) -> Optional[str]:
        """Extract a saved variable name from python_repl_pandas tool output."""
        if not tool_calls:
            return None
        for tc in reversed(tool_calls):
            try:
                result = getattr(tc, "result", None)
                if result is None:
                    continue
                text = result if isinstance(result, str) else str(result)
                match = re.search(r"(?:VARIABLE SAVED|RESULT READY):\s*['\"]([^'\"]+)['\"]", text)
                if match:
                    return match.group(1)
            except Exception:
                continue
        return None

    def _extract_spatial_result_from_tools(self, tool_calls: Optional[List[Any]]) -> Optional[Any]:
        """Extract a ``SpatialResult`` from tool call results (FEAT-221).

        Iterates the current turn's tool calls in reverse order, looking for
        a result that is (or can be parsed as) a ``SpatialResult``.  Used by
        the ``STRUCTURED_MAP`` branch to route the per-dataset spatial result to
        ``response.data`` for the ``StructuredMapRenderer``.

        Args:
            tool_calls: The current turn's tool calls (may be None or empty).

        Returns:
            The **most recent** (last) ``SpatialResult`` found in tool call results,
            or ``None``.
        """
        if not tool_calls:
            return None

        try:
            from ..tools.dataset_manager.spatial.contracts import SpatialResult
        except ImportError:
            return None

        for tc in reversed(tool_calls):
            try:
                result = getattr(tc, "result", None)
                if result is None:
                    continue
                if isinstance(result, SpatialResult):
                    return result
                # Accept a dict with 'version' + 'layers' keys (serialized shape)
                if isinstance(result, dict) and "layers" in result and "version" in result:
                    try:
                        return SpatialResult(**result)
                    except Exception:
                        pass
            except Exception:
                continue
        return None

    def _extract_spatial_filter_spec_from_tools(self, tool_calls: Optional[List[Any]]) -> Optional[Any]:
        """Extract a ``SpatialFilterSpec`` from tool call arguments (FEAT-221).

        Iterates the current turn's tool calls in reverse order, looking for a
        ``spatial_filter`` tool call whose ``arguments`` contain a ``spec`` key
        that is (or can be parsed as) a ``SpatialFilterSpec``.  Used by the
        ``STRUCTURED_MAP`` branch to populate ``response.spatial_filter_spec``
        so that ``StructuredMapRenderer._extract_map_query`` can build the
        ``MapQuery``.

        Args:
            tool_calls: The current turn's tool calls (may be None or empty).

        Returns:
            The **most recent** (last) ``SpatialFilterSpec`` found in tool call
            arguments, or ``None``.
        """
        if not tool_calls:
            return None

        try:
            from ..tools.dataset_manager.spatial.contracts import SpatialFilterSpec
        except ImportError:
            return None

        for tc in reversed(tool_calls):
            try:
                tc_name = getattr(tc, "name", "") or ""
                if tc_name != "spatial_filter":
                    continue
                args = getattr(tc, "arguments", {}) or {}
                spec_raw = args.get("spec") if isinstance(args, dict) else None
                if spec_raw is None:
                    continue
                if isinstance(spec_raw, SpatialFilterSpec):
                    return spec_raw
                if isinstance(spec_raw, dict):
                    try:
                        return SpatialFilterSpec(**spec_raw)
                    except Exception:
                        pass
            except Exception:
                continue
        return None

    def _current_turn_variable_names(self, tool_calls: Optional[List[Any]]) -> set:
        """Collect variable names produced by THIS turn's tool calls.

        Inspects the current turn's ``fetch_dataset`` results (the
        ``python_variable``/``dataset`` they loaded) and the assignment
        targets in ``python_repl_pandas`` code (parsed via AST). Returns a
        deduplicated set of names — order is irrelevant for membership tests.

        This is the basis for the anti-stale guard: the ``PythonPandasTool``
        REPL namespace persists across conversation turns, so a DataFrame
        computed in a PREVIOUS turn is still resolvable. Only names in the
        set returned here (or registered base datasets, see
        :meth:`_filter_declared_variables`) were actually produced now.
        """
        candidates: set = set()
        if not tool_calls:
            return candidates
        for tc in tool_calls:
            tc_name = getattr(tc, "name", "") or ""
            if tc_name == "fetch_dataset":
                result = getattr(tc, "result", None)
                if result is not None:
                    data = result if isinstance(result, dict) else getattr(result, "result", None)
                    if isinstance(data, dict):
                        var = data.get("python_variable") or data.get("dataset")
                        if var:
                            candidates.add(var)
            elif tc_name == "python_repl_pandas":
                args = getattr(tc, "arguments", {}) or {}
                code = args.get("code", "") if isinstance(args, dict) else ""
                if not code:
                    continue
                try:
                    tree = ast.parse(code)
                except SyntaxError:
                    continue
                # Walk the WHOLE tree, not just tree.body: assignments inside
                # try/except, if, for and with blocks are just as much "produced
                # this turn" as top-level ones. Handles plain, annotated,
                # augmented and walrus assignments plus tuple/list unpacking.
                for node in ast.walk(tree):
                    if isinstance(node, ast.Assign):
                        for target in node.targets:
                            candidates.update(self._assignment_target_names(target))
                    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                        candidates.update(self._assignment_target_names(node.target))
                    elif isinstance(node, ast.NamedExpr):
                        candidates.update(self._assignment_target_names(node.target))
                    elif (
                        isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and node.func.id == "store_result"
                    ):
                        # store_result("key", value) binds `key` in the REPL
                        # namespace — treat it as produced this turn.
                        key_arg = (
                            node.args[0]
                            if node.args
                            else next((kw.value for kw in node.keywords if kw.arg == "key"), None)
                        )
                        if isinstance(key_arg, ast.Constant) and isinstance(key_arg.value, str):
                            candidates.add(key_arg.value)
        return candidates

    @staticmethod
    def _assignment_target_names(target: Any) -> set:
        """Extract variable names from an assignment target node.

        Supports ``ast.Name``, tuple/list unpacking and starred targets.
        Attribute/subscript targets (``obj.attr = …``) are ignored — they do
        not create new REPL variables.
        """
        names: set = set()
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                names.update(PandasAgent._assignment_target_names(elt))
        elif isinstance(target, ast.Starred):
            names.update(PandasAgent._assignment_target_names(target.value))
        return names

    def _filter_declared_variables(self, declared: Optional[List[str]], tool_calls: Optional[List[Any]]) -> tuple:
        """Reject LLM-declared result variables that leak across turns.

        The ``PythonPandasTool`` REPL namespace is shared across all turns of
        a conversation, so a DataFrame computed in a PRIOR turn (e.g. a map
        DataFrame from an earlier "show … on a map" question) stays live and
        resolvable. When conversation history nudges the model to re-declare
        such a stale variable in ``data_variable``/``data_variables``, the
        explicit injection paths would otherwise resolve it and leak the
        previous turn's data into this turn's response.

        A declared variable is accepted only when it is EITHER:
          * produced in the current turn's tool calls
            (see :meth:`_current_turn_variable_names`), OR
          * the name (or alias) of a registered base dataset — these are
            legitimately referenced without any code this turn, per the
            prompt's "data already in a loaded dataset variable" guidance.

        Args:
            declared: The variable names the LLM declared (may be ``None``).
            tool_calls: The current turn's tool calls.

        Returns:
            ``(allowed, rejected)`` — two lists preserving the declared order.
        """
        if not declared:
            return [], []
        current = self._current_turn_variable_names(tool_calls)
        base: set = set(self.dataframes.keys())
        try:
            alias_map = self._get_dataframe_alias_map()
            base |= set(alias_map.keys())
            base |= set(alias_map.values())
        except Exception:  # pragma: no cover - defensive
            pass
        allowed: List[str] = []
        rejected: List[str] = []
        for var in declared:
            if var in current or var in base:
                allowed.append(var)
            else:
                rejected.append(var)
        return allowed, rejected

    async def _infer_data_variable_from_tools(self, tool_calls: List[Any], prefer_names: tuple = ()) -> Optional[str]:
        """Strict-mode inference of a ``data_variable`` from the current turn.

        Returns a variable name **only** when the current turn's tool
        calls produced **exactly one** live, non-empty DataFrame candidate.
        Ambiguous cases (zero or multiple candidates) return ``None`` —
        the LLM MUST set ``data_variable`` explicitly in those cases.

        Rationale: the previous "last assignment wins" heuristic silently
        picked preview/intermediate DataFrames over the intended result
        (e.g. a ``preview = result.head(5)`` assignment after ``result``
        would shadow it). Strict single-candidate mode eliminates that
        class of false positive and forces the LLM to be explicit
        whenever its code produces more than one DataFrame.

        Only variables created in THIS turn's ``python_repl_pandas`` or
        ``fetch_dataset`` tool calls are considered. DataFrames left
        over from previous turns are never returned.

        FEAT-380 (TASK-1944): async — uses targeted ``get_var()`` calls
        (namespace API) instead of `.locals` membership checks, since the
        namespace now lives in the tool's worker process. Fetched values
        are cached locally (`candidate_values`) so the column-match
        tiebreaker below doesn't re-fetch a candidate already retrieved.

        Returns:
            Variable name when there is exactly one live DataFrame
            candidate in the current turn, ``None`` otherwise.
        """
        if not tool_calls:
            return None

        pandas_tool = self._get_python_pandas_tool()
        if not pandas_tool or not hasattr(pandas_tool, "get_var"):
            return None

        # Collect candidate variable names produced by this turn's tool
        # calls (deduplicated; order is irrelevant since we require uniqueness).
        candidates: set = self._current_turn_variable_names(tool_calls)

        # Keep only candidates that are currently live, non-empty DataFrames.
        candidate_values: Dict[str, pd.DataFrame] = {}
        for var in candidates:
            try:
                value = await pandas_tool.get_var(var)
            except Exception as exc:  # best-effort inference must never fail the turn
                self.logger.warning("Skipping data_variable candidate %r: get_var failed: %s", var, exc)
                continue
            if isinstance(value, pd.DataFrame) and not value.empty:
                candidate_values[var] = value
        live_dataframes = list(candidate_values.keys())

        # Convention-aware preference: when the caller passes conventional names
        # (e.g. the structured_chart `chart_data` DataFrame), prefer the first
        # one that is live this turn. This breaks a multi-candidate tie WITHOUT
        # relaxing the anti-stale guard — we still only ever return a DataFrame
        # created and live in the current turn's REPL context.
        for name in prefer_names:
            if name in live_dataframes:
                return name

        # Strict disambiguation: return only when there is exactly one.
        if len(live_dataframes) == 1:
            return live_dataframes[0]

        if len(live_dataframes) > 1:
            # Column-match tiebreaker: when response.data is already
            # populated (truncated by the LLM), pick the candidate whose
            # columns match — it's the DataFrame the LLM intended.
            if hasattr(self, "_current_response_data_columns") and self._current_response_data_columns is not None:
                ref_cols = self._current_response_data_columns
                col_matches = [var for var in live_dataframes if list(candidate_values[var].columns) == ref_cols]
                if len(col_matches) == 1:
                    self.logger.info(
                        "Disambiguated `data_variable` by column match: " "'%s' (from %d candidates)",
                        col_matches[0],
                        len(live_dataframes),
                    )
                    return col_matches[0]

            self.logger.debug(
                "Refusing to infer `data_variable`: this turn produced "
                "%d DataFrame candidates (%s). The LLM must set "
                "`data_variable` explicitly to disambiguate.",
                len(live_dataframes),
                sorted(live_dataframes),
            )

        return None

    def _repair_markdown_table(self, text: str) -> str:
        """
        Repairs malformed markdown tables in text, specifically:
        1.  Ensures double newlines before table starts.
        2.  Fixes flattened tables where header/separator/rows are on the same line.
        """
        if not text:
            return text

        # 1. Ensure double newline before table start
        # Look for: (non-newline) -> newline -> (start of table row)
        # We look for a line that looks like a table row: | ... |
        # But we must be careful not to match inline code/math pipes if possible.
        # A simple heuristic: starts with | and contains another | and ends with |

        # Heuristic for table row: starts with |, has content, ends with |
        # We capture the preceding char to check for newline

        # Fix: Text\n| Table | -> Text\n\n| Table |
        text = re.sub(r"([^\n])\n(\|.*\|.*\|)", r"\1\n\n\2", text)
        # Fix: Text | Table | (inline) -> Text\n\n| Table |
        # Ensure we don't split an existing row by ensuring the line does not start with pipe
        text = re.sub(r"(?m)^([^|].*?)\s+(\|.+?\|.+?\|)", r"\1\n\n\2", text)

        # 2. Fix flattened rows: "| Header | |---| | Row |"
        # 2a. Split Header and Separator (looks for "| |-|" or "| |:|")
        # Pattern: pipe, optional whitespace, pipe, dashes/colons, pipe
        text = re.sub(r"(\|)\s*(\|[:\s-]+\|)", r"\1\n\2", text)

        # 2b. Split Separator and First Row
        # Pattern: separator row, optional whitespace, pipe
        text = re.sub(r"(\|[:\s-]+\|)\s*(\|)", r"\1\n\2", text)

        # 2c. Split Body Rows (The missing part)
        # Fix: "| Row 1 | Val 1 | | Row 2 | Val 2 |" -> "| Row 1 | Val 1 |\n| Row 2 | Val 2 |"
        # We look for a pattern where a pipe ends a row, followed by a space (optional) and another pipe starting a new row.
        # But we must be careful not to split empty cells "| |".
        # Heuristic: "| |" is ambiguous, but usually if it follows a confirmed table structure (header+sep),
        # and has text around it, it's a split.
        # However, a safer bet is looking for "| | CapitalLetter".
        # Most of our metadata tables have Capitalized keys in the first column.

        # Regex: (| optional_space) (pipe) (space) (CapitalLetter)
        # We replace the space between pipes with a newline

        # Matches: "| | C" -> "|\n| C"
        # Matches: "| | R" -> "|\n| R"

        # This handles the specific case: "|...| | Column Count |" -> "|...|\n| Column Count |"
        text = re.sub(r"(\|)\s*(\|\s*[A-Z])", r"\1\n\2", text)

        return text

    async def _inject_data_from_variable(self, response: AIMessage, data_variable: str) -> None:
        """
        Inject a DataFrame from the PythonPandasTool execution context
        into response.data using the provided variable name.
        """
        if not data_variable:
            return
        pandas_tool = self._get_python_pandas_tool()
        if not pandas_tool:
            self.logger.warning("PythonPandasTool not available to inject data from variable")
            return
        df = None
        # Check the REPL worker namespace (FEAT-380 TASK-1944: namespace API,
        # not `.locals` — the namespace lives in the tool's worker process).
        if hasattr(pandas_tool, "get_var"):
            # 1. Check top-level namespace
            df = await pandas_tool.get_var(data_variable)

            # 2. Check inside execution_results (common pattern for LLM outputs)
            if df is None:
                exec_results = await pandas_tool.get_var("execution_results")
                if isinstance(exec_results, dict) and data_variable in exec_results:
                    df = exec_results.get(data_variable)

        # Do NOT fall back to self.dataframes — those contain initial/stale
        # data from previous loads and can cause cross-turn contamination.

        if isinstance(df, pd.DataFrame):
            # Ensure columns are strings for JSON serialization compatibility
            # (Fixes ParserError when columns are Timestamps)
            df = df.copy()  # Avoid modifying cached dataframe

            # Reset index to ensure index columns (often grouping keys) are included in output
            # This is critical for MultiIndex dataframes where meaningful labels are in the index.
            df.reset_index(inplace=True)

            df.columns = df.columns.astype(str)
            response.data = df
        else:
            self.logger.warning(f"Data variable '{data_variable}' not found or is not a DataFrame")

    async def _inject_multi_data_from_variables(
        self,
        response: AIMessage,
        data_variables: List[str],
    ) -> List[str]:
        """Inject multiple DataFrames from PythonPandasTool context into response.data.

        When the LLM declares multiple result variables via ``data_variables``,
        this method resolves each variable, builds a :class:`DatasetResult` entry
        per DataFrame, and sets ``response.data`` to the assembled list.

        Variables that are not found or are not DataFrames are skipped with a
        warning; the remaining valid datasets are still returned. When NO
        variable resolves, ``response.data`` is reset to ``None`` so the
        downstream inferred-variable fallback can take over.

        Args:
            response: The :class:`~parrot.models.responses.AIMessage` whose
                ``data`` field will be populated.
            data_variables: Ordered list of Python variable names to resolve
                from the ``PythonPandasTool`` execution context.

        Returns:
            List of variable names that could not be resolved (hallucinated
            or never assigned). Empty when every variable was found.
        """
        pandas_tool = self._get_python_pandas_tool()
        if not pandas_tool:
            self.logger.warning("PythonPandasTool not available for multi-dataset injection")
            return list(data_variables)

        results: List[Dict[str, Any]] = []
        missing: List[str] = []
        for var_name in data_variables:
            df = None
            # FEAT-380 (TASK-1944): namespace API, not `.locals` — the
            # namespace lives in the tool's worker process.
            if hasattr(pandas_tool, "get_var"):
                # 1. Check top-level namespace
                df = await pandas_tool.get_var(var_name)

                # 2. Check inside execution_results (common LLM output pattern)
                if df is None:
                    exec_results = await pandas_tool.get_var("execution_results")
                    if isinstance(exec_results, dict) and var_name in exec_results:
                        df = exec_results.get(var_name)

            if isinstance(df, pd.DataFrame):
                df = df.copy()
                df.reset_index(inplace=True)
                df.columns = df.columns.astype(str)
                results.append(
                    DatasetResult(
                        name=var_name,
                        variable=var_name,
                        data=df.to_dict(orient="records"),
                        shape=(len(df), df.shape[1]),
                        columns=df.columns.tolist(),
                    ).model_dump()
                )
            else:
                missing.append(var_name)
                self.logger.warning(
                    "Multi-dataset injection: variable '%s' not found or not a DataFrame " "— skipping.",
                    var_name,
                )

        if results:
            response.data = results
        else:
            # Hallucinated/missing variables only — clear the empty-DataFrame
            # stub from PandasAgentResponse.to_dataframe() so the downstream
            # inferred-variable fallback can populate response.data instead
            # of seeing a "non-empty" stub.
            response.data = None
            self.logger.warning(
                "Multi-dataset injection: none of the variables in %s could be resolved.",
                data_variables,
            )

        return missing

    def _sync_analysis_tools(self) -> None:
        """Bind existing and future analysis tools, including registrations on session clones."""
        self.tool_manager.add_registration_hook(self._bind_analysis_tool)

    def _bind_analysis_tool(self, tool: Any) -> None:
        """Provide lazy request-local data without replacing an explicit provider."""
        from parrot_tools._analysis_data import AnalysisDataTool

        if isinstance(tool, AnalysisDataTool) and tool.context_provider is None:
            tool.context_provider = self._prophet_context

    def _get_prophet_tool(self) -> Optional[ProphetForecastTool]:
        """Get the ProphetForecastTool instance (registered first, then deferred)."""
        registered = next(
            (tool for tool in self.tool_manager.get_tools() if isinstance(tool, ProphetForecastTool)),
            None,
        )
        if registered is not None:
            return registered
        return next((tool for tool in self._deferred_data_tools if isinstance(tool, ProphetForecastTool)), None)

    def _get_dataframe_alias_map(self) -> Dict[str, str]:
        """Return mapping of dataframe names to standardized dfN aliases."""
        if self._dataset_manager:
            return self._dataset_manager._get_alias_map()
        return {name: f"df{i + 1}" for i, name in enumerate(self.dataframes.keys())}

    def _prophet_context(self) -> Tuple[Dict[str, pd.DataFrame], Dict[str, str]]:
        """Return the ``(dataframes, alias_map)`` a forecast resolves names against: the current request's."""
        return self.dataframes, self._get_dataframe_alias_map()

    def _sync_prophet_tool(self) -> None:
        """Synchronize ProphetForecastTool with the agent's own dataframes and aliases.

        A Prophet tool without a ``context_provider`` gets :meth:`_prophet_context`, so it resolves each call's
        frames (a session's, inside :meth:`session_dataset_manager_scope`) instead of the last synced ones.
        """

        if prophet_tool := self._get_prophet_tool():
            if prophet_tool.context_provider is None:
                prophet_tool.context_provider = self._prophet_context
            prophet_tool.update_context(
                dataframes=self.dataframes,
                alias_map=self._get_dataframe_alias_map(),
            )
            self.logger.debug(f"Synced ProphetForecastTool with {len(self.dataframes)} DataFrames")
        else:
            self.logger.warning("ProphetForecastTool not found - skipping sync")

    def list_dataframes(self) -> Dict[str, Dict[str, Any]]:
        """
        Get a list of all DataFrames loaded in the agent's context.

        Returns:
            Dictionary mapping standardized keys (df1, df2, etc.) to DataFrame info:
            - original_name: The original name of the DataFrame
            - standardized_key: The standardized key (df1, df2, etc.)
            - shape: Tuple of (rows, columns)
            - columns: List of column names
            - memory_usage_mb: Memory usage in megabytes
            - null_count: Total number of null values

        Example:
            >>> agent.list_dataframes()
            {
                'df1': {
                    'original_name': 'sales_data',
                    'standardized_key': 'df1',
                    'shape': (1000, 5),
                    'columns': ['date', 'product', 'quantity', 'price', 'region'],
                    'memory_usage_mb': 0.04,
                    'null_count': 12
                }
            }
        """
        result = {}
        for i, (df_name, df) in enumerate(self.dataframes.items()):
            df_key = f"df{i + 1}"
            result[df_key] = {
                "original_name": df_name,
                "standardized_key": df_key,
                "shape": df.shape,
                "columns": df.columns.tolist(),
                "memory_usage_mb": df.memory_usage(deep=True).sum() / 1024 / 1024,
                "null_count": df.isnull().sum().sum(),
            }
        return result

    def default_backstory(self) -> str:
        """Return default backstory for the agent."""
        return (
            "You are a helpful data analysis assistant. "
            "You provide accurate insights and clear visualizations "
            "to help users understand their data."
        )

    # ===== Data Loading Methods =====

    # ===== Data Loading Methods =====

    # Note: call_qs and call_multiquery moved to DatasetManager

    @classmethod
    async def load_from_files(
        cls, files: Union[str, Path, List[Union[str, Path]]], **kwargs
    ) -> Dict[str, pd.DataFrame]:
        """
        Load DataFrames from CSV or Excel files.

        Args:
            files: File path(s) to load
            **kwargs: Additional pandas read options

        Returns:
            Dictionary of DataFrames
        """
        if isinstance(files, (str, Path)):
            files = [files]

        dfs = {}
        for file_path in files:
            path = Path(file_path)

            if not await asyncio.to_thread(path.exists):
                raise FileNotFoundError(f"File not found: {path}")

            # Determine file type and load
            if path.suffix.lower() in {".csv", ".txt"}:
                df = pd.read_csv(path, **kwargs)
                dfs[path.stem] = df

            elif path.suffix.lower() in {".xlsx", ".xls"}:
                # Load all sheets
                excel_file = pd.ExcelFile(path)
                for sheet_name in excel_file.sheet_names:
                    df = pd.read_excel(path, sheet_name=sheet_name, **kwargs)
                    dfs[f"{path.stem}_{sheet_name}"] = df

            else:
                raise ValueError(f"Unsupported file type: {path.suffix}")

        return dfs

    # Note: gen_data and caching methods moved to DatasetManager
